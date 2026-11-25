"""Compare reviewed constants/operations with the installed game, not a wiki."""
import ctypes as C
import ctypes.util
from pathlib import Path
import unittest
import zipfile

GAME = Path.home() / ".local/share/Steam/steamapps/common/Balatro/Balatro.exe"
LUA = ctypes.util.find_library("luajit-5.1")


@unittest.skipUnless(GAME.is_file() and LUA, "installed Balatro/LuaJIT unavailable")
class InstalledGameRulesTests(unittest.TestCase):
    def test_real_calculate_joker_operations(self):
        with zipfile.ZipFile(GAME) as game:
            code = game.read("card.lua").decode()
        start = code.index("function Card:calculate_joker(context)")
        end = code.index("\nfunction Card:", start + 1)
        function = code[start:end]
        with zipfile.ZipFile(GAME) as game:
            misc = game.read("functions/misc_functions.lua").decode()
        usage_start = misc.index("function set_consumeable_usage(card)")
        usage_end = misc.index("\nfunction ", usage_start + 1)
        usage_function = misc[usage_start:usage_end]
        harness = r"""
Card={}
function localize(_) return '' end
G={jokers={cards={},config={card_limit=5}},hand={cards={}},play={},
   C={},GAME={probabilities={normal=1}}}
SOURCE
local function joker(name,extra)
 return setmetatable({ability={name=name,set='Joker',extra=extra,mult=0,
 t_mult=0,t_chips=0,x_mult=1,type=''}},{__index=Card})
end
local function playing(rank,suit)
 return {base={id=rank,nominal=rank==14 and 11 or math.min(10,rank)},
 ability={effect='Base',name='Base'},
 get_id=function() return rank end,
 is_suit=function(_,s) return suit==s end}
end
local main={cardarea=G.jokers,scoring_hand={playing(14,'Clubs'),playing(14,'Hearts')}}
assert(joker('Wee Joker',{chips=16,chip_mod=8}):calculate_joker(main).chip_mod==16, 'Wee global chips')
assert(joker('Runner',{chips=60,chip_mod=15}):calculate_joker(main).chip_mod==60, 'Runner global chips')
assert(joker('Seeing Double',2):calculate_joker(main).Xmult_mod==2, 'Seeing Double xMult')
local king=playing(13,'Hearts')
assert(joker('Triboulet',2):calculate_joker({individual=true,cardarea=G.play,other_card=king}).x_mult==2, 'Triboulet xMult')
local ace=playing(14,'Hearts');G.hand.cards={ace}
assert(joker('Raised Fist'):calculate_joker({individual=true,cardarea=G.hand,other_card=ace}).h_mult==22, 'Raised Fist nominal')
local stencil=joker('Joker Stencil');stencil.ability.x_mult=3
G.jokers.cards={stencil,{}, {}, {}, {}}
assert(stencil:calculate_joker(main).Xmult_mod==3, 'Stencil generic xMult also applies at full slots')
G.jokers.cards={stencil}
assert(stencil:calculate_joker(main).Xmult_mod==3, 'Stencil stored factor')
local before={cardarea=G.jokers,before=true,full_hand={},poker_hands={}}
function pseudorandom(key) assert(key=='space');return 0.249 end
assert(joker('Space Joker',4):calculate_joker(before).level_up==true, 'Space succeeds below 1/4')
function pseudorandom(_) return 0.25 end
assert(joker('Space Joker',4):calculate_joker(before)==nil, 'Space fails at boundary 1/4')
G.GAME.probabilities.normal=2
function pseudorandom(_) return 0.499 end
before.blueprint=true
assert(joker('Space Joker',4):calculate_joker(before).level_up==true, 'Oops odds and Blueprint Space')
local constellation=joker('Constellation',0.1)
constellation.ability.x_mult=1.2
assert(constellation:calculate_joker(main).Xmult_mod==1.2, 'Constellation current multiplier')
constellation:calculate_joker(before)
assert(constellation.ability.x_mult==1.2, 'Space is not a Planet use')
local castle=joker('Castle',{chips=0,chip_mod=3})
assert(castle:calculate_joker(main)==nil, 'Castle zero is no chip bonus')
castle.ability.extra.chips=27
assert(castle:calculate_joker(main).chip_mod==27, 'Castle scores the accumulator, not chip_mod')
G.GAME.current_round={castle_card={suit='Hearts'}}
local discarded=playing(2,'Hearts')
local discard={discard=true,other_card=discarded}
castle:calculate_joker(discard)
assert(castle.ability.extra.chips==30, 'Castle matching discard adds 3')
assert(castle:calculate_joker(main).chip_mod==30, 'Castle scores updated current chips')
discard.blueprint=true
castle:calculate_joker(discard)
assert(castle.ability.extra.chips==30, 'Blueprint does not grow the accumulator')
discard.blueprint=nil
discarded.debuff=true
castle:calculate_joker(discard)
assert(castle.ability.extra.chips==30, 'Debuffed discard does not grow Castle')
discard.other_card=playing(2,'Spades')
castle:calculate_joker(discard)
assert(castle.ability.extra.chips==30, 'Wrong-suit discard does not grow Castle')
assert(joker('Fortune Teller',1):calculate_joker(main)==nil, 'No Tarot total means zero bonus')
G.GAME.consumeable_usage_total={tarot=5,planet=0,spectral=0,tarot_planet=5,all=5}
assert(joker('Fortune Teller',1):calculate_joker(main).mult_mod==5, 'Fortune uses run total before acquisition')
COUNTER_FUNCTION
G.PROFILES={[1]={consumeable_usage={}}};G.SETTINGS={profile=1}
G.GAME.consumeable_usage={};G.E_MANAGER={add_event=function() end}
function Event(e) return e end
function G:save_settings() end
local function use(set)
 set_consumeable_usage({ability={consumeable=true,set=set},
   config={center_key='test_'..set,center={order=1,set=set,discovered=true}}})
end
use('Tarot')
assert(G.GAME.consumeable_usage_total.tarot==6, 'Tarot increments run total')
use('Planet');use('Spectral')
assert(G.GAME.consumeable_usage_total.tarot==6, 'Other consumables do not increment Tarot total')
assert(joker('Fortune Teller',1):calculate_joker(main).mult_mod==6, 'Fortune immediately sees updated total')
"""
        program = harness.replace("SOURCE", function).replace("COUNTER_FUNCTION", usage_function).encode()
        lua = C.CDLL(LUA)
        lua.luaL_newstate.restype = C.c_void_p
        lua.luaL_openlibs.argtypes = [C.c_void_p]
        lua.luaL_loadstring.argtypes = [C.c_void_p, C.c_char_p]
        lua.lua_pcall.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int]
        lua.lua_tolstring.argtypes = [C.c_void_p, C.c_int, C.c_void_p]
        lua.lua_tolstring.restype = C.c_char_p
        lua.lua_close.argtypes = [C.c_void_p]
        state = lua.luaL_newstate()
        self.assertTrue(state)
        try:
            lua.luaL_openlibs(state)
            result = lua.luaL_loadstring(state, program)
            if result == 0:
                result = lua.lua_pcall(state, 0, 0, 0)
            if result:
                self.fail(lua.lua_tolstring(state, -1, None).decode())
        finally:
            lua.lua_close(state)
