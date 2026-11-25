"""Actual Bridge selection routing; no game RNG or real game mutations."""
import ctypes as C
import ctypes.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import IPCBridge, BridgeError

LUA=ctypes.util.find_library('luajit-5.1')


class MarketActionContractTests(unittest.TestCase):
    def test_pack_choice_accepts_only_optional_unique_card_targets(self):
        for action in ({'type':'choose_pack_item','id':'pack:7'},
                       {'type':'choose_pack_item','id':'pack:7','cards':['hand:1','hand:2']}):
            self.assertEqual(IPCBridge._validate_action(action),action)
        for targets in (None,'hand:1',['hand:1','hand:1'],[3]):
            with self.subTest(targets=targets),self.assertRaises(BridgeError):
                IPCBridge._validate_action({'type':'choose_pack_item','id':'pack:7','cards':targets})
        with self.assertRaises(BridgeError):
            IPCBridge._validate_action({'type':'choose_pack_item','id':'pack:7','future_cards':[]})


@unittest.skipUnless(LUA,'LuaJIT unavailable')
class LuaMarketContractTests(unittest.TestCase):
    def test_targets_precede_native_legality_and_failed_selection_restores_hand(self):
        source=(Path(__file__).resolve().parents[1]/'bridge.lua').read_text().replace('return Bridge\n',
            'Bridge.test_action=run_action\nBridge.test_state=observed_state\nBridge.test_actions=actions_for\nBridge.test_array=function(t) return setmetatable(t,ARR_MT) end\nreturn Bridge\n')
        program=('local B=(function()\n'+source+'\nend)()\n'+r'''
G={STATE=2,STATES={TAROT_PACK=2},STAGES={RUN=1},STAGE=1,FUNCS={},
 GAME={round=1,current_round={},round_resets={ante=1},blind={name='Small Blind',chips=300},
       hands={},shop={joker_max=3},modifiers={enable_rentals_in_shop=true},
       discount_percent=25,inflation=0,edition_rate=1},
 hand={cards={},highlighted={},config={highlighted_limit=5,card_limit=8}},
 jokers={cards={},config={card_limit=5}},consumeables={cards={},config={card_limit=2}},
 deck={cards={}},discard={cards={}},play={cards={}},pack_cards={cards={}},shop_booster={cards={}}}
local a={ID=1,base={id=14,suit='Hearts'},config={center={}},ability={},facing='front',area=G.hand}
local b={ID=2,base={id=2,suit='Clubs'},config={center={}},ability={},facing='front',area=G.hand}
G.hand.cards={a,b};G.playing_cards={a,b}
function G.hand:unhighlight_all() self.highlighted={} end
function G.hand:add_to_highlighted(c,_) self.highlighted[#self.highlighted+1]=c end
local tarot={ID=7,ability={name='The Empress',set='Tarot',consumeable={max_highlighted=2}},
             config={center={key='c_empress',set='Tarot'}},facing='front'}
G.pack_cards.cards={tarot}
G.shop_booster.cards={{ID=8,ability={name='Mega Arcana Pack',set='Booster',extra=5},
 config={center={key='p_arcana_mega_1',set='Booster',kind='Arcana',config={extra=5,choose=2}}},facing='front'}}
function localize(_) return 'ERROR' end
function G.FUNCS.can_select_card(e)
 if #G.hand.highlighted==2 then e.config.button='use_card' end
end
local used=0
function G.FUNCS.use_card(e)
 assert(e.config.ref_table==tarot and #G.hand.highlighted==2)
 used=used+1
end
local s=B.test_state('TAROT_PACK')
assert(s.shop_analysis.market_schema_version==1)
assert(s.skips==0)
G.GAME.skips=3
assert(B.test_state('TAROT_PACK').skips==3)
assert(s.shop_analysis.generation.slots_per_reroll==3)
assert(s.shop_analysis.generation.stickers.rental==true)
assert(s.shop.boosters[1].name=='Mega Arcana Pack')
assert(s.shop.boosters[1].pack.kind=='Arcana' and s.shop.boosters[1].pack.size==5 and s.shop.boosters[1].pack.choose==2)
assert(B.test_actions('TAROT_PACK')[1].type=='choose_pack_item','targeted choice remains discoverable before selecting targets')
G.hand.highlighted={a}
local ok=B.test_action({type='choose_pack_item',id='pack:7',cards=B.test_array({'hand:2'})})
assert(not ok and used==0 and #G.hand.highlighted==1 and G.hand.highlighted[1]==a,'failed validation restores old selection')
ok=B.test_action({type='choose_pack_item',id='pack:7',cards=B.test_array({'hand:1','hand:2'})})
assert(ok and used==1,'targets must be applied before calling the normal game selector')
ok=B.test_action({type='choose_pack_item',id='pack:7',cards=B.test_array({'hand:999'})})
assert(not ok and used==1,'stale targets never execute an alternative')
''').encode()
        lib=C.CDLL(LUA);lib.luaL_newstate.restype=C.c_void_p
        lib.luaL_openlibs.argtypes=[C.c_void_p];lib.luaL_loadstring.argtypes=[C.c_void_p,C.c_char_p]
        lib.lua_pcall.argtypes=[C.c_void_p,C.c_int,C.c_int,C.c_int]
        lib.lua_tolstring.argtypes=[C.c_void_p,C.c_int,C.c_void_p];lib.lua_tolstring.restype=C.c_char_p
        lib.lua_close.argtypes=[C.c_void_p];state=lib.luaL_newstate()
        try:
            lib.luaL_openlibs(state);status=lib.luaL_loadstring(state,program)
            if status==0:status=lib.lua_pcall(state,0,0,0)
            if status:self.fail(lib.lua_tolstring(state,-1,None).decode())
        finally:lib.lua_close(state)

    def test_instant_shop_use_is_rechecked_and_sent_to_the_native_callback(self):
        source=(Path(__file__).resolve().parents[1]/'bridge.lua').read_text().replace('return Bridge\n',
            'Bridge.test_action=run_action\nBridge.test_actions=actions_for\nreturn Bridge\n')
        program=('local B=(function()\n'+source+'\nend)()\n'+r'''
local instant={ID=7,ability={name='The Hermit',set='Tarot',consumeable={}},
               config={center={key='c_hermit',set='Tarot'}},facing='front'}
local calls,allowed=0,true
G={STATE=1,STATES={SHOP=1,SELECTING_HAND=2},STAGES={RUN=1},STAGE=1,
   GAME={current_round={},blind={name='Small Blind'}},FUNCS={},
   shop_consumeables={cards={instant}},shop_jokers={cards={}},shop_vouchers={cards={}},shop_booster={cards={}},
   jokers={cards={}},consumeables={cards={}}}
function G.FUNCS.can_buy_and_use(element)
 if allowed then element.config.button='buy_from_shop' end
end
function G.FUNCS.buy_from_shop(element)
 assert(element.config.ref_table==instant and element.config.id=='buy_and_use')
 calls=calls+1
end
local advertised=false
for _,action in ipairs(B.test_actions('SHOP')) do
 if action.type=='buy_and_use_item' then
  advertised=true
  assert(action.parameters.id.item_ids[1]=='consumables:7')
 end
end
assert(advertised,'only currently usable shop items are advertised for instant use')
assert(B.test_action({type='buy_and_use_item',id='consumables:7'}) and calls==1)
allowed=false
local ok,status,code=B.test_action({type='buy_and_use_item',id='consumables:7'})
assert(not ok and status==409 and code=='use_not_legal' and calls==1)
G.STATE=G.STATES.SELECTING_HAND;allowed=true
ok,status,code=B.test_action({type='buy_and_use_item',id='consumables:7'})
assert(not ok and status==409 and code=='wrong_phase' and calls==1)
''').encode()
        lib=C.CDLL(LUA);lib.luaL_newstate.restype=C.c_void_p
        lib.luaL_openlibs.argtypes=[C.c_void_p];lib.luaL_loadstring.argtypes=[C.c_void_p,C.c_char_p]
        lib.lua_pcall.argtypes=[C.c_void_p,C.c_int,C.c_int,C.c_int]
        lib.lua_tolstring.argtypes=[C.c_void_p,C.c_int,C.c_void_p];lib.lua_tolstring.restype=C.c_char_p
        lib.lua_close.argtypes=[C.c_void_p];state=lib.luaL_newstate()
        try:
            lib.luaL_openlibs(state);status=lib.luaL_loadstring(state,program)
            if status==0:status=lib.lua_pcall(state,0,0,0)
            if status:self.fail(lib.lua_tolstring(state,-1,None).decode())
        finally:lib.lua_close(state)


if __name__=='__main__':unittest.main()
