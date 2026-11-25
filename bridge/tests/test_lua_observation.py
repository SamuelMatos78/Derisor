"""Execute the real Lua extractor with a minimal public game-state fixture."""
import ctypes as C
import ctypes.util
from pathlib import Path
import unittest

LUA = ctypes.util.find_library("luajit-5.1")


@unittest.skipUnless(LUA, "LuaJIT shared library unavailable")
class LuaObservationTests(unittest.TestCase):
    def test_unordered_histogram_and_card_backs(self):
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
        source = (Path(__file__).resolve().parents[1] / "bridge.lua").read_text()
        source = source.replace("return Bridge\n",
            "Bridge.test_observed = observed_state\nBridge.test_encode = JSON.encode\nreturn Bridge\n")
        harness = r"""
local B = (function()
SOURCE
end)()
G = {STATES = {SELECTING_HAND=1}, STATE=1, STAGES={RUN=1}, STAGE=1,
     GAME={current_round={hands_left=4,discards_left=3}, hands={['High Card']={level=1}},
           blind={name='Small Blind',chips=300},chips=0},
     hand={cards={},highlighted={},config={card_limit=8}},
     jokers={cards={},config={card_limit=5}},deck={cards={}},
     playing_cards={}}
local function card(rank,suit,id)
    return {base={id=rank,suit=suit},ability={},config={center={}},sort_id=id,
            get_chip_bonus=function() return 11 end}
end
local a,b,h = card(14,'Hearts',1),card(2,'Spades',2),card(3,'Clubs',3)
a.area=G.deck; b.area=G.deck; h.area=G.hand
b.config.center.key='m_stone'
G.deck.cards={b,a};G.playing_cards={a,h,b};G.hand.cards={h}
local first=B.test_observed('SELECTING_HAND')
assert(first.hands_left==4 and first.discards_left==3)
assert(first.tarot_usage==0 and first.tarot_usage_scope=='run')
G.GAME.current_round.tarot_usage=99;G.GAME.tarot_usage=99
G.GAME.consumeable_usage_total={tarot=5,planet=20,spectral=30}
assert(B.test_observed('SELECTING_HAND').tarot_usage==5)
G.GAME.consumeable_usage_total.tarot=0
assert(B.test_observed('SELECTING_HAND').tarot_usage==0)
G.GAME.consumeable_usage_total.tarot='invalid'
assert(B.test_observed('SELECTING_HAND').tarot_usage==nil)
G.GAME.consumeable_usage_total.tarot=5
assert(#first.remaining_deck_counts==2)
assert(first.remaining_deck_counts[1].rank_id==2)
assert(first.remaining_deck_counts[1].stone_count==1)
assert(first.remaining_deck_counts[2].rank_id==14)
assert(first.remaining_deck_counts[1].id==nil)
G.deck.cards={a,b};G.playing_cards={b,a,h}
local second=B.test_observed('SELECTING_HAND')
assert(B.test_encode(first.remaining_deck_counts)==B.test_encode(second.remaining_deck_counts))
-- The actual extractor mixes edition.type values and center keys.
h.edition={foil=true,type='foil'}
assert(B.test_observed('SELECTING_HAND').hand[1].edition_key=='foil')
h.edition={holo=true,type='holo'}
assert(B.test_observed('SELECTING_HAND').hand[1].edition_key=='e_holo')
h.edition={polychrome=true,type='polychrome'}
assert(B.test_observed('SELECTING_HAND').hand[1].edition_key=='e_polychrome')
h.edition={negative=true,type='negative'}
assert(B.test_observed('SELECTING_HAND').hand[1].edition_key=='negative')
h.facing='back'
local hidden=B.test_observed('SELECTING_HAND')
assert(hidden.hand[1].face_down==true)
assert(hidden.hand[1].rank_id==nil and hidden.hand[1].suit==nil)
assert(hidden.hand[1].name==nil and hidden.hand[1].visible_properties==nil)
assert(hidden.remaining_deck_counts==nil)
"""
        program = harness.replace("SOURCE", source).encode()
        try:
            lua.luaL_openlibs(state)
            status = lua.luaL_loadstring(state, program)
            if status == 0:
                status = lua.lua_pcall(state, 0, 0, 0)
            if status:
                self.fail(lua.lua_tolstring(state, -1, None).decode())
        finally:
            lua.lua_close(state)
