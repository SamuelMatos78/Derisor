-- Dedicated LÖVE thread for Bridge filesystem IPC.
-- Game callbacks and state inspection stay on the main thread; this worker
-- performs directory scans and file reads/writes away from rendering.
local state_channel = love.thread.getChannel('derisor_bridge_v1_state')
local event_channel = love.thread.getChannel('derisor_bridge_v1_events')
local result_channel = love.thread.getChannel('derisor_bridge_v1_results')
local control_channel = love.thread.getChannel('derisor_bridge_v1_control')
local learning_channel = love.thread.getChannel('derisor_bridge_v1_learning')

local save_directory, bridge_root = ...
local separator = package.config:sub(1, 1)
local root_relative = bridge_root
local inbox_relative = root_relative .. '/inbox'
local outbox_relative = root_relative .. '/outbox'
local delivered = {}
local last_session = nil
local last_worker_error = nil
local running = true

local function native_path(relative)
    local normalized = relative:gsub('[/\\]+', separator)
    local base = tostring(save_directory):gsub('[/\\]+$', '')
    return base .. separator .. normalized
end

local function read_relative(relative)
    -- IPC files are written by the separate Python API process. Read the same
    -- physical save-directory path used by write_atomic so external updates
    -- are visible even if LÖVE's virtual filesystem has a stale mount view.
    local file = io.open(native_path(relative), 'rb')
    if file then
        local contents = file:read('*a')
        file:close()
        if type(contents) == 'string' then return contents end
    end
    local ok, contents = pcall(love.filesystem.read, relative)
    if ok and type(contents) == 'string' then return contents end
    return nil
end

local function write_atomic(relative, contents)
    local path = native_path(relative)
    local temporary = path .. '.derisor-tmp'
    local file, open_error = io.open(temporary, 'wb')
    if not file then error('open ' .. relative .. ': ' .. tostring(open_error)) end
    local write_ok, write_error = file:write(contents)
    local close_ok, close_error = file:close()
    if not write_ok then os.remove(temporary); error('write ' .. relative .. ': ' .. tostring(write_error)) end
    if close_ok == nil then os.remove(temporary); error('close ' .. relative .. ': ' .. tostring(close_error)) end
    local renamed, rename_error = os.rename(temporary, path)
    if not renamed then
        -- C runtimes on Windows may refuse to rename over an existing file,
        -- unlike POSIX rename. Preserve the existing file until we know it is
        -- the only reason the first rename failed, then retry with a short gap.
        local existing = io.open(path, 'rb')
        if existing then
            existing:close()
            local removed, remove_error = os.remove(path)
            if removed then renamed, rename_error = os.rename(temporary, path)
            else rename_error = tostring(rename_error) .. '; remove existing file: ' .. tostring(remove_error) end
        end
        if not renamed then
            os.remove(temporary)
            error('replace ' .. relative .. ': ' .. tostring(rename_error))
        end
    end
end

local function report_worker_error(message)
    local short = tostring(message):sub(1, 1000)
    if short ~= last_worker_error then
        last_worker_error = short
        event_channel:push('E\n' .. short)
    end
end

local last_status = nil
local function write_status(status)
    if status == last_status then return end
    last_status = status
    local ok, failure = pcall(write_atomic, root_relative .. '/worker-status.txt',
        tostring(os.time()) .. ' ' .. tostring(status) .. '\n')
    if not ok then
        report_worker_error(failure)
        write_status('worker-error: ' .. tostring(failure):sub(1, 800))
    end
end

local function handle_result(message)
    local split = message:find('\n', 1, true)
    if not split then return end
    local id = message:sub(1, split - 1)
    local response = message:sub(split + 1)
    if not id:match('^[%x]+$') or #response > 65536 then return end
    local filename = id .. '.json'
    write_atomic(outbox_relative .. '/' .. filename, response)
    pcall(love.filesystem.remove, inbox_relative .. '/' .. filename)
    delivered[filename] = nil
end

local function handle_control(message)
    if message == 'Q' then
        running = false
    elseif message:sub(1, 2) == 'X\n' then
        local filename = message:sub(3)
        if filename:match('^[%x]+%.json$') then
            pcall(love.filesystem.remove, inbox_relative .. '/' .. filename)
            delivered[filename] = nil
        end
    elseif message:sub(1, 2) == 'L\n' then
        pcall(write_atomic, root_relative .. '/lua-error.txt', message:sub(3) .. '\n')
    end
end

local function handle_state(snapshot)
    if #snapshot <= 65536 then write_atomic(root_relative .. '/state.json', snapshot) end
end

local function poll_session()
    local contents = read_relative(root_relative .. '/session.json')
    if contents and contents ~= last_session then
        last_session = contents
        write_status('session-read')
        event_channel:push('S\n' .. contents)
    elseif not contents then
        last_session = nil
        write_status('session-not-visible')
    end
end

local function poll_commands()
    local ok, names = pcall(love.filesystem.getDirectoryItems, inbox_relative)
    if not ok or type(names) ~= 'table' then return end
    table.sort(names)
    for _, filename in ipairs(names) do
        if filename:match('^[%x]+%.json$') and not delivered[filename] then
            local contents = read_relative(inbox_relative .. '/' .. filename)
            if contents and #contents <= 16384 then
                delivered[filename] = true
                event_channel:push('C\n' .. filename .. '\n' .. contents)
            end
        end
    end
end

write_status('worker-started')

while running do
    local ok, failure = pcall(function()
        while true do
            local snapshot = state_channel:pop()
            if snapshot == nil then break end
            if type(snapshot) == 'string' then handle_state(snapshot) end
        end
        while true do
            local response = result_channel:pop()
            if response == nil then break end
            if type(response) == 'string' then handle_result(response) end
        end
        for _ = 1, 16 do
            local event = learning_channel:pop()
            if event == nil then break end
            local key, payload = event:match('^([%x]+%-%d+%-%d+%-%d+)\n(.*)$')
            if key and #payload <= 196608 then
                love.filesystem.createDirectory(root_relative .. '/learning-inbox')
                write_atomic(root_relative .. '/learning-inbox/' .. key .. '.json', payload)
            end
        end
        while true do
            local control = control_channel:pop()
            if control == nil then break end
            if type(control) == 'string' then handle_control(control) end
        end
        poll_session()
        poll_commands()
    end)
    if not ok then report_worker_error(failure) end
    if love.timer and type(love.timer.sleep) == 'function' then love.timer.sleep(0.05) end
end
