-- Derisor Bridge game-side adapter for the installed Balatro/LÖVE build.
-- HTTP and Python work happen in another process; this file only performs
-- bounded local file reads/writes during love.update and calls game callbacks.
local Bridge = {
    version = '1.0.0',
    root = 'derisor_bridge',
    poll_interval = 0.10,
    publish_interval = 0.20,
    last_poll = 0,
    last_publish = 0,
    state_revision = 0,
    action_revision = 0,
    previous_state_signature = nil,
    previous_action_signature = nil,
    session_id = nil,
    processed = {},
    processed_order = {},
    errors = 0,
    last_error = nil,
    loaded_at = os.time(),
    worker_thread = nil,
    worker_failure_seen = false,
    worker_in = nil,
    worker_out = nil,
    worker_results = nil,
    worker_control = nil,
}

local ARR_MT = {__derisor_array = true}
local JSON_NULL = {}
local function array()
    return setmetatable({}, ARR_MT)
end

local JSON = {}
local function quote_json(value)
    local out = {'"'}
    for index = 1, #value do
        local byte = value:byte(index)
        if byte == 34 then out[#out + 1] = '\\"'
        elseif byte == 92 then out[#out + 1] = '\\\\'
        elseif byte == 8 then out[#out + 1] = '\\b'
        elseif byte == 9 then out[#out + 1] = '\\t'
        elseif byte == 10 then out[#out + 1] = '\\n'
        elseif byte == 12 then out[#out + 1] = '\\f'
        elseif byte == 13 then out[#out + 1] = '\\r'
        elseif byte < 32 then out[#out + 1] = string.format('\\u%04x', byte)
        else out[#out + 1] = string.char(byte) end
    end
    out[#out + 1] = '"'
    return table.concat(out)
end

local function is_array(value)
    local mt = getmetatable(value)
    return mt ~= nil and mt.__derisor_array == true
end

local function encode_json(value, seen, depth)
    if depth > 32 then error('JSON nesting limit exceeded') end
    local kind = type(value)
    if value == JSON_NULL or kind == 'nil' then return 'null' end
    if kind == 'boolean' then return value and 'true' or 'false' end
    if kind == 'number' then
        if value ~= value or value == math.huge or value == -math.huge then return 'null' end
        return string.format('%.17g', value)
    end
    if kind == 'string' then return quote_json(value) end
    if kind ~= 'table' then return 'null' end
    if seen[value] then error('cyclic JSON value') end
    seen[value] = true
    local parts = {}
    if is_array(value) then
        for index = 1, #value do
            parts[#parts + 1] = encode_json(value[index], seen, depth + 1)
        end
        seen[value] = nil
        return '[' .. table.concat(parts, ',') .. ']'
    end
    local keys = {}
    for key in pairs(value) do
        if type(key) == 'string' then keys[#keys + 1] = key end
    end
    table.sort(keys)
    for _, key in ipairs(keys) do
        parts[#parts + 1] = quote_json(key) .. ':' .. encode_json(value[key], seen, depth + 1)
    end
    seen[value] = nil
    return '{' .. table.concat(parts, ',') .. '}'
end

function JSON.encode(value)
    return encode_json(value, {}, 0)
end

local function utf8_codepoint(code)
    if code < 128 then return string.char(code) end
    if code < 2048 then return string.char(192 + math.floor(code / 64), 128 + code % 64) end
    if code < 65536 then
        return string.char(224 + math.floor(code / 4096), 128 + math.floor(code / 64) % 64, 128 + code % 64)
    end
    return string.char(240 + math.floor(code / 262144), 128 + math.floor(code / 4096) % 64,
        128 + math.floor(code / 64) % 64, 128 + code % 64)
end

local function decode_json(source)
    if type(source) ~= 'string' or #source > 16384 then error('JSON input too large') end
    local position, length = 1, #source
    local function skip_space()
        while position <= length and source:sub(position, position):match('%s') do position = position + 1 end
    end
    local function parse_string()
        if source:sub(position, position) ~= '"' then error('expected JSON string') end
        position = position + 1
        local out = {}
        while position <= length do
            local ch = source:sub(position, position)
            position = position + 1
            if ch == '"' then return table.concat(out) end
            if ch == '\\' then
                local escaped = source:sub(position, position)
                position = position + 1
                local simple = {['"']='"', ['\\']='\\', ['/']='/', b='\b', f='\f', n='\n', r='\r', t='\t'}
                if simple[escaped] then
                    out[#out + 1] = simple[escaped]
                elseif escaped == 'u' then
                    local hex = source:sub(position, position + 3)
                    if #hex ~= 4 or not hex:match('^%x%x%x%x$') then error('invalid unicode escape') end
                    local code = tonumber(hex, 16)
                    position = position + 4
                    if code >= 55296 and code <= 56319 then
                        if source:sub(position, position + 1) ~= '\\u' then error('missing low surrogate') end
                        local low_hex = source:sub(position + 2, position + 5)
                        if #low_hex ~= 4 or not low_hex:match('^%x%x%x%x$') then error('invalid low surrogate') end
                        local low = tonumber(low_hex, 16)
                        if low < 56320 or low > 57343 then error('invalid low surrogate') end
                        code = 65536 + (code - 55296) * 1024 + low - 56320
                        position = position + 6
                    elseif code >= 56320 and code <= 57343 then error('orphan low surrogate') end
                    out[#out + 1] = utf8_codepoint(code)
                else error('invalid JSON escape') end
            else
                if ch:byte() < 32 then error('control character in JSON string') end
                out[#out + 1] = ch
            end
        end
        error('unterminated JSON string')
    end
    local parse_value
    local function parse_array()
        position = position + 1
        local result = array()
        skip_space()
        if source:sub(position, position) == ']' then position = position + 1; return result end
        while true do
            result[#result + 1] = parse_value()
            skip_space()
            local ch = source:sub(position, position)
            if ch == ']' then position = position + 1; return result end
            if ch ~= ',' then error('expected comma in JSON array') end
            position = position + 1
            skip_space()
        end
    end
    local function parse_object()
        position = position + 1
        local result, seen_keys = {}, {}
        skip_space()
        if source:sub(position, position) == '}' then position = position + 1; return result end
        while true do
            local key = parse_string()
            if seen_keys[key] then error('duplicate JSON object key') end
            seen_keys[key] = true
            skip_space()
            if source:sub(position, position) ~= ':' then error('expected colon in JSON object') end
            position = position + 1
            skip_space()
            result[key] = parse_value()
            skip_space()
            local ch = source:sub(position, position)
            if ch == '}' then position = position + 1; return result end
            if ch ~= ',' then error('expected comma in JSON object') end
            position = position + 1
            skip_space()
        end
    end
    parse_value = function()
        skip_space()
        local ch = source:sub(position, position)
        if ch == '"' then return parse_string() end
        if ch == '{' then return parse_object() end
        if ch == '[' then return parse_array() end
        if source:sub(position, position + 3) == 'true' then position = position + 4; return true end
        if source:sub(position, position + 4) == 'false' then position = position + 5; return false end
        if source:sub(position, position + 3) == 'null' then position = position + 4; return JSON_NULL end
        local tail = source:sub(position)
        local number = tail:match('^-?%d+%.?%d*[eE]?[+-]?%d*')
        if number and number ~= '' and number ~= '-' then
            local parsed = tonumber(number)
            if parsed ~= nil then position = position + #number; return parsed end
        end
        error('invalid JSON value')
    end
    local result = parse_value()
    skip_space()
    if position <= length then error('trailing JSON data') end
    return result
end

local function safe_string(value, limit)
    if type(value) ~= 'string' then return nil end
    if #value > (limit or 160) then return value:sub(1, limit or 160) end
    return value
end

local function safe_number(value)
    if type(value) == 'number' and value == value and value ~= math.huge and value ~= -math.huge then return value end
    if type(value) == 'string' then
        local parsed = tonumber(value)
        if parsed and parsed == parsed and parsed ~= math.huge and parsed ~= -math.huge then return parsed end
    end
    return nil
end

local function scalar_or_small_table(value, depth)
    depth = depth or 0
    if depth > 2 then return nil end
    local kind = type(value)
    if kind == 'number' then return safe_number(value) end
    if kind == 'boolean' then return value end
    if kind == 'string' then return safe_string(value, 100) end
    if kind == 'table' then
        local result, count = {}, 0
        for key, item in pairs(value) do
            if (type(key) == 'string' or type(key) == 'number') and count < 8 then
                local child = scalar_or_small_table(item, depth + 1)
                if child ~= nil then result[tostring(key)] = child; count = count + 1 end
            end
        end
        if count > 0 then return result end
    end
    return nil
end

local function safe_local_name(card)
    local center = card and card.config and card.config.center
    if center and type(localize) == 'function' and center.key and center.set then
        local ok, localized = pcall(localize, {type = 'name_text', set = center.set, key = center.key})
        if ok and type(localized) == 'string' and localized ~= '' and localized ~= 'ERROR' and localized ~= 'UNDEFINED' then return localized end
    end
    local ability = card and card.ability or {}
    return safe_string(ability.name, 100) or safe_string(center and center.name, 100) or safe_string(center and center.key, 100) or 'Unknown'
end

local function card_id(card, area_name, index)
    local identity = card and (card.ID or card.playing_card or card.sort_id)
    if identity == nil then identity = index end
    return area_name .. ':' .. tostring(identity)
end

local function edition_key(card)
    local edition = card and card.edition
    if type(edition) ~= 'table' then return nil end
    if edition.polychrome then return 'e_polychrome' end
    if edition.holo or edition.holographic then return 'e_holo' end
    return safe_string(edition.key or edition.type or edition.name, 60)
end

local function card_chips(card)
    if card and type(card.get_chip_bonus) == 'function' then
        local ok, value = pcall(card.get_chip_bonus, card)
        if ok then
            local numeric = safe_number(value)
            if numeric then return numeric end
        end
    end
    return safe_number(card and card.base and (card.base.nominal or card.base.id)) or 0
end

local function visible_card(card, area_name, index)
    -- An API observation must not reveal the identity under a card back.
    if card and card.facing == 'back' then
        return {id = card_id(card, area_name, index), index = index - 1,
                area = area_name, face_down = true,
                highlighted = not not card.highlighted}
    end
    local ability = card and card.ability or {}
    local center = card and card.config and card.config.center or {}
    local base = card and card.base or {}
    local properties = {}
    local allowed = {'extra', 'mult', 't_mult', 'x_mult', 'chips', 'p_dollars', 'perma_bonus', 'perma_mult', 'perma_x_mult', 'd_size', 'h_size', 'dollars', 'h_mult'}
    for _, key in ipairs(allowed) do
        local value = scalar_or_small_table(ability[key])
        if value ~= nil then properties[key] = value end
    end
    local result = {
        id = card_id(card, area_name, index),
        index = index - 1,
        area = area_name,
        name = safe_local_name(card),
        center_key = safe_string(center.key, 100),
        set = safe_string(ability.set or center.set, 40),
        rank = safe_string(base.value or base.name, 40),
        rank_id = type(base.id) == 'number' and base.id or nil,
        suit = safe_string(base.suit, 40),
        chips = card_chips(card),
        enhancement_key = (type(center.key) == 'string' and center.key:sub(1, 2) == 'm_') and center.key or nil,
        edition_key = edition_key(card),
        seal = safe_string(card and card.seal, 30),
        debuffed = not not (card and card.debuff),
        eternal = not not ability.eternal,
        rental = not not ability.rental,
        perishable = not not ability.perishable,
        perish_tally = safe_number(ability.perish_tally),
        cost = safe_number(card and card.cost),
        sell_value = safe_number(card and card.sell_cost),
        highlighted = not not (card and card.highlighted),
        visible_properties = properties,
    }
    if (ability.set or center.set)=='Booster' then
        result.pack={kind=safe_string(center.kind,30),size=safe_number(ability.extra or (center.config or {}).extra),
            choose=safe_number((center.config or {}).choose) or 1}
    end
    return result
end

-- The deck viewer exposes an unordered multiset, not the draw sequence.
-- Iterate the owned-card collection, reduce to rank/suit COUNTS and emit
-- them in canonical rank/suit order. Never export card IDs or pool indices.
local function public_remaining_deck_counts()
    if not G or not G.deck or type(G.playing_cards) ~= 'table' then return nil end
    for _, card in ipairs((G.hand and G.hand.cards) or {}) do
        if card.facing == 'back' then return nil end
    end
    local suits = {'Hearts', 'Clubs', 'Diamonds', 'Spades'}
    local counts, total = {}, 0
    for _, card in ipairs(G.playing_cards) do
        if card.area == G.deck then
            local rank, suit = card.base and card.base.id, card.base and card.base.suit
            if type(rank) ~= 'number' or rank < 2 or rank > 14 or rank % 1 ~= 0 then return nil end
            local valid_suit = false
            for _, name in ipairs(suits) do if name == suit then valid_suit = true end end
            if not valid_suit then return nil end
            local key = tostring(rank) .. ':' .. suit
            counts[key] = counts[key] or {count = 0, stone_count = 0}
            counts[key].count = counts[key].count + 1
            if card.config and card.config.center and card.config.center.key == 'm_stone' then
                counts[key].stone_count = counts[key].stone_count + 1
            end
            total = total + 1
        end
    end
    if total ~= #(G.deck.cards or {}) then return nil end
    local result = array()
    for rank = 2, 14 do
        for _, suit in ipairs(suits) do
            local value = counts[tostring(rank) .. ':' .. suit]
            if value then result[#result + 1] = {rank_id = rank, suit = suit,
                count = value.count, stone_count = value.stone_count} end
        end
    end
    return result
end

local function visible_area(area, name)
    local result = array()
    if not area or type(area.cards) ~= 'table' then return result end
    for index, card in ipairs(area.cards) do result[#result + 1] = visible_card(card, name, index) end
    return result
end

-- Vanilla end_round sets won before deciding game_over on the final boss.
-- win_notified is set only in the surviving branch (including saved runs).
local function confirmed_win(game)
    return not not (game and game.won and game.win_notified)
end

local function phase_name()
    if not G or not G.STATES then return 'UNKNOWN' end
    for name, value in pairs(G.STATES) do
        if value == G.STATE and type(name) == 'string' then return name end
    end
    return 'STATE_' .. tostring(G.STATE)
end

local function game_locked()
    if not G then return true end
    if G.SETTINGS and G.SETTINGS.paused then return true end
    if G.CONTROLLER then
        if G.CONTROLLER.locked then return true end
        for _, locked in pairs(G.CONTROLLER.locks or {}) do
            if locked then return true end
        end
    end
    if G.GAME and safe_number(G.GAME.STOP_USE) and G.GAME.STOP_USE > 0 then return true end
    if G.STATE == nil then return true end
    return false
end

local function card_can_buy(card)
    if not (G and G.FUNCS and card) then return false end
    local set_name = card.ability and card.ability.set
    local callback, button = G.FUNCS.can_buy, 'buy_from_shop'
    if set_name == 'Voucher' then callback, button = G.FUNCS.can_redeem, 'use_card' end
    if set_name == 'Booster' then callback, button = G.FUNCS.can_open, 'use_card' end
    if type(callback) ~= 'function' then return false end
    local element = {config = {ref_table = card}}
    local ok = pcall(callback, element)
    if not ok or element.config.button ~= button then return false end
    -- The vanilla helper calls alert_no_space on failure, which is a visual
    -- side effect. Derive the same capacity check from visible area sizes.
    if set_name == 'Joker' then
        local negative = card.edition and card.edition.negative and 1 or 0
        if #((G.jokers and G.jokers.cards) or {}) >= (safe_number(G.jokers and G.jokers.config and G.jokers.config.card_limit) or 0) + negative then return false end
    elseif card.ability and card.ability.consumeable then
        local negative = card.edition and card.edition.negative and 1 or 0
        if #((G.consumeables and G.consumeables.cards) or {}) >= (safe_number(G.consumeables and G.consumeables.config and G.consumeables.config.card_limit) or 0) + negative then return false end
    elseif set_name ~= 'Voucher' and set_name ~= 'Booster' and set_name ~= 'Default' and set_name ~= 'Enhanced' then
        return false
    end
    return true
end

local function available_blind_button(blind_name, button_id)
    local boxes = G and G.blind_select_opts
    local box = boxes and boxes[string.lower(tostring(blind_name or ''))]
    if not box or type(box.get_UIE_by_ID) ~= 'function' then return nil end
    local ok, element = pcall(box.get_UIE_by_ID, box, button_id)
    if ok then return element end
    return nil
end

local function can_reroll_shop()
    if not (G and G.FUNCS and type(G.FUNCS.can_reroll) == 'function') then return false end
    local element = {config = {}}
    local ok = pcall(G.FUNCS.can_reroll, element)
    return ok and element.config.button == 'reroll_shop'
end

local function card_can_sell(card)
    if not card or type(card.can_sell_card) ~= 'function' then return false end
    local ok, allowed = pcall(card.can_sell_card, card)
    return ok and not not allowed
end

local function card_can_use(card)
    if not card or type(card.can_use_consumeable) ~= 'function' then return false end
    local ok, allowed = pcall(card.can_use_consumeable, card)
    return ok and not not allowed
end

local function card_can_buy_and_use(card)
    if not (G and G.FUNCS and type(G.FUNCS.can_buy_and_use)=='function' and card and card.ability and card.ability.consumeable) then return false end
    local element={config={ref_table=card,id='buy_and_use'},UIBox={states={visible=true}}}
    local ok=pcall(G.FUNCS.can_buy_and_use,element)
    return ok and element.config.button=='buy_from_shop'
end

local function can_continue()
    if not (G and G.FUNCS and type(G.FUNCS.can_continue) == 'function') then return false end
    local element = {config = {func = true}}
    local ok, allowed = pcall(G.FUNCS.can_continue, element)
    return ok and not not allowed
end

local function profile_has_save()
    local profile = G and G.SETTINGS and G.SETTINGS.profile
    if profile == nil or type(love.filesystem.getInfo) ~= 'function' then return false end
    local ok, info = pcall(love.filesystem.getInfo, tostring(profile) .. '/save.jkr')
    return ok and info ~= nil
end

local function can_skip_pack()
    if not (G and G.FUNCS and type(G.FUNCS.can_skip_booster) == 'function') then return false end
    local element = {config = {}}
    local ok = pcall(G.FUNCS.can_skip_booster, element)
    return ok and element.config.button == 'skip_booster'
end

local function can_select_pack_card(card)
    if not (G and G.FUNCS and type(G.FUNCS.can_select_card) == 'function') then return false end
    local element = {config = {ref_table = card}}
    local ok = pcall(G.FUNCS.can_select_card, element)
    return ok and element.config.button == 'use_card'
end

local function actions_for(phase)
    local actions = array()
    if phase=='GAME_OVER' or (G and G.GAME and confirmed_win(G.GAME) and phase~='MENU') then
        actions[#actions+1]={type='return_to_menu',parameters={},preconditions=array(),choices=array()}
        return actions
    end
    local ready = not game_locked()
    if not ready then return actions end
    local function add(kind, params, limits, choices)
        local item = {type = kind, parameters = params or {}, preconditions = array(), choices = choices or array()}
        for _, requirement in ipairs(limits or {}) do item.preconditions[#item.preconditions + 1] = requirement end
        actions[#actions + 1] = item
    end
    local card_ids = function(cards, area_name)
        local result = array()
        if type(cards) == 'table' then
            for index, card in ipairs(cards) do
                local name = area_name or (card.area and card.area.config and card.area.config.type) or 'area'
                result[#result + 1] = card_id(card, name, index)
            end
        end
        return result
    end
    if phase == 'MENU' then
        if can_continue() then
            add('continue_run', {}, {'a compatible save exists in the selected profile'})
        elseif not profile_has_save() then
            local selected_deck = G and G.GAME and G.GAME.viewed_back and G.GAME.viewed_back.key or nil
            add('start_run', {stake = {type = 'integer', minimum = 1, maximum = 8}, deck = selected_deck},
                {'the selected profile has no saved run to overwrite'})
        end
    elseif phase == 'BLIND_SELECT' then
        if G.blind_select and G.GAME and G.GAME.blind_on_deck
            and available_blind_button(G.GAME.blind_on_deck, 'select_blind_button') then
            add('select_blind', {blind = G.GAME.blind_on_deck}, {'selects the blind currently offered by the game'})
        end
        local blind_name = G and G.GAME and G.GAME.blind_on_deck
        local blind_box = G and G.blind_select_opts and blind_name and G.blind_select_opts[string.lower(blind_name)]
        if blind_box and type(blind_box.get_UIE_by_ID) == 'function' then
            local ok, tag_container = pcall(blind_box.get_UIE_by_ID, blind_box, 'tag_container')
            if ok and tag_container and tag_container.config and tag_container.config.ref_table then
                add('skip_blind', {blind = blind_name}, {'a visible skip tag is present on the currently offered blind'})
            end
        end
        if #((G.jokers and G.jokers.cards) or {}) > 1 then
            add('reorder_jokers', {order = card_ids(G.jokers.cards, 'jokers')}, {'order is a complete permutation of owned jokers'})
        end
    elseif phase == 'SELECTING_HAND' then
        local hand = G.hand and G.hand.cards or {}
        local hand_ids = card_ids(hand, 'hand')
        if #hand > 0 and G.GAME and G.GAME.current_round and G.GAME.current_round.hands_left > 0 and not (G.GAME.blind and G.GAME.blind.block_play) then
            local required = (G.GAME.blind and G.GAME.blind.name == 'The Psychic') and 5 or nil
            add('play_cards', {cards = {type = 'array', item_ids = hand_ids, minimum = required or 1,
                                        maximum = math.min(5, #hand), required_count = required}},
                {'selection is validated with the same game callback used by the Play button'})
        end
        if #hand > 0 and G.GAME and G.GAME.current_round and G.GAME.current_round.discards_left > 0 then
            add('discard_cards', {cards = {type = 'array', item_ids = hand_ids, minimum = 1,
                                           maximum = math.min(#hand, G.discard and G.discard.config and G.discard.config.card_limit or #hand)}},
                {'requires at least one discard and an unused discard'})
        end
        add('select_cards', {cards = {type = 'array', item_ids = hand_ids, minimum = 0,
                                      maximum = G.hand and G.hand.config and G.hand.config.highlighted_limit or 5}},
            {'changes only the current visible selection'})
        local consumables = array()
        for index, card in ipairs((G.consumeables and G.consumeables.cards) or {}) do
            consumables[#consumables + 1] = {id = card_id(card, 'consumables', index), name = safe_local_name(card),
                required_selection = safe_number(card.ability and card.ability.consumeable and card.ability.consumeable.max_highlighted) or 0}
        end
        if #consumables > 0 then
            add('use_consumable', {id = {type = 'string', item_ids = consumables},
                                   cards = {type = 'array', optional = true, item_ids = hand_ids}},
                {'each item is checked by Card:can_use_consumeable before execution'}, consumables)
        end
        if #hand > 1 and G.FUNCS and type(G.FUNCS.sort_hand_value)=='function' and type(G.FUNCS.sort_hand_suit)=='function' then
            add('sort_hand',{mode={type='string',enum={'rank','suit'}}},{'calls the same native callbacks as the Rank and Suit buttons'})
        end
        if #hand > 1 then add('reorder_cards', {area = 'hand', order = hand_ids}, {'order is a complete permutation of current hand IDs'}) end
        local sellable = array()
        for index,card in ipairs((G.jokers and G.jokers.cards) or {}) do
            if card_can_sell(card) then sellable[#sellable+1]=card_id(card,'jokers',index) end
        end
        if #sellable>0 then
            add('sell_item',{id={type='string',item_ids=sellable}}, {'Joker passes Card:can_sell_card during hand selection'})
        end
        if #((G.jokers and G.jokers.cards) or {}) > 1 then
            add('reorder_jokers', {order = card_ids(G.jokers.cards, 'jokers')}, {'order is a complete permutation of owned jokers'})
        end
    elseif phase == 'SHOP' then
        local shop_areas = {{'jokers', G.shop_jokers}, {'vouchers', G.shop_vouchers},
                            {'boosters', G.shop_booster}, {'consumables', G.shop_consumeables}}
        local buyable, sellable, instant = array(), array(), array()
        for _, pair in ipairs(shop_areas) do
            local area_name, area = pair[1], pair[2]
            for index, card in ipairs((area and area.cards) or {}) do
                local view = visible_card(card, area_name, index)
                if card_can_buy(card) then buyable[#buyable + 1] = view end
                if card_can_buy_and_use(card) then instant[#instant+1]=view end
            end
        end
        for _, pair in ipairs({{'jokers', G.jokers}, {'consumables', G.consumeables}}) do
            local area_name, area = pair[1], pair[2]
            for index, card in ipairs((area and area.cards) or {}) do
                if card_can_sell(card) then sellable[#sellable + 1] = visible_card(card, area_name, index) end
            end
        end
        local function ids_from_views(rows)
            local result = array()
            for _, row in ipairs(rows) do result[#result + 1] = row.id end
            return result
        end
        if #buyable > 0 then add('buy_item', {id = {type = 'string', item_ids = ids_from_views(buyable)}},
            {'item is affordable and has space according to the current game checks'}, buyable) end
        if #instant>0 then add('buy_and_use_item',{id={type='string',item_ids=ids_from_views(instant)}},
            {'native buy_and_use callback; does not reserve a consumable slot'},instant) end
        if #sellable > 0 then add('sell_item', {id = {type = 'string', item_ids = ids_from_views(sellable)}},
            {'item passes Card:can_sell_card'}, sellable) end
        if can_reroll_shop() then add('reroll_shop', {}, {'the in-game affordability check allows a shop reroll'}) end
        local consumables = array()
        for index, card in ipairs((G.consumeables and G.consumeables.cards) or {}) do
            consumables[#consumables + 1] = {id = card_id(card, 'consumables', index), name = safe_local_name(card),
                required_selection = safe_number(card.ability and card.ability.consumeable and card.ability.consumeable.max_highlighted) or 0}
        end
        if #consumables > 0 then add('use_consumable', {id = {type = 'string', item_ids = consumables},
            cards = {type = 'array', optional = true, item_ids = array()}}, {'item passes Card:can_use_consumeable'}, consumables) end
        if #((G.jokers and G.jokers.cards) or {}) > 1 then
            add('reorder_jokers', {order = card_ids(G.jokers.cards, 'jokers')}, {'order is a complete permutation of owned jokers'})
        end
        add('cash_out', {}, {'closes the current shop and advances to blind selection'})
    elseif phase == 'ROUND_EVAL' then
        add('cash_out', {}, {'continues after the round result animation'})
    elseif phase == 'TAROT_PACK' or phase == 'SPECTRAL_PACK' or phase == 'STANDARD_PACK'
        or phase == 'BUFFOON_PACK' or phase == 'PLANET_PACK' then
        local choices = array()
        for index, card in ipairs((G.pack_cards and G.pack_cards.cards) or {}) do
            local target=(card.ability and card.ability.consumeable) or {}
            local minimum=safe_number(target.min_highlighted) or (target.max_highlighted and 1 or 0)
            local possible_targets=target.max_highlighted and #((G.hand and G.hand.cards) or {})>=minimum
            if can_select_pack_card(card) or possible_targets then
                choices[#choices + 1] = visible_card(card, 'pack', index)
            end
        end
        if #choices > 0 then
            add('choose_pack_item', {id = {type = 'string', item_ids = choices},
                cards={type='array',optional=true,item_ids=card_ids((G.hand and G.hand.cards) or {},'hand')}},
                {'visible targets are selected first; the choice is validated by the game before calling use_card'}, choices)
        end
        local sellable=array()
        for index,card in ipairs((G.jokers and G.jokers.cards) or {}) do
            if card_can_sell(card) then sellable[#sellable+1]=card_id(card,'jokers',index) end
        end
        if #sellable>0 then add('sell_item',{id={type='string',item_ids=sellable}},{'native can_sell_card permits the owned Joker in this pack'}) end
        if can_skip_pack() then add('skip_pack', {}, {'the in-game booster skip callback currently allows skipping'}) end
    elseif phase == 'GAME_OVER' then
        add('return_to_menu', {}, {'uses the normal in-game return to menu callback'})
    end
    return actions
end

local function visible_vouchers(game)
    local result = array()
    for key, owned in pairs((game and game.used_vouchers) or {}) do
        if owned then
            local center = G and G.P_CENTERS and G.P_CENTERS[key]
            result[#result + 1] = {id = tostring(key), name = safe_string(center and center.name, 100) or tostring(key)}
        end
    end
    table.sort(result, function(a, b) return a.id < b.id end)
    return result
end

local MODIFIER_KEYS = {'no_blind_reward', 'no_interest', 'no_shop_jokers', 'no_shop_tarots', 'no_shop_planets',
    'no_shop_vouchers', 'no_shop_booster', 'no_tags', 'all_eternal', 'erratic_suits_and_ranks',
    'no_discards', 'no_hand_size', 'no_extra_hand_money', 'no_reward', 'no_shop'}

local function visible_modifiers(game)
    local result = {}
    local modifiers = game and game.modifiers or {}
    for _, key in ipairs(MODIFIER_KEYS) do
        local value = scalar_or_small_table(modifiers[key])
        if value ~= nil and value ~= false then result[key] = value end
    end
    return result
end

-- Public deck-view composition. No instance IDs, locations, draw order,
-- pseudorandom values, or future blind identities are exported.
local function public_card_fact(card)
    local base, ability = card.base or {}, card.ability or {}
    local center = card.config and card.config.center or {}
    local rank = safe_number(base.id)
    if not rank or rank < 2 or rank > 14 then return nil end
    local fact = {rank_id=rank, suit=safe_string(base.suit,20),
        nominal_chips=safe_number(base.nominal) or (rank==14 and 11 or math.min(10,rank)),
        enhancement_key=type(center.key)=='string' and center.key:sub(1,2)=='m_' and center.key or nil,
        edition_key=edition_key(card), seal=safe_string(card.seal,20),
        visible_properties={perma_bonus=safe_number(ability.perma_bonus) or 0}}
    return fact
end

local function deck_multiset(area)
    if not G or type(G.playing_cards) ~= 'table' then return nil end
    local groups = {}
    for _, card in ipairs(G.playing_cards) do
        if area == nil or card.area == area then
            local fact=public_card_fact(card)
            if not fact then return nil end
            local key = JSON.encode(fact)
            if groups[key] then groups[key].count=groups[key].count+1
            else fact.count=1;groups[key]=fact end
        end
    end
    local keys, result = {}, array()
    for key in pairs(groups) do keys[#keys+1]=key end
    table.sort(keys)
    for _, key in ipairs(keys) do result[#result+1]=groups[key] end
    return result
end

-- Facts remembered only while their faces were publicly visible. Identity
-- information is grouped anonymously when cards leave the hand.
local function knowledge_epoch(game)
    return tostring(game and game.round)..':'..tostring(game and game.blind and game.blind.name)
end
local function public_signature()
    return JSON.encode(deck_multiset(nil))
end
local function public_pareidolia()
    for _, card in ipairs((G and G.jokers and G.jokers.cards) or {}) do
        if card.ability and card.ability.name=='Pareidolia' and not card.debuff then return true end
    end
    return false
end
local function hand_ids()
    local result=array()
    for i, card in ipairs((G and G.hand and G.hand.cards) or {}) do result[#result+1]=card_id(card,'hand',i) end
    return result
end
local function install_flip_observer()
    if Bridge.flip_observer_installed or not (Blind and type(Blind.stay_flipped)=='function') then return end
    local original=Blind.stay_flipped
    Bridge.hidden_context=setmetatable({}, {__mode='k'})
    Blind.stay_flipped=function(self,area,card)
        -- Exactly one original call: no extra is_face/Stone/random query.
        local stays=original(self,area,card)
        if stays and G and area==G.hand then
            Bridge.hidden_context[card]={epoch=knowledge_epoch(G.GAME),signature=public_signature(),
                face_only=self.name=='The Mark' and not public_pareidolia()}
        end
        return stays
    end
    Bridge.flip_observer_installed=true
end
local function observe_public_cards(game,phase)
    if not G then return end
    local epoch=knowledge_epoch(game)
    if Bridge.public_game~=game or Bridge.public_epoch~=epoch then
        Bridge.public_seen=setmetatable({}, {__mode='k'})
        Bridge.public_observation_started=false
        Bridge.public_game=game;Bridge.public_epoch=epoch
    end
    -- Do not carry leftover faces across a shuffle/new-round transition.
    if phase=='SELECTING_HAND' then Bridge.public_observation_started=true end
    if not Bridge.public_observation_started or
        (phase~='SELECTING_HAND' and phase~='HAND_PLAYED' and phase~='DRAW_TO_HAND') then return end
    for _, area in ipairs({G.hand or {},G.play or {}}) do
        for _, card in ipairs(area.cards or {}) do
            if card.facing~='back' then
                local fact=public_card_fact(card)
                if fact then Bridge.public_seen[card]=fact end
            end
        end
    end
end
local function visibility_info(game,phase)
    if not G then return {schema_version=1,ordering={verified=false},known_unavailable=array(),hidden_constraints=array()} end
    observe_public_cards(game,phase)
    local epoch=knowledge_epoch(game)
    local groups={}
    for _, card in ipairs(G.playing_cards or {}) do
        local fact=Bridge.public_seen[card]
        if fact and card.area and (card.area==G.play or card.area==G.discard) then
            local key=JSON.encode(fact)
            if groups[key] then groups[key].count=groups[key].count+1
            else
                local copy={};for k,v in pairs(fact) do copy[k]=v end
                copy.count=1;groups[key]=copy
            end
        end
    end
    local keys, unavailable={},array()
    for key in pairs(groups) do keys[#keys+1]=key end
    table.sort(keys)
    for _,key in ipairs(keys) do unavailable[#unavailable+1]=groups[key] end
    local ids=hand_ids();local order={mode='none',verified=false}
    local recorded=Bridge.verified_hand_order
    if recorded and recorded.game==game and recorded.epoch==epoch and JSON.encode(recorded.ids)==JSON.encode(ids) then
        order={mode=recorded.mode,verified=true,ids=ids}
    end
    local contexts=array();local signature=public_signature()
    for i,card in ipairs((G.hand and G.hand.cards) or {}) do
        if card.facing=='back' then
            local known=Bridge.hidden_context and Bridge.hidden_context[card]
            contexts[#contexts+1]={id=ids[i],face_only=known and known.epoch==epoch
                and known.signature==signature and known.face_only or false}
        end
    end
    return {schema_version=1,ordering=order,known_unavailable=unavailable,hidden_constraints=contexts,
        normal_probability=safe_number(game and game.probabilities and game.probabilities.normal),
        knowledge_scope='face-up hand/play observations in current blind; no hidden-ID identity lookup'}
end

local function shop_analysis(game)
    if not game then return nil end
    local hidden = false
    for _, card in ipairs((G.hand and G.hand.cards) or {}) do if card.facing=='back' then hidden=true end end
    local showman=false
    for _, card in ipairs((G.jokers and G.jokers.cards) or {}) do
        if card.ability and card.ability.name=='Showman' and not card.debuff then showman=true end
    end
    local pools=nil
    if G.P_CENTER_POOLS then
        pools={Joker=array(),Tarot=array(),Planet=array(),Spectral=array()}
        for category, result in pairs(pools) do
            for _, center in ipairs(G.P_CENTER_POOLS[category] or {}) do
                local add=(center.unlocked~=false or center.rarity==4)
                    and not ((game.used_jokers or {})[center.key] and not showman)
                    and not (game.banned_keys or {})[center.key]
                if center.config and center.config.softlock then
                    local hand=(game.hands or {})[center.config.hand_type]
                    add=add and hand and (hand.played or 0)>0
                end
                if center.enhancement_gate then
                    local found=false
                    for _, card in ipairs(G.playing_cards or {}) do
                        if card.config and card.config.center and card.config.center.key==center.enhancement_gate then found=true end
                    end
                    add=add and found
                end
                if center.no_pool_flag and (game.pool_flags or {})[center.no_pool_flag] then add=false end
                if center.yes_pool_flag and not (game.pool_flags or {})[center.yes_pool_flag] then add=false end
                if center.name=='The Soul' or center.name=='Black Hole' then add=false end
                if add then result[#result+1]=safe_string(center.name,100) end
            end
            table.sort(result)
        end
    end
    local special_shop_tags=array()
    local alters_shop={tag_uncommon=true,tag_rare=true,tag_negative=true,tag_foil=true,tag_holo=true,tag_polychrome=true,tag_coupon=true}
    for _,tag in ipairs(game.tags or {}) do
        if alters_shop[tag.key] and not tag.triggered then special_shop_tags[#special_shop_tags+1]=safe_string(tag.key,80) end
    end
    local kind=game.blind_on_deck
    -- blind_on_deck is refreshed by the blind-select UI, after leaving the
    -- shop. Use already public completed/skipped flags while still shopping.
    local states=game.round_resets and game.round_resets.blind_states
    if states then
        local function done(name)
            return states[name]=='Defeated' or states[name]=='Skipped' or states[name]=='Hide'
        end
        kind=done('Boss') and 'Small' or not done('Small') and 'Small' or not done('Big') and 'Big' or 'Boss'
    end
    local ante=game.round_resets and game.round_resets.ante
    local score_ante=game.round_resets and (game.round_resets.blind_ante or ante)
    local amount=nil
    if type(get_blind_amount)=='function' and type(ante)=='number' then
        local ok,value=pcall(get_blind_amount,score_ante)
        if ok then amount=safe_number(value) end
    end
    local played=array()
    for name, hand in pairs(game.hands or {}) do if (hand.played or 0)>0 then played[#played+1]=name end end
    table.sort(played)
    local telescope=nil
    if (game.used_vouchers or {}).v_telescope then
        local tally=0
        for _, name in ipairs(G.handlist or {}) do
            local hand=(game.hands or {})[name]
            if hand and hand.visible and (hand.played or 0)>tally then telescope=name;tally=hand.played end
        end
    end
    local modifiers=game.modifiers or {}
    local rewards={}
    for _, entry in ipairs({{'Small','bl_small'},{'Big','bl_big'}}) do
        local no_reward=type(modifiers.no_blind_reward)=='table' and modifiers.no_blind_reward[entry[1]]
        local prototype=G.P_BLINDS and G.P_BLINDS[entry[2]]
        if no_reward then rewards[entry[1]]=0
        elseif prototype then rewards[entry[1]]=safe_number(prototype.dollars) end
    end
    local base_hands=safe_number(game.round_resets and game.round_resets.hands)
    local base_discards=safe_number(game.round_resets and game.round_resets.discards)
    return {schema_version=1, market_schema_version=1, full_deck=deck_multiset(nil),
        bankruptcy_floor=safe_number(game.bankrupt_at),
        available_deck=not hidden and G.deck and deck_multiset(G.deck) or nil,
        composition_scope='unordered public deck viewer; no area-to-instance mapping',
        generation={nonordinary_shop_tags=special_shop_tags,weights={Joker=safe_number(game.joker_rate),Tarot=safe_number(game.tarot_rate),
            Planet=safe_number(game.planet_rate),Spectral=safe_number(game.spectral_rate),
            ['Playing Card']=safe_number(game.playing_card_rate)}, eligible=pools,telescope_hand=telescope,
            slots_per_reroll=safe_number(game.shop and game.shop.joker_max),
            special_allowed={['The Soul']=not (game.banned_keys or {}).c_soul and not ((game.used_jokers or {}).c_soul and not showman),
                ['Black Hole']=not (game.banned_keys or {}).c_soul and not (game.banned_keys or {}).c_black_hole and not ((game.used_jokers or {}).c_black_hole and not showman)},
            stickers={eternal=not not modifiers.enable_eternals_in_shop,
                perishable=not not modifiers.enable_perishables_in_shop,rental=not not modifiers.enable_rentals_in_shop,
                all_eternal=not not modifiers.all_eternal},
            fallbacks={Joker='Joker',Tarot='Strength',Planet='Pluto',Spectral='Incantation'}},
        pricing={schema_version=1,discount_percent=safe_number(game.discount_percent),
            inflation=safe_number(game.inflation),edition_rate=safe_number(game.edition_rate)},
        economy={interest_cap=safe_number(game.interest_cap),interest_amount=safe_number(game.interest_amount),
            no_interest=not not modifiers.no_interest,
            inflation=not not modifiers.inflation,
            dollars_per_unused_hand=modifiers.no_extra_hand_money and 0 or (safe_number(modifiers.money_per_hand) or 1),
            dollars_per_unused_discard=safe_number(modifiers.money_per_discard) or 0,
            rental_rate=safe_number(game.rental_rate) or 3,reward_by_kind=rewards},
        next_blind={kind=safe_string(kind,20),
            score=amount and amount*(kind=='Big' and 1.5 or kind=='Boss' and 2 or 1) or nil,
            source=kind=='Boss' and 'standard_boss_score_scenario; identity not exposed' or 'public base Blind requirement',
            hands=base_hands and math.max(1,base_hands+((game.round_bonus or {}).next_hands or 0)) or nil,
            discards=base_discards and math.max(0,base_discards+((game.round_bonus or {}).discards or 0)) or nil,
            base_hands=base_hands,base_discards=base_discards},
        played_hand_types=played,scaling=safe_number(modifiers.scaling) or 1,score_ante=safe_number(score_ante),
        reroll_cost=safe_number(game.current_round and game.current_round.reroll_cost)}
end

local function visible_skip_context(phase)
    if phase~='BLIND_SELECT' or not (G and G.blind_select and G.GAME) then return nil end
    local game=G.GAME
    local result={schema_version=1,blinds=array(),owned_tags=array(),
        skips=safe_number(game.skips) or 0,hands_played=safe_number(game.hands_played) or 0,
        unused_discards=safe_number(game.unused_discards) or 0}
    local function public_tag(tag)
        if not tag or tag.hide_ability then return nil end
        local config={}
        for _,key in ipairs({'type','dollars','dollars_per_hand','dollars_per_discard','skip_bonus','max','levels','h_size','spawn_jokers','edition','odds'}) do
            local v=(tag.config or {})[key]
            if type(v)=='number' then config[key]=safe_number(v)
            elseif type(v)=='string' then config[key]=safe_string(v,80) end
        end
        return {key=safe_string(tag.key,80),name=safe_string(tag.name,100),config=config,
            triggered=not not tag.triggered,orbital_hand=safe_string((tag.ability or {}).orbital_hand,80)}
    end
    for _,kind in ipairs({'Small','Big','Boss'}) do
        local box=G.blind_select_opts and G.blind_select_opts[string.lower(kind)]
        if box and type(box.get_UIE_by_ID)=='function' then
            local ok,button=pcall(box.get_UIE_by_ID,box,'select_blind_button')
            local prototype=ok and button and button.config and button.config.ref_table
            if prototype and type(prototype.mult)=='number' then
                local amount=nil
                if type(get_blind_amount)=='function' then
                    local ante=game.round_resets and (game.round_resets.blind_ante or game.round_resets.ante)
                    local success,value=pcall(get_blind_amount,ante)
                    if success then amount=safe_number(value) end
                end
                local _,container=pcall(box.get_UIE_by_ID,box,'tag_container')
                local tag=container and container.config and public_tag(container.config.ref_table)
                local no_reward=(game.modifiers or {}).no_blind_reward
                result.blinds[#result.blinds+1]={kind=kind,key=safe_string(prototype.key,80),
                    name=safe_string(prototype.name,100),boss=not not prototype.boss,
                    status=safe_string(((game.round_resets or {}).blind_states or {})[kind],24),
                    score=amount and amount*prototype.mult*((game.starting_params or {}).ante_scaling or 1) or nil,
                    reward=type(no_reward)=='table' and no_reward[kind] and 0 or safe_number(prototype.dollars),
                    current=kind==game.blind_on_deck,tag=tag}
            end
        end
    end
    for _,tag in ipairs(game.tags or {}) do
        local public=public_tag(tag)
        if public then result.owned_tags[#result.owned_tags+1]=public end
    end
    return result
end

local function observed_state(phase)
    if Bridge.pending_started_run and phase~='MENU' and G and G.STAGES and G.STAGE==G.STAGES.RUN then
        Bridge.started_run=Bridge.pending_started_run
        Bridge.started_run.game=G.GAME
        Bridge.pending_started_run=nil
    end
    local game = G and G.GAME or nil
    local current = game and game.current_round or nil
    local blind = game and game.blind or nil
    local state = {
        phase = phase,
        benchmark_schema_version=1,
        profile_id=G and G.SETTINGS and G.SETTINGS.profile or nil,
        profile_all_unlocked=not not (G and G.SETTINGS and G.PROFILES and G.PROFILES[G.SETTINGS.profile] and G.PROFILES[G.SETTINGS.profile].all_unlocked),
        profile_name=G and G.SETTINGS and G.PROFILES and G.PROFILES[G.SETTINGS.profile] and safe_string(G.PROFILES[G.SETTINGS.profile].name,100) or nil,
        run_id=Bridge.started_run and Bridge.started_run.game==game and Bridge.started_run.id or nil,
        win_confirmed=phase~='MENU' and confirmed_win(game) or false,
        run_outcome=phase~='MENU' and game and (confirmed_win(game) and 'win' or phase=='GAME_OVER' and 'loss') or nil,
        stage = (G and G.STAGES and G.STAGE) and (G.STAGE == G.STAGES.RUN and 'RUN' or 'MENU') or 'UNKNOWN',
        state_complete = not not (G and G.STATE_COMPLETE),
        busy = game_locked(),
        ante = safe_number(game and game.round_resets and game.round_resets.ante),
        blind = {
            on_deck = safe_string(game and game.blind_on_deck, 24),
            name = safe_string(blind and blind.name, 100),
            boss = not not (blind and blind.boss),
            target_score = safe_number(blind and blind.chips),
            score = safe_number(game and game.chips),
            disabled = not not (blind and blind.disabled),
            block_play = not not (blind and blind.block_play),
            debuff_text = nil,
        },
        hands_left = safe_number(current and current.hands_left) or 0,
        discards_left = safe_number(current and current.discards_left) or 0,
        hands_played = safe_number(current and current.hands_played) or 0,
        discards_used = safe_number(current and current.discards_used) or 0,
        skips = safe_number(game and game.skips) or 0,
        money = safe_number(game and game.dollars) or 0,
        deck_key = safe_string(game and game.selected_back and game.selected_back.effect and
                               game.selected_back.effect.center and game.selected_back.effect.center.key, 80),
        deck_name = safe_string(game and game.selected_back and game.selected_back.name, 80),
        stake = safe_number(game and game.stake),
        bankruptcy_floor = safe_number(game and game.bankrupt_at) or 0,
        hand_limit = safe_number(G and G.hand and G.hand.config and G.hand.config.card_limit) or 0,
        instant_shop_use_schema_version = 1,
        selected_cards = array(),
        hand = visible_area(G and G.hand, 'hand'),
        jokers = visible_area(G and G.jokers, 'jokers'),
        joker_limit = safe_number(G and G.jokers and G.jokers.config and G.jokers.config.card_limit) or 0,
        consumables = visible_area(G and G.consumeables, 'consumables'),
        consumable_limit = safe_number(G and G.consumeables and G.consumeables.config and G.consumeables.config.card_limit) or 0,
        vouchers = visible_vouchers(game),
        shop = {jokers = visible_area(G and G.shop_jokers, 'jokers'),
                vouchers = visible_area(G and G.shop_vouchers, 'vouchers'),
                boosters = visible_area(G and G.shop_booster, 'boosters'),
                consumables = visible_area(G and G.shop_consumeables, 'consumables')},
        pack = {choices_left = safe_number(game and game.pack_choices) or 0,
                cards = visible_area(G and G.pack_cards, 'pack')},
        deck_count = safe_number(G and G.deck and G.deck.cards and #G.deck.cards) or 0,
        remaining_deck_counts = public_remaining_deck_counts(),
        discard_count = safe_number(G and G.discard and G.discard.cards and #G.discard.cards) or 0,
        play_count = safe_number(G and G.play and G.play.cards and #G.play.cards) or 0,
        hand_score = {chips = safe_number(current and current.current_hand and current.current_hand.chips),
                      mult = safe_number(current and current.current_hand and current.current_hand.mult),
                      name = safe_string(current and current.current_hand and current.current_hand.handname, 80)},
        poker_hand_levels = {},
        modifiers = visible_modifiers(game),
        shop_analysis = shop_analysis(game),
        skip_context = visible_skip_context(phase),skip_schema_version=1,play_order_schema_version=1,joker_sale_schema_version=1,
        profile = safe_string(G and G.SETTINGS and G.SETTINGS.profile, 8),
        tutorial_complete = not not (G and G.SETTINGS and G.SETTINGS.tutorial_complete),
    }
    if blind and type(blind.get_loc_debuff_text) == 'function' then
        local ok, text = pcall(blind.get_loc_debuff_text, blind)
        if ok then state.blind.debuff_text = safe_string(text, 160) end
    end
    for _, card in ipairs((G and G.hand and G.hand.highlighted) or {}) do
        state.selected_cards[#state.selected_cards + 1] = card_id(card, 'hand', card.sort_id or 1)
    end
    for key, info in pairs((game and game.hands) or {}) do
        if type(info) == 'table' and type(info.level) == 'number' then state.poker_hand_levels[tostring(key)] = info.level end
    end
    -- Fortune Teller uses this run-wide counter, including Tarots used before
    -- the Joker was acquired. Missing totals mean no consumables were used;
    -- a present malformed counter remains absent for Python to reject.
    local usage = game and game.consumeable_usage_total
    if usage == nil then state.tarot_usage = 0
    elseif type(usage) == 'table' then state.tarot_usage = safe_number(usage.tarot) end
    state.tarot_usage_scope = 'run'
    if blind and blind.name == 'The Psychic' and not blind.disabled then state.required_play_count = 5 else state.required_play_count = 0 end
    state.visibility=visibility_info(game,phase)
    state.last_hand_played=safe_string(game and game.last_hand_played,100)
    return state
end

local function public_snapshot()
    local phase = phase_name()
    local state = observed_state(phase)
    local actions = actions_for(phase)
    local action_signature = JSON.encode({state = {
        phase = state.phase, busy = state.busy, ante = state.ante, blind = state.blind,
        run_id=state.run_id,run_outcome=state.run_outcome,
        hands_left = state.hands_left, discards_left = state.discards_left, money = state.money,skips=state.skips,
        hand = state.hand, jokers = state.jokers, consumables = state.consumables,
        vouchers = state.vouchers, shop = state.shop, pack = state.pack,
        selected_cards = state.selected_cards,
        deck_count = state.deck_count, remaining_deck_counts = state.remaining_deck_counts,
        poker_hand_levels = state.poker_hand_levels, required_play_count = state.required_play_count,
        hand_limit = state.hand_limit, joker_limit = state.joker_limit,
        consumable_limit = state.consumable_limit, tarot_usage = state.tarot_usage,
        tarot_usage_scope = state.tarot_usage_scope,
        shop_analysis = state.shop_analysis, visibility = state.visibility,skip_context=state.skip_context,
        last_hand_played = state.last_hand_played,
        deck_key = state.deck_key, deck_name = state.deck_name,
    }, actions = actions})
    if action_signature ~= Bridge.previous_action_signature then
        Bridge.action_revision = Bridge.action_revision + 1
        Bridge.previous_action_signature = action_signature
    end
    local semantic_state = JSON.encode({state = state, actions = actions})
    if semantic_state ~= Bridge.previous_state_signature then
        Bridge.state_revision = Bridge.state_revision + 1
        Bridge.previous_state_signature = semantic_state
    end
    return {
        schema_version = 1,
        bridge_version = Bridge.version,
        session_id = Bridge.session_id,
        connected = Bridge.session_id ~= nil,
        updated_at = os.date('!%Y-%m-%dT%H:%M:%SZ'),
        updated_unix = os.time(),
        state_revision = Bridge.state_revision,
        action_revision = Bridge.action_revision,
        state = state,
        actions_available = actions,
        diagnostics = {loaded = true, errors = Bridge.errors, last_error = Bridge.last_error,
            learning_schema_version = 1},
    }
end

local capture = {enabled = false, sequence = 0, run_count = 0, pending = {}}

local function record(kind, data)
    if not capture.id or not Bridge.learning_channel then return end
    capture.sequence = capture.sequence + 1
    if Bridge.learning_channel:getCount() >= 128 then return end
    data.kind, data.sequence, data.run_id = kind, capture.sequence, capture.id
    data.strategy = capture.strategy
    local encoded = JSON.encode(data)
    if #encoded <= 196608 then
        Bridge.learning_channel:push(capture.id .. '-' .. tostring(capture.sequence) .. '\n' .. encoded)
    end
end

local function rows_by_id(groups)
    local rows = {}
    for _, group in pairs(groups or {}) do
        for _, row in ipairs(group) do rows[row.id] = row end
    end
    return rows
end

local function stable_run(snapshot)
    return snapshot.state.stage == 'RUN' and snapshot.state.phase ~= 'MENU'
end

local function confirmed(action, before, now)
    local kind = action.type
    if kind == 'play_cards' then
        return now.hands_played == before.hands_played + 1
    elseif kind == 'discard_cards' then
        return now.discards_used == before.discards_used + 1
    elseif kind == 'skip_blind' then
        return now.skips > before.skips
    elseif kind == 'select_blind' then
        return now.phase == 'SELECTING_HAND' and now.blind.on_deck == before.blind.on_deck
    elseif kind == 'cash_out' or kind == 'skip_pack' then
        return now.phase ~= before.phase
    elseif kind == 'choose_pack_item' then
        return not rows_by_id({now.pack.cards})[action.id]
            and (now.phase ~= before.phase or now.pack.choices_left < before.pack.choices_left)
    elseif kind == 'reroll_shop' then
        local current = rows_by_id({now.shop.jokers, now.shop.consumables})
        for id in pairs(rows_by_id({before.shop.jokers, before.shop.consumables})) do
            if not current[id] then return true end
        end
    elseif kind == 'buy_item' or kind == 'buy_and_use_item' then
        return not rows_by_id(now.shop)[action.id]
    elseif kind == 'sell_item' or kind == 'use_consumable' then
        return not rows_by_id({now.jokers, now.consumables})[action.id]
    elseif kind == 'sort_hand' or kind == 'reorder_cards' or kind == 'reorder_jokers' then
        local area = kind == 'reorder_jokers' and 'jokers' or 'hand'
        local old, new = before[area], now[area]
        if #old ~= #new or #new < 2 then return false end
        local ids = rows_by_id({old})
        local changed = false
        for index, row in ipairs(new) do
            if not ids[row.id] or (action.order and row.id ~= action.order[index]) then return false end
            if row.id ~= old[index].id then changed = true end
        end
        return changed
    end
    return false
end

local function finish_capture(reason)
    if not capture.id then return end
    for _, pending in ipairs(capture.pending) do
        record('result', {choice = pending.sequence, status = 'unconfirmed', reason = reason})
    end
    record('finish', {outcome = reason})
    capture.id, capture.signature, capture.pending, capture.last_stable = nil, nil, {}, nil
end

local function check_choice_targets(snapshot)
    local checked = {choose_pack_item = array(), use_consumable = array()}
    for index, card in ipairs((G.pack_cards and G.pack_cards.cards) or {}) do
        if can_select_pack_card(card) then
            checked.choose_pack_item[#checked.choose_pack_item + 1] = card_id(card, 'pack', index)
        end
    end
    for index, card in ipairs((G.consumeables and G.consumeables.cards) or {}) do
        if card_can_use(card) then
            checked.use_consumable[#checked.use_consumable + 1] = card_id(card, 'consumables', index)
        end
    end
    snapshot.learning_checked = checked
end

local function observe_capture(snapshot, from_choice)
    if not (capture.enabled and Bridge.session_id and Bridge.learning_channel) then return end
    local state = snapshot.state
    if capture.starting and capture.starting == G.GAME then return end
    capture.starting = nil
    if capture.game and (capture.game ~= G.GAME or not stable_run(snapshot)) then
        finish_capture('left_run')
        capture.game = nil
    end
    if not stable_run(snapshot) then return end
    if not capture.game then
        capture.game = G.GAME
        capture.run_count = capture.run_count + 1
        capture.id = Bridge.session_id .. '-' .. tostring(Bridge.loaded_at) .. '-' .. tostring(capture.run_count)
        capture.sequence = 0
        record('start', {partial = capture.fresh ~= true, snapshot = snapshot})
        capture.fresh = nil
    end
    if not capture.id then return end
    local open = {}
    for _, pending in ipairs(capture.pending) do
        local observed = (not state.busy or from_choice or state.run_outcome) and
            confirmed(pending.action, pending.before, state)
        if observed or from_choice or os.time() - pending.time >= 15 then
            if observed then capture.just_confirmed = true end
            record('result', {choice = pending.sequence, status = observed and 'confirmed' or 'unconfirmed',
                snapshot = observed and snapshot or nil})
        else
            open[#open + 1] = pending
        end
    end
    capture.pending = open
    if state.run_outcome then
        finish_capture(state.run_outcome)
        return
    end
    if not state.busy then
        local previous = capture.last_stable
        if previous and not from_choice and #open == 0
            and previous.state.phase == state.phase and previous.state.hands_played == state.hands_played
            and previous.state.discards_used == state.discards_used and not capture.just_confirmed then
            for _, area in ipairs({'jokers', 'hand'}) do
                local action = {type = area == 'jokers' and 'reorder_jokers' or 'reorder_cards',
                    order = array()}
                for _, row in ipairs(state[area]) do action.order[#action.order + 1] = row.id end
                if confirmed(action, previous.state, state) then
                    record('choice', {action = action, source = 'unknown', snapshot = previous})
                    record('result', {choice = capture.sequence, status = 'confirmed', snapshot = snapshot})
                end
            end
        end
        capture.last_stable = snapshot
        local exposed = state.phase == 'SHOP' and state.shop or state.pack.choices_left > 0 and state.pack or nil
        local signature = JSON.encode({phase = state.phase, offers = exposed, blinds = state.skip_context})
        if (exposed or state.skip_context) and signature ~= capture.signature then
            local opportunity = {}
            for key, value in pairs(snapshot) do opportunity[key] = value end
            check_choice_targets(opportunity)
            record('opportunity', {snapshot = opportunity})
        end
        capture.signature = signature
    end
    capture.just_confirmed = nil
end

local function record_choice(action, before, source, request_id)
    observe_capture(before, true)
    if not capture.id then return end
    if not before.learning_checked then check_choice_targets(before) end
    record('choice', {action = action, source = source, request_id = request_id, snapshot = before})
    capture.pending[#capture.pending + 1] = {time = os.time(), sequence = capture.sequence,
        action = action, before = before.state}
end

local function publish()
    local snapshot = public_snapshot()
    observe_capture(snapshot)
    if Bridge.worker_in then
        Bridge.worker_in:clear()
        Bridge.worker_in:push(JSON.encode(snapshot))
    end
    return snapshot
end

local function find_card(area, area_name, wanted)
    if not area or type(area.cards) ~= 'table' then return nil end
    for index, card in ipairs(area.cards) do
        if card_id(card, area_name, index) == wanted then return card end
    end
    return nil
end

local function find_shop_card(wanted)
    for _, pair in ipairs({{'jokers', G.shop_jokers}, {'vouchers', G.shop_vouchers},
        {'boosters', G.shop_booster}, {'consumables', G.shop_consumeables}}) do
        local found = find_card(pair[2], pair[1], wanted)
        if found then return found, pair[1] end
    end
    return nil, nil
end

local function find_pack_card(wanted)
    return find_card(G.pack_cards, 'pack', wanted)
end

local function find_owned_card(wanted)
    return find_card(G.jokers, 'jokers', wanted) or find_card(G.consumeables, 'consumables', wanted)
end

local function callback_action(name, element, snapshot)
    local phase = snapshot.state.phase
    local config = type(element) == 'table' and element.config or {}
    local card = config and config.ref_table
    if name == 'buy_from_shop' or name == 'sell_card' or name == 'use_card' then
        local groups, action
        if name == 'sell_card' then
            groups, action = {{G.jokers, 'jokers'}, {G.consumeables, 'consumables'}}, 'sell_item'
        elseif phase == 'SHOP' and card and card.area ~= G.consumeables then
            groups = {{G.shop_jokers, 'jokers'}, {G.shop_vouchers, 'vouchers'},
                      {G.shop_booster, 'boosters'}, {G.shop_consumeables, 'consumables'}}
            action = config.id == 'buy_and_use' and 'buy_and_use_item' or 'buy_item'
        elseif G.pack_cards and card and card.area == G.pack_cards then
            groups, action = {{G.pack_cards, 'pack'}}, 'choose_pack_item'
        elseif name == 'use_card' then
            groups, action = {{G.consumeables, 'consumables'}}, 'use_consumable'
        end
        for _, group in ipairs(groups or {}) do
            for index, candidate in ipairs((group[1] and group[1].cards) or {}) do
                if candidate == card then
                    return {type = action, id = card_id(card, group[2], index),
                        cards = (action == 'use_consumable' or action == 'choose_pack_item')
                            and snapshot.state.selected_cards or nil}
                end
            end
        end
    elseif name == 'play_cards_from_highlighted' or name == 'discard_cards_from_highlighted' then
        return {type = name == 'play_cards_from_highlighted' and 'play_cards' or 'discard_cards',
            cards = snapshot.state.selected_cards}
    elseif name == 'select_blind' or name == 'skip_blind' then
        return {type = name, blind = snapshot.state.blind.on_deck}
    elseif name == 'sort_hand_value' or name == 'sort_hand_suit' then
        return {type = 'sort_hand', mode = name == 'sort_hand_value' and 'rank' or 'suit'}
    else
        local kinds = {reroll_shop = 'reroll_shop', skip_booster = 'skip_pack',
            cash_out = 'cash_out', toggle_shop = phase == 'SHOP' and 'cash_out' or nil}
        if kinds[name] then return {type = kinds[name]} end
    end
end

local installed_callbacks = {}
local function hook_callback(name, original)
    return function(element, ...)
        if capture.enabled and not capture.dispatching and not capture.callback then
            capture.callback = true
            local args = ...
            local ok, failure = pcall(function()
                -- The Hook's forced discard and buy-and-use's internal muted
                -- callback are effects of actions already being observed.
                if args == true and (name == 'discard_cards_from_highlighted' or name == 'use_card') then return end
                if name == 'start_run' then
                    finish_capture('new_run')
                    capture.game = nil
                    capture.starting = G and G.GAME
                    capture.fresh = type(args) == 'table' and not args.savetext
                    return
                end
                local snapshot = public_snapshot()
                local action = callback_action(name, element, snapshot)
                if action then record_choice(action, snapshot, 'human') end
            end)
            local function finish(success, ...)
                capture.callback = false
                if not ok then Bridge.report(failure) end
                if not success then error((...), 0) end
                return ...
            end
            return finish(pcall(original, element, ...))
        end
        return original(element, ...)
    end
end

local function install_capture_hooks()
    if not (G and G.FUNCS) then return end
    for _, name in ipairs({'start_run', 'buy_from_shop', 'sell_card', 'use_card', 'select_blind',
        'skip_blind', 'play_cards_from_highlighted', 'discard_cards_from_highlighted', 'reroll_shop',
        'skip_booster', 'toggle_shop', 'cash_out', 'sort_hand_value', 'sort_hand_suit'}) do
        local callback = G.FUNCS[name]
        if type(callback) == 'function' and installed_callbacks[name] ~= callback then
            installed_callbacks[name] = hook_callback(name, callback)
            G.FUNCS[name] = installed_callbacks[name]
        end
    end
end

local function choose_hand_cards(ids)
    if type(ids) ~= 'table' or not is_array(ids) then return nil, 'cards must be an array of visible hand IDs' end
    local chosen, seen = {}, {}
    for _, id in ipairs(ids) do
        if type(id) ~= 'string' or seen[id] then return nil, 'cards contains an invalid or duplicate ID' end
        seen[id] = true
        local card = find_card(G.hand, 'hand', id)
        if not card then return nil, 'a selected card ID is stale or is not in the hand' end
        chosen[#chosen + 1] = card
    end
    return chosen
end

local function set_hand_selection(cards)
    if not G.hand then return false, 'hand area is unavailable' end
    local limit = safe_number(G.hand.config and G.hand.config.highlighted_limit) or 5
    if #cards > limit then return false, 'selection exceeds the current in-game limit' end
    if type(G.hand.unhighlight_all) == 'function' then G.hand:unhighlight_all() end
    for _, card in ipairs(cards) do G.hand:add_to_highlighted(card, true) end
    return true
end

local function restore_selection(cards)
    if G.hand and type(G.hand.unhighlight_all) == 'function' then G.hand:unhighlight_all() end
    for _, card in ipairs(cards or {}) do
        if card and card.area == G.hand then G.hand:add_to_highlighted(card, true) end
    end
end

local function valid_game_button(callback_name, expected_button, card)
    local callback = G and G.FUNCS and G.FUNCS[callback_name]
    if type(callback) ~= 'function' then return false end
    local element = {config = {ref_table = card}}
    local ok = pcall(callback, element)
    return ok and element.config.button == expected_button
end

local function reorder(area, area_name, ids)
    if not area or type(area.cards) ~= 'table' or type(ids) ~= 'table' or not is_array(ids) then
        return false, 'order must be an array and the target area must be visible'
    end
    if #ids ~= #area.cards then return false, 'order must contain every current card in the area' end
    local lookup = {}
    for index, card in ipairs(area.cards) do
        local id = card_id(card, area_name, index)
        if lookup[id] then return false, 'the current area contains a duplicate identifier' end
        lookup[id] = card
    end
    local ordered, seen = {}, {}
    for _, id in ipairs(ids) do
        local card = lookup[id]
        if type(id) ~= 'string' or not card or seen[id] then return false, 'order is not a permutation of current card IDs' end
        seen[id] = true
        ordered[#ordered + 1] = card
    end
    for index = #area.cards, 1, -1 do area.cards[index] = nil end
    for index, card in ipairs(ordered) do area.cards[index] = card end
    if type(area.set_ranks) == 'function' then area:set_ranks() end
    if type(area.align_cards) == 'function' then area:align_cards() end
    return true, 'order applied'
end

local function run_action(action)
    if type(action) ~= 'table' or type(action.type) ~= 'string' then return false, 400, 'invalid_action', 'action object is invalid' end
    local kind = action.type
    local phase = phase_name()
    local menu_action=kind=='return_to_menu' and G and G.GAME and (phase=='GAME_OVER' or confirmed_win(G.GAME) or
        (action.abandon==true and Bridge.started_run and Bridge.started_run.game==G.GAME and action.run_id==Bridge.started_run.id))
    if game_locked() and not menu_action then return false, 409, 'game_busy', 'the game is transitioning, paused, or locked by an animation' end

    if kind == 'start_run' then
        if phase ~= 'MENU' or not (G and G.FUNCS and type(G.FUNCS.start_run) == 'function') then
            return false, 409, 'wrong_phase', 'start_run is available only from the main menu'
        end
        if profile_has_save() and not (action.seed and action.replace_saved==true) then
            return false,409,'save_exists','a saved run exists; seeded replacement must be requested explicitly'
        end
        if action.seed and (type(action.seed)~='string' or #action.seed~=8 or action.seed:find('[^A-Z0-9]')) then
            return false,400,'invalid_seed','seed must contain exactly eight uppercase ASCII letters/digits'
        end
        local stake = action.stake or 1
        if type(stake) ~= 'number' or stake ~= math.floor(stake) or stake < 1 or stake > 8 then
            return false, 400, 'invalid_stake', 'stake must be an integer from 1 through 8'
        end
        local selected_deck = G.GAME and G.GAME.viewed_back and G.GAME.viewed_back.key or nil
        if action.seed and action.deck then
            local center=G.P_CENTERS and G.P_CENTERS[action.deck]
            if not center or center.set~='Back' then return false,400,'invalid_deck','deck prototype is unavailable' end
            local ok,back=pcall(function() return Back(action.deck) end)
            if not ok then return false,503,'deck_setup_failed','native Back constructor failed' end
            G.GAME.viewed_back=back
        elseif action.deck and selected_deck and action.deck ~= selected_deck then
            return false,409,'deck_mismatch','deck must match the currently selected deck'
        end
        G.FUNCS.start_run(nil, {stake = stake,seed=action.seed})
        if action.seed then
            Bridge.started_run_count=(Bridge.started_run_count or 0)+1
            Bridge.pending_started_run={id=tostring(Bridge.session_id or 'bridge')..':run:'..Bridge.started_run_count}
        end
        return true, 200, 'accepted', 'fresh run requested through G.FUNCS.start_run'
    elseif kind == 'continue_run' then
        if phase ~= 'MENU' or not can_continue() then return false, 409, 'not_available', 'no compatible saved run is available in the selected profile' end
        G.FUNCS.start_run(nil, {savetext = G.SAVED_GAME})
        return true, 200, 'accepted', 'saved run loaded through G.FUNCS.start_run'
    elseif kind == 'select_blind' then
        if phase ~= 'BLIND_SELECT' or not G.blind_select then return false, 409, 'wrong_phase', 'no blind is currently selectable' end
        if action.blind ~= G.GAME.blind_on_deck then return false, 409, 'blind_mismatch', 'requested blind is not the one currently offered' end
        if type(G.FUNCS.select_blind) ~= 'function' then return false, 503, 'callback_missing', 'game select_blind callback is unavailable' end
        local element = available_blind_button(action.blind, 'select_blind_button')
        if not (element and element.config and element.config.button == 'select_blind'
            and element.config.ref_table) then return false, 409, 'blind_not_selectable', 'the game has no enabled selection button for this blind' end
        G.FUNCS.select_blind(element)
        return true, 200, 'accepted', 'blind selection sent through G.FUNCS.select_blind'
    elseif kind == 'skip_blind' then
        if phase ~= 'BLIND_SELECT' or not G.blind_select or action.blind ~= G.GAME.blind_on_deck then
            return false, 409, 'wrong_phase', 'skip_blind requires a visible tag on the currently offered blind'
        end
        if type(G.FUNCS.skip_blind) ~= 'function' then return false, 503, 'callback_missing', 'game skip_blind callback is unavailable' end
        local blind_box = G.blind_select_opts and G.blind_select_opts[string.lower(action.blind)]
        local tag_container = blind_box and type(blind_box.get_UIE_by_ID) == 'function'
            and blind_box:get_UIE_by_ID('tag_container') or nil
        if not (tag_container and tag_container.config and tag_container.config.ref_table) then
            return false, 409, 'skip_not_legal', 'the currently offered blind has no visible skip tag'
        end
        G.FUNCS.skip_blind({UIBox = blind_box, config = {id = action.blind}})
        return true, 200, 'accepted', 'blind skip dispatched through G.FUNCS.skip_blind'
    elseif kind == 'sort_hand' then
        if phase~='SELECTING_HAND' or not G.hand or #G.hand.cards<2 then
            return false,409,'wrong_phase','sort_hand requires a current hand'
        end
        local callback=action.mode=='rank' and G.FUNCS.sort_hand_value or action.mode=='suit' and G.FUNCS.sort_hand_suit
        if type(callback)~='function' then return false,400,'invalid_sort_mode','mode must be rank or suit with an available callback' end
        callback({})
        Bridge.verified_hand_order={game=G.GAME,epoch=knowledge_epoch(G.GAME),mode=action.mode,ids=hand_ids()}
        return true,200,'accepted','hand sorted through the native '..action.mode..' callback'
    elseif kind == 'select_cards' or kind == 'play_cards' or kind == 'discard_cards' then
        if phase ~= 'SELECTING_HAND' or not G.hand then return false, 409, 'wrong_phase', 'hand actions require SELECTING_HAND' end
        local chosen, message = choose_hand_cards(action.cards)
        if not chosen then return false, 409, 'invalid_selection', message end
        if kind == 'select_cards' then
            local ok, reason = set_hand_selection(chosen)
            return ok, ok and 200 or 409, ok and 'accepted' or 'invalid_selection', reason
        end
        if #chosen < 1 then return false, 409, 'empty_selection', 'play/discard requires at least one card' end
        local old = {}
        for _, card in ipairs(G.hand.highlighted or {}) do old[#old + 1] = card end
        local selected_ok, selected_error = set_hand_selection(chosen)
        if not selected_ok then restore_selection(old); return false, 409, 'invalid_selection', selected_error end
        if kind == 'play_cards' then
            if G.GAME.current_round.hands_left <= 0 then restore_selection(old); return false, 409, 'no_hands_left', 'no hands remain' end
            if #chosen > 5 or (G.GAME.blind and G.GAME.blind.block_play) then restore_selection(old); return false, 409, 'play_not_allowed', 'the current game rules block this play' end
            if G.GAME.blind and G.GAME.blind.name == 'The Psychic' and #chosen ~= 5 then restore_selection(old); return false, 409, 'selection_count', 'The Psychic requires exactly five selected cards' end
            if not valid_game_button('can_play', 'play_cards_from_highlighted') then
                restore_selection(old)
                return false, 409, 'play_not_legal', 'Balatro disabled the Play button for this selection'
            end
            -- The native callback sorts highlighted cards by T.x, rather
            -- than payload order. Reuse only their existing hand positions,
            -- leaving every unplayed card in place, as a player drag does.
            local selected, positions = {}, {}
            for _, card in ipairs(chosen) do selected[card] = true end
            for index, card in ipairs(G.hand.cards) do
                if selected[card] then positions[#positions+1] = {index=index,card=card} end
            end
            table.sort(positions,function(a,b)
                return (a.card.T and a.card.T.x or a.index) < (b.card.T and b.card.T.x or b.index)
            end)
            local changed = false
            for i,position in ipairs(positions) do if position.card~=chosen[i] then changed=true end end
            if changed then
                local xs={}
                for i,position in ipairs(positions) do
                    if not position.card.T or type(position.card.T.x)~='number' then
                        restore_selection(old);return false,409,'hand_order_unavailable','card positions are unavailable'
                    end
                    xs[i]=position.card.T.x
                end
                for i,position in ipairs(positions) do G.hand.cards[position.index]=chosen[i] end
                if type(G.hand.set_ranks)=='function' then G.hand:set_ranks() end
                if type(G.hand.align_cards)=='function' then G.hand:align_cards() end
                for i,card in ipairs(chosen) do card.T.x=xs[i] end
            end
            G.FUNCS.play_cards_from_highlighted({})
            return true, 200, 'accepted', 'cards passed G.FUNCS.can_play and were sent to play_cards_from_highlighted'
        end
        if G.GAME.current_round.discards_left <= 0 then restore_selection(old); return false, 409, 'no_discards_left', 'no discards remain' end
        if not valid_game_button('can_discard', 'discard_cards_from_highlighted') then
            restore_selection(old)
            return false, 409, 'discard_not_legal', 'Balatro disabled the Discard button for this selection'
        end
        G.FUNCS.discard_cards_from_highlighted({})
        return true, 200, 'accepted', 'cards passed G.FUNCS.can_discard and were sent to discard_cards_from_highlighted'
    elseif kind == 'buy_and_use_item' then
        if phase~='SHOP' then return false,409,'wrong_phase','buy_and_use_item requires SHOP' end
        local card=find_shop_card(action.id)
        if not card or not card_can_buy_and_use(card) then return false,409,'use_not_legal','native buy_and_use check rejected the item' end
        if type(G.FUNCS.buy_from_shop)~='function' then return false,503,'callback_missing','buy_from_shop is unavailable' end
        G.FUNCS.buy_from_shop({config={ref_table=card,id='buy_and_use'}})
        return true,200,'accepted','instant purchase/use dispatched through native buy_and_use'
    elseif kind == 'buy_item' then
        if phase ~= 'SHOP' then return false, 409, 'wrong_phase', 'buy_item is available only in the shop' end
        local card, area_name = find_shop_card(action.id)
        if not card then return false, 409, 'stale_item', 'shop item ID is stale or unavailable' end
        if not card_can_buy(card) then return false, 409, 'buy_not_legal', 'the in-game affordability or capacity check rejected this item' end
        local element = {config = {ref_table = card, id = 'buy'}}
        local set_name = card.ability and card.ability.set
        if set_name == 'Voucher' or set_name == 'Booster' then
            if type(G.FUNCS.use_card) ~= 'function' then return false, 503, 'callback_missing', 'game use_card callback is unavailable' end
            G.FUNCS.use_card(element)
        else
            if type(G.FUNCS.buy_from_shop) ~= 'function' then return false, 503, 'callback_missing', 'game buy_from_shop callback is unavailable' end
            G.FUNCS.buy_from_shop(element)
        end
        return true, 200, 'accepted', 'shop purchase dispatched through the current in-game card callback (' .. area_name .. ')'
    elseif kind == 'reroll_shop' then
        if phase ~= 'SHOP' or not can_reroll_shop() then return false, 409, 'reroll_not_legal', 'the current shop reroll check failed' end
        if type(G.FUNCS.reroll_shop) ~= 'function' then return false, 503, 'callback_missing', 'game reroll_shop callback is unavailable' end
        G.FUNCS.reroll_shop({})
        return true, 200, 'accepted', 'shop reroll dispatched through G.FUNCS.reroll_shop'
    elseif kind == 'sell_item' then
        local pack_phase=phase=='TAROT_PACK' or phase=='SPECTRAL_PACK' or phase=='STANDARD_PACK' or phase=='BUFFOON_PACK' or phase=='PLANET_PACK'
        if phase ~= 'SHOP' and phase ~= 'SELECTING_HAND' and not pack_phase then return false, 409, 'wrong_phase', 'sell_item requires a stable shop, hand or pack' end
        local card = find_owned_card(action.id)
        if (phase=='SELECTING_HAND' or pack_phase) and not find_card(G.jokers,'jokers',action.id) then
            return false,409,'sell_not_legal','only an owned Joker can be sold during hand selection'
        end
        if not card or not card_can_sell(card) then return false, 409, 'sell_not_legal', 'card is stale or Balatro disabled selling it' end
        G.FUNCS.sell_card({config = {ref_table = card}})
        return true, 200, 'accepted', 'sale dispatched through G.FUNCS.sell_card'
    elseif kind == 'use_consumable' then
        if phase ~= 'SELECTING_HAND' and phase ~= 'SHOP' then return false, 409, 'wrong_phase', 'consumables can only be used in a hand selection or the shop' end
        local card = find_card(G.consumeables, 'consumables', action.id)
        if not card then return false, 409, 'stale_item', 'consumable ID is stale or unavailable' end
        local old = {}
        for _, selected in ipairs(G.hand and G.hand.highlighted or {}) do old[#old + 1] = selected end
        if action.cards ~= nil then
            local chosen, message = choose_hand_cards(action.cards)
            if not chosen then return false, 409, 'invalid_selection', message end
            local ok, reason = set_hand_selection(chosen)
            if not ok then restore_selection(old); return false, 409, 'invalid_selection', reason end
        end
        if not card_can_use(card) then restore_selection(old); return false, 409, 'use_not_legal', 'Card:can_use_consumeable rejected the current selection or game state' end
        G.FUNCS.use_card({config = {ref_table = card}})
        return true, 200, 'accepted', 'consumable dispatched through G.FUNCS.use_card'
    elseif kind == 'reorder_cards' or kind == 'reorder_jokers' then
        local area_name = kind == 'reorder_jokers' and 'jokers' or action.area
        if kind == 'reorder_jokers' and phase ~= 'SELECTING_HAND' and phase ~= 'SHOP' and phase ~= 'BLIND_SELECT' then
            return false, 409, 'wrong_phase', 'jokers can be reordered only in a stable run screen'
        end
        if kind == 'reorder_cards' and (phase ~= 'SELECTING_HAND' or area_name ~= 'hand') then
            return false, 409, 'wrong_phase', 'hand cards can be reordered only during SELECTING_HAND'
        end
        local area = area_name == 'hand' and G.hand or area_name == 'jokers' and G.jokers or nil
        if not area then return false, 400, 'invalid_area', 'requested card area is unavailable' end
        local ok, message = reorder(area, area_name, action.order)
        return ok, ok and 200 or 409, ok and 'accepted' or 'invalid_order', message
    elseif kind == 'cash_out' then
        if phase == 'ROUND_EVAL' then
            if not G.round_eval then return false, 409, 'not_available', 'round result screen is no longer available' end
            G.FUNCS.cash_out({config = {}})
            return true, 200, 'accepted', 'round result continued through G.FUNCS.cash_out'
        elseif phase == 'SHOP' then
            if type(G.FUNCS.toggle_shop) ~= 'function' then return false, 503, 'callback_missing', 'game toggle_shop callback is unavailable' end
            G.FUNCS.toggle_shop({config = {}})
            return true, 200, 'accepted', 'shop closed through G.FUNCS.toggle_shop'
        end
        return false, 409, 'wrong_phase', 'cash_out is available at round results or in the shop'
    elseif kind == 'choose_pack_item' then
        if phase ~= 'TAROT_PACK' and phase ~= 'SPECTRAL_PACK' and phase ~= 'STANDARD_PACK'
            and phase ~= 'BUFFOON_PACK' and phase ~= 'PLANET_PACK' then
            return false, 409, 'wrong_phase', 'there is no open booster pack'
        end
        local card = find_pack_card(action.id)
        if not card then return false,409,'stale_item','pack item is no longer available' end
        local old={}
        for _,selected in ipairs((G.hand and G.hand.highlighted) or {}) do old[#old+1]=selected end
        if action.cards~=nil then
            local chosen,message=choose_hand_cards(action.cards)
            if not chosen then return false,409,'invalid_selection',message end
            local ok,reason=set_hand_selection(chosen)
            if not ok then restore_selection(old);return false,409,'invalid_selection',reason end
        end
        if not can_select_pack_card(card) then restore_selection(old);return false, 409, 'choice_not_legal', 'pack item is stale or the game disabled its selection' end
        G.FUNCS.use_card({config = {ref_table = card}})
        return true, 200, 'accepted', 'pack choice dispatched through G.FUNCS.use_card'
    elseif kind == 'skip_pack' then
        if not can_skip_pack() then return false, 409, 'skip_not_legal', 'the in-game skip booster check rejected this pack' end
        G.FUNCS.skip_booster({config = {}})
        return true, 200, 'accepted', 'pack skip dispatched through G.FUNCS.skip_booster'
    elseif kind == 'return_to_menu' then
        local owned=Bridge.started_run and Bridge.started_run.game==G.GAME and action.run_id==Bridge.started_run.id
        if action.run_id and not owned then return false,409,'run_mismatch','run_id does not match the current API-started run' end
        local terminal=phase=='GAME_OVER' or (G and G.GAME and confirmed_win(G.GAME))
        if not terminal and not (owned and action.abandon==true) then
            return false,409,'wrong_phase','only a terminal run or explicitly abandoned owned run can return to menu'
        end
        if type(G.FUNCS.go_to_menu) ~= 'function' then return false, 503, 'callback_missing', 'game go_to_menu callback is unavailable' end
        G.FUNCS.go_to_menu({config = {}})
        return true, 200, 'accepted', 'menu transition dispatched through G.FUNCS.go_to_menu'
    end
    return false, 400, 'unsupported_action', 'action type is not implemented by the fixed dispatch table'
end

local function send_result(command, ok, http_status, code, message, before)
    local after = nil
    local snapshot_ok, snapshot = pcall(publish)
    if snapshot_ok then after = snapshot end
    local response = {
        schema_version = 1,
        session_id = Bridge.session_id,
        id = command.id,
        ok = not not ok,
        http_status = http_status,
        code = code,
        message = message,
        action = command.action,
        state_revision_before = before and before.state_revision or nil,
        action_revision_before = before and before.action_revision or nil,
        state_revision_after = after and after.state_revision or nil,
        action_revision_after = after and after.action_revision or nil,
        game_state = after and after.state or nil,
        completed_at = os.date('!%Y-%m-%dT%H:%M:%SZ'),
    }
    if Bridge.worker_results then
        Bridge.worker_results:push(command.id .. '\n' .. JSON.encode(response))
    end
end

local function process_command(command, filename)
    if type(command) ~= 'table' or type(command.id) ~= 'string' or not command.id:match('^[%x]+$')
        or filename ~= command.id .. '.json' then
        if Bridge.worker_control then Bridge.worker_control:push('X\n' .. tostring(filename or '')) end
        Bridge.report('worker delivered an invalid IPC command')
        return
    end
    if command.session_id ~= Bridge.session_id then
        if Bridge.worker_control then Bridge.worker_control:push('X\n' .. filename) end
        return
    end
    if Bridge.processed[command.id] then
        if Bridge.worker_control then Bridge.worker_control:push('X\n' .. filename) end
        return
    end
    local now = os.time()
    if type(command.expires_unix) ~= 'number' or command.expires_unix < now then
        local current_ok, before = pcall(publish)
        send_result(command, false, 409, 'command_expired', 'action request expired before the game loop processed it', current_ok and before or nil)
    elseif type(command.expected_revision) ~= 'number' then
        local current_ok, before = pcall(publish)
        send_result(command, false, 400, 'invalid_revision', 'expected_revision is missing', current_ok and before or nil)
    else
        local current_ok, before = pcall(publish)
        if not current_ok then
            Bridge.errors = Bridge.errors + 1
            Bridge.last_error = tostring(before)
            send_result(command, false, 503, 'snapshot_failed', 'could not publish a current state before action', nil)
        elseif before.action_revision ~= command.expected_revision then
            send_result(command, false, 409, 'stale_state', 'game action state changed before dispatch', before)
        else
            local before_game = G and G.GAME
            if capture.enabled then
                local ok, failure = pcall(check_choice_targets, before)
                if not ok then Bridge.report(failure) end
            end
            capture.dispatching = true
            local dispatched, action_ok, status, code, message = pcall(function()
                local success, response_status, response_code, response_message = run_action(command.action)
                return success, response_status, response_code, response_message
            end)
            capture.dispatching = false
            if not dispatched then
                Bridge.errors = Bridge.errors + 1
                Bridge.last_error = safe_string(tostring(action_ok), 1000)
                send_result(command, false, 500, 'game_callback_error', 'in-game callback raised an error; inspect diagnostics', before)
            else
                if action_ok and capture.enabled then
                    local action = command.action
                    local ok, failure = pcall(function()
                        if action.type == 'start_run' or action.type == 'continue_run' then
                            finish_capture('new_run')
                            capture.game = nil
                            capture.starting = before_game
                            capture.fresh = action.type == 'start_run'
                        elseif action.type ~= 'select_cards' then
                            record_choice(action, before, 'api', command.id)
                        end
                    end)
                    if not ok then Bridge.report(failure) end
                end
                send_result(command, action_ok, status, code, message, before)
            end
        end
    end
    Bridge.processed[command.id] = true
    Bridge.processed_order[#Bridge.processed_order + 1] = command.id
    if #Bridge.processed_order > 512 then
        local oldest = table.remove(Bridge.processed_order, 1)
        Bridge.processed[oldest] = nil
    end
end

function Bridge.report(message)
    Bridge.errors = Bridge.errors + 1
    Bridge.last_error = safe_string(tostring(message), 1000)
    if Bridge.worker_control then Bridge.worker_control:push('L\n' .. Bridge.last_error) end
end

function Bridge.start()
    if not (love and love.thread and type(love.thread.newThread) == 'function') then
        error('LÖVE thread module is unavailable; refusing to do IPC on the render loop')
    end
    Bridge.worker_in = love.thread.getChannel('derisor_bridge_v1_state')
    Bridge.worker_out = love.thread.getChannel('derisor_bridge_v1_events')
    Bridge.worker_results = love.thread.getChannel('derisor_bridge_v1_results')
    Bridge.worker_control = love.thread.getChannel('derisor_bridge_v1_control')
    Bridge.learning_channel = love.thread.getChannel('derisor_bridge_v1_learning')
    Bridge.worker_in:clear()
    Bridge.worker_out:clear()
    Bridge.worker_results:clear()
    Bridge.worker_control:clear()
    Bridge.learning_channel:clear()
    Bridge.worker_thread = love.thread.newThread('Mods/derisor-bridge/ipc_worker.lua')
    Bridge.worker_thread:start(love.filesystem.getSaveDirectory(), Bridge.root)
    return true
end

function Bridge.stop()
    finish_capture('game_closed')
    if Bridge.worker_control then Bridge.worker_control:push('Q') end
end

local function process_worker_events()
    if not Bridge.worker_out then return end
    while true do
        local message = Bridge.worker_out:pop()
        if message == nil then break end
        if type(message) == 'string' and message:sub(1, 2) == 'S\n' then
            local decoded, session = pcall(decode_json, message:sub(3))
            if decoded and type(session) == 'table' and type(session.session_id) == 'string'
                and session.session_id:match('^[%x]+$') then
                if session.session_id ~= Bridge.session_id then
                    finish_capture('reconnected')
                    capture.game = nil
                    Bridge.session_id = session.session_id
                    Bridge.previous_state_signature = nil
                    Bridge.previous_action_signature = nil
                    pcall(love.filesystem.remove, Bridge.root .. '/lua-error.txt')
                end
                if capture.enabled and not session.learning_enabled then
                    finish_capture('capture_disabled')
                    capture.game = nil
                end
                capture.enabled = session.learning_enabled == true
                capture.until_time = safe_number(session.learning_until)
                capture.strategy = session.strategy
            elseif not decoded then
                Bridge.report('could not decode API session: ' .. tostring(session))
            elseif type(session) ~= 'table' or type(session.session_id) ~= 'string'
                or not session.session_id:match('^[%x]+$') then
                Bridge.report('API session did not contain a valid session_id')
            end
        elseif type(message) == 'string' and message:sub(1, 2) == 'C\n' then
            local filename_end = message:find('\n', 3, true)
            if filename_end then
                local filename = message:sub(3, filename_end - 1)
                local decoded, command = pcall(decode_json, message:sub(filename_end + 1))
                if decoded then process_command(command, filename)
                else
                    if Bridge.worker_control then Bridge.worker_control:push('X\n' .. filename) end
                    Bridge.report('invalid command JSON received from IPC worker')
                end
            end
        elseif type(message) == 'string' and message:sub(1, 2) == 'E\n' then
            Bridge.errors = Bridge.errors + 1
            Bridge.last_error = safe_string(message:sub(3), 1000)
            pcall(function()
                love.filesystem.createDirectory(Bridge.root)
                love.filesystem.write(Bridge.root .. '/lua-error.txt', Bridge.last_error .. '\n')
            end)
        end
    end
end

function Bridge.tick(_dt)
    if Bridge.worker_thread and not Bridge.worker_failure_seen
        and type(Bridge.worker_thread.getError) == 'function' then
        local checked, failure = pcall(function() return Bridge.worker_thread:getError() end)
        if checked and type(failure) == 'string' and failure ~= '' then
            Bridge.worker_failure_seen = true
            Bridge.errors = Bridge.errors + 1
            Bridge.last_error = safe_string('IPC worker failed: ' .. failure, 1000)
            print('Derisor Bridge: ' .. Bridge.last_error)
            pcall(function()
                love.filesystem.createDirectory(Bridge.root)
                love.filesystem.write(Bridge.root .. '/lua-error.txt', Bridge.last_error .. '\n')
            end)
        end
    end
    install_flip_observer()
    if capture.enabled then install_capture_hooks() end
    observe_public_cards(G and G.GAME,phase_name())
    local now = love.timer and love.timer.getTime and love.timer.getTime() or os.clock()
    if now - Bridge.last_poll < Bridge.poll_interval then return end
    Bridge.last_poll = now
    process_worker_events()
    if not Bridge.session_id then return end
    if capture.enabled and capture.until_time and capture.until_time < os.time() then
        finish_capture('disconnected')
        capture.game, capture.enabled = nil, false
    end
    if now - Bridge.last_publish >= Bridge.publish_interval then
        Bridge.last_publish = now
        local ok, result = pcall(publish)
        if not ok then Bridge.report(result) end
    end
end

return Bridge
