-- Lovely appends this bootstrap to Balatro's main.lua after its callbacks are
-- defined. The small wrapper keeps all bridge I/O outside game rendering.
local function record_status(message)
    pcall(function()
        love.filesystem.createDirectory('derisor_bridge')
        love.filesystem.write('derisor_bridge/bootstrap-status.txt',
            tostring(os.time()) .. ' ' .. tostring(message) .. '\n')
    end)
end
local save_directory = 'unavailable'
pcall(function() save_directory = love.filesystem.getSaveDirectory() end)
record_status('bootstrap-entered; save=' .. tostring(save_directory) .. '; update=' .. type(love.update))

local bridge_path = 'Mods/derisor-bridge/bridge.lua'
local loaded, chunk_or_error = pcall(love.filesystem.load, bridge_path)
if not loaded or type(chunk_or_error) ~= 'function' then
    local message = 'Derisor Bridge could not load ' .. bridge_path .. ': ' .. tostring(chunk_or_error)
    print(message)
    record_status(message)
    pcall(function()
        love.filesystem.createDirectory('derisor_bridge')
        love.filesystem.write('derisor_bridge/bootstrap-error.txt', message .. '\n')
    end)
else
    local initialized, bridge_or_error = pcall(chunk_or_error)
    if not initialized or type(bridge_or_error) ~= 'table' or type(bridge_or_error.tick) ~= 'function' then
        local message = 'Derisor Bridge initialization failed: ' .. tostring(bridge_or_error)
        print(message)
        record_status(message)
        pcall(function()
            love.filesystem.createDirectory('derisor_bridge')
            love.filesystem.write('derisor_bridge/bootstrap-error.txt', message .. '\n')
        end)
    else
        local original_update = love.update
        local started, start_error = pcall(bridge_or_error.start)
        if not started then
            local message = 'Derisor Bridge IPC worker failed to start: ' .. tostring(start_error)
            print(message)
            record_status(message)
            pcall(function()
                love.filesystem.createDirectory('derisor_bridge')
                love.filesystem.write('derisor_bridge/bootstrap-error.txt', message .. '\n')
            end)
        elseif type(original_update) ~= 'function' then
            local message = 'Derisor Bridge could not wrap love.update: callback is missing'
            print(message)
            record_status(message)
        else
            record_status('worker-started; save=' .. tostring(save_directory))
            local first_update = true
            love.update = function(dt)
                original_update(dt)
                if first_update then
                    first_update = false
                    record_status('first-update; save=' .. tostring(save_directory))
                end
                local ok, failure = pcall(bridge_or_error.tick, dt)
                if not ok then pcall(bridge_or_error.report, failure) end
            end
            local original_quit = love.quit
            love.quit = function(...)
                pcall(bridge_or_error.stop)
                if type(original_quit) == 'function' then return original_quit(...) end
            end
        end
    end
end
