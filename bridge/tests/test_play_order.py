"""The Lua API must execute C target order, rather than highlight order alone."""
import ctypes as C
import ctypes.util
from pathlib import Path
import unittest
import os
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine_adapter import choose,SnapshotError,POKER_HAND_SYMBOLS

LUA=ctypes.util.find_library('luajit-5.1')


class OrderTransportTests(unittest.TestCase):
    def test_old_lua_cannot_silently_ignore_a_new_native_card_order(self):
        root=Path(os.environ.get('DERRISOR_ROOT',Path(__file__).resolve().parents[2]))
        game={'phase':'SELECTING_HAND','hands_left':1,'discards_left':0,'money':4,'deck_count':0,
            'blind':{'name':'Small Blind','score':0,'target_score':100000},'jokers':[],'consumables':[],
            'poker_hand_levels':{name:1 for name in POKER_HAND_SYMBOLS},
            'hand':[{'id':f'hand:{i}','rank_id':r,'suit':('Hearts','Clubs','Diamonds','Spades')[i%4],
                     'enhancement_key':'m_glass' if i==0 else 'm_mult' if i==1 else None}
                    for i,r in enumerate((5,2,6,3,4))]}
        with self.assertRaisesRegex(SnapshotError,'ordem de pontuação'):choose({'state':game},root,allow_discard=False)
        game['play_order_schema_version']=1
        action=choose({'state':game},root,allow_discard=False)['bridge_action']
        self.assertEqual(action['type'],'play_cards')
        self.assertEqual(set(action['cards']),{r['id'] for r in game['hand']})
        self.assertNotEqual(action['cards'],[r['id'] for r in game['hand']])


@unittest.skipUnless(LUA,'LuaJIT unavailable')
class PlayOrderTests(unittest.TestCase):
    def test_native_position_sort_receives_payload_order_and_keeps_held_cards_fixed(self):
        source=(Path(__file__).resolve().parents[1]/'bridge.lua').read_text().replace('return Bridge\n',
            'Bridge.test_action=run_action\nBridge.array=function(t) return setmetatable(t,ARR_MT) end\nreturn Bridge\n')
        program=('local B=(function()\n'+source+'\nend)()\n'+r'''
G={STATE=1,STATES={SELECTING_HAND=1},STAGE=1,STAGES={RUN=1},FUNCS={},
 GAME={current_round={hands_left=4,discards_left=3},blind={name='Small Blind'}},
 hand={cards={},highlighted={},config={highlighted_limit=5}}}
local a,held,b={ID=1,T={x=1}},{ID=2,T={x=2}},{ID=3,T={x=3}}
a.area=G.hand;held.area=G.hand;b.area=G.hand;G.hand.cards={a,held,b}
function G.hand:unhighlight_all() self.highlighted={} end
function G.hand:add_to_highlighted(c,_) self.highlighted[#self.highlighted+1]=c end
local aligned=0
function G.hand:align_cards() aligned=aligned+1 end
function G.hand:set_ranks() end
function G.FUNCS.can_play(e) e.config.button='play_cards_from_highlighted' end
local played=0
function G.FUNCS.play_cards_from_highlighted(_)
 table.sort(G.hand.highlighted,function(x,y) return x.T.x<y.T.x end)
 assert(G.hand.highlighted[1]==b and G.hand.highlighted[2]==a)
 assert(G.hand.cards[2]==held and held.T.x==2)
 played=played+1
end
assert(B.test_action({type='play_cards',cards=B.array({'hand:3','hand:1'})}))
assert(played==1 and aligned==1 and a.T.x==3 and b.T.x==1)
G.GAME.current_round.hands_left=0
local ok=B.test_action({type='play_cards',cards=B.array({'hand:1','hand:3'})})
assert(not ok and played==1 and a.T.x==3 and b.T.x==1,'invalid play must not reorder')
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
