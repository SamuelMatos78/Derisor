"""Execute the real Bridge and installed native sorting callbacks in LuaJIT."""
import ctypes as C
import ctypes.util
import json
from pathlib import Path
import sys
import unittest,zipfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import IPCBridge,BridgeError

GAME=Path.home()/'.local/share/Steam/steamapps/common/Balatro/Balatro.exe'
LUA=ctypes.util.find_library('luajit-5.1')

class SortActionContractTests(unittest.TestCase):
    def test_rank_suit_and_invalid_actions(self):
        for mode in ('rank','suit'):
            action={'type':'sort_hand','mode':mode}
            self.assertEqual(IPCBridge._validate_action(action),action)
        for action in ({'type':'sort_hand'}, {'type':'sort_hand','mode':'value'},
                       {'type':'sort_hand','mode':'rank','lua':'return secret'}):
            with self.assertRaises(BridgeError):IPCBridge._validate_action(action)

@unittest.skipUnless(LUA and GAME.is_file(),'installed game/LuaJIT unavailable')
class VisibilityLuaTests(unittest.TestCase):
    def test_callbacks_public_memory_and_no_extra_random_calls(self):
        with zipfile.ZipFile(GAME) as z:
            buttons=z.read('functions/button_callbacks.lua').decode()
            a=buttons.index('G.FUNCS.sort_hand_suit =');b=buttons.index('--Checks if the cost',a)
            callbacks=buttons[a:b]
            def function(name,marker):
                text=z.read(name).decode();a=text.index(marker);b=text.find('\nfunction ',a+1);return text[a:b]
            nominal=function('card.lua','function Card:get_nominal')
            sorting=function('cardarea.lua','function CardArea:sort')
        source=(Path(__file__).resolve().parents[1]/'bridge.lua').read_text().replace('return Bridge\n',
            'Bridge.test_observed=observed_state\nBridge.test_action=run_action\nBridge.test_install=install_flip_observer\nreturn Bridge\n')
        harness=r'''
local B=(function()
BRIDGE_SOURCE
end)()
Card={};CardArea={}
NOMINAL_FUNCTION
SORT_FUNCTION
G={STATES={SELECTING_HAND=1},STATE=1,STAGES={RUN=1},STAGE=1,FUNCS={},
 GAME={round=1,discount_percent=25,inflation=0,edition_rate=2,current_round={hands_left=4,discards_left=3},probabilities={normal=2},
       hands={['High Card']={level=1}},blind={name='The Mark',chips=300},chips=0},
 hand=setmetatable({cards={},highlighted={},config={card_limit=8}},{__index=CardArea}),
 jokers={cards={},config={card_limit=5}},deck={cards={}},discard={cards={}},play={cards={}},
 playing_cards={}}
function play_sound(_) end
CALLBACK_FUNCTIONS
local function card(rank,suit,id,nominal)
 local suit_nominal={Spades=.04,Hearts=.03,Clubs=.02,Diamonds=.01}
 return setmetatable({base={id=rank,suit=suit,nominal=nominal,suit_nominal=suit_nominal[suit],face_nominal=rank==14 and .4 or rank==12 and .2 or 0},
   ability={},config={center={}},sort_id=id,unique_val=id,facing='front',
   get_chip_bonus=function() return nominal end},{__index=Card})
end
local a,h,d=card(14,'Hearts',1,11),card(12,'Spades',2,10),card(2,'Diamonds',3,2)
a.area=G.hand;h.area=G.hand;d.area=G.deck;h.facing='back'
G.hand.cards={h,a};G.deck.cards={d};G.playing_cards={a,h,d}
local calls,random_calls=0,0
local original_random=math.random
math.random=function(...) random_calls=random_calls+1;return original_random(...) end
Blind={stay_flipped=function(_,area,card) calls=calls+1;math.random();return true end}
B.test_install()
local blind=setmetatable({name='The Mark'},{__index=Blind})
assert(blind:stay_flipped(G.hand,h)==true and calls==1 and random_calls==1,'one original visibility query')
local first=B.test_observed('SELECTING_HAND')
assert(#first.visibility.known_unavailable==0)
assert(first.visibility.hidden_constraints[1].face_only==true)
assert(first.visibility.normal_probability==2)
assert(first.shop_analysis.pricing.discount_percent==25 and first.shop_analysis.pricing.inflation==0 and first.shop_analysis.pricing.edition_rate==2)
assert(first.hand[1].rank_id==nil and first.hand[1].suit==nil)
local ok=B.test_action({type='sort_hand',mode='rank'})
assert(ok and G.hand.config.sort=='desc')
assert(G.hand.cards[1]==a and G.hand.cards[2]==h)
local ranked=B.test_observed('SELECTING_HAND')
assert(ranked.visibility.ordering.verified and ranked.visibility.ordering.mode=='rank')
assert(ranked.visibility.ordering.ids[1]==ranked.hand[1].id)
assert(B.test_action({type='sort_hand',mode='suit'}))
assert(G.hand.cards[1]==h and G.hand.config.sort=='suit desc')
assert(B.test_observed('SELECTING_HAND').visibility.ordering.mode=='suit')
-- Manual reordering invalidates the recorded observation; no hidden sort key
-- is read in order to claim a new verification.
G.hand.cards={a,h}
assert(not B.test_observed('SELECTING_HAND').visibility.ordering.verified)
-- Observing a face before it turns over does not identify that back by ID.
h.facing='front';B.test_observed('SELECTING_HAND');h.facing='back'
local again=B.test_observed('SELECTING_HAND')
assert(again.hand[2].rank_id==nil and #again.visibility.known_unavailable==0)
-- A publicly seen card that leaves the hand is remembered anonymously.
G.hand.cards={h};a.area=G.discard;G.discard.cards={a}
local outside=B.test_observed('SELECTING_HAND').visibility.known_unavailable
assert(#outside==1 and outside[1].rank_id==14 and outside[1].count==1 and outside[1].id==nil)
-- Pareidolia at DRAW TIME makes a Mark back unrestricted; removing it later
-- must not change that already observed cause into a face-only deduction.
G.jokers.cards={{ability={name='Pareidolia'}}}
assert(blind:stay_flipped(G.hand,h)==true and calls==2)
G.jokers.cards={}
assert(not B.test_observed('SELECTING_HAND').visibility.hidden_constraints[1].face_only)
-- Blind scope resets remembered unavailable cards.
assert(random_calls==2,'observer must not change the game RNG stream')
G.GAME.round=2
assert(#B.test_observed('SELECTING_HAND').visibility.known_unavailable==0)
-- A visible leftover during NEW_ROUND cannot become hidden-ID knowledge after
-- the shuffle. Only actual new-blind public observations start the ledger.
G.GAME.round=3;h.facing='front';h.area=G.hand;G.hand.cards={h}
B.test_observed('NEW_ROUND')
h.facing='back';h.area=G.discard;G.hand.cards={};G.discard.cards={h,a}
assert(#B.test_observed('SELECTING_HAND').visibility.known_unavailable==0)
'''
        program=harness.replace('BRIDGE_SOURCE',source).replace('NOMINAL_FUNCTION',nominal).replace('SORT_FUNCTION',sorting).replace('CALLBACK_FUNCTIONS',callbacks).encode()
        lua=C.CDLL(LUA);lua.luaL_newstate.restype=C.c_void_p
        lua.luaL_openlibs.argtypes=[C.c_void_p];lua.luaL_loadstring.argtypes=[C.c_void_p,C.c_char_p]
        lua.lua_pcall.argtypes=[C.c_void_p,C.c_int,C.c_int,C.c_int]
        lua.lua_tolstring.argtypes=[C.c_void_p,C.c_int,C.c_void_p];lua.lua_tolstring.restype=C.c_char_p
        lua.lua_close.argtypes=[C.c_void_p];state=lua.luaL_newstate()
        try:
            lua.luaL_openlibs(state);status=lua.luaL_loadstring(state,program)
            if status==0:status=lua.lua_pcall(state,0,0,0)
            if status:self.fail(lua.lua_tolstring(state,-1,None).decode())
        finally:lua.lua_close(state)

if __name__=='__main__':unittest.main()
