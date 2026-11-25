"""Seed parameters are user input, never an observed internal game seed."""
import ctypes as C
import ctypes.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import IPCBridge,BridgeError

LUA=ctypes.util.find_library('luajit-5.1')


class SeedActionContractTests(unittest.TestCase):
    def test_seed_validation_and_explicit_ownership_for_abandonment(self):
        good=[{'type':'start_run','stake':1,'deck':'b_red','seed':'D0000019'},
              {'type':'start_run','seed':'D0000000','replace_saved':True},
              {'type':'return_to_menu','run_id':'owned','abandon':True}]
        for action in good:self.assertEqual(IPCBridge._validate_action(action),action)
        bad=[{'type':'start_run','seed':s} for s in ('short','d0000000','D00000000','D00000!0',7)]
        bad += [{'type':'start_run','replace_saved':True}, {'type':'return_to_menu','abandon':True},
                {'type':'return_to_menu','run_id':'owned','abandon':'yes'}]
        for action in bad:
            with self.subTest(action=action),self.assertRaises(BridgeError):IPCBridge._validate_action(action)


@unittest.skipUnless(LUA,'LuaJIT unavailable')
class SeedLuaRoutingTests(unittest.TestCase):
    def test_red_deck_seed_forwarding_terminal_observation_and_owned_concession(self):
        source=(Path(__file__).resolve().parents[1]/'bridge.lua').read_text().replace('return Bridge\n',
            'Bridge.test_action=run_action\nBridge.test_state=observed_state\nBridge.test_save=function(v) Bridge.test_saved=v end\nreturn Bridge\n')
        # Stub only save availability. No saved-game data are read by this test.
        a=source.index('local function profile_has_save()')
        b=source.index('\nend',a)+4
        source=source[:a]+'local function profile_has_save() return Bridge.test_saved or false end'+source[b:]
        program=('local B=(function()\n'+source+'\nend)()\n'+r'''
G={STATE=1,STATES={MENU=1,BLIND_SELECT=2,ROUND_EVAL=3},STAGES={RUN=1,MENU=2},STAGE=2,
 SETTINGS={profile=2,paused=false},PROFILES={[2]={name='Derisor'}},FUNCS={},
 P_CENTERS={b_red={set='Back'}},GAME={current_round={},round_resets={ante=1},hands={},modifiers={}},
 hand={cards={},config={}},deck={cards={}},playing_cards={},jokers={cards={},config={}},
 consumeables={cards={},config={}},discard={cards={}},play={cards={}}}
function Back(key) assert(key=='b_red');return {key=key,name='Red Deck'} end
local started,returned=0,0
function G.FUNCS.start_run(_,args)
 assert(args.seed=='D0000019' and args.stake==1)
 assert(G.GAME.viewed_back.name=='Red Deck')
 started=started+1;G.STATE=2;G.STAGE=1
end
function G.FUNCS.go_to_menu(_) returned=returned+1;G.STATE=1;G.STAGE=2;G.SETTINGS.paused=false end
B.test_save(true)
assert(not B.test_action({type='start_run',seed='D0000019',deck='b_red',stake=1}))
assert(started==0,'saved initial run must remain protected without explicit replacement')
assert(B.test_action({type='start_run',seed='D0000019',deck='b_red',stake=1,replace_saved=true}))
local s=B.test_state('BLIND_SELECT')
assert(s.benchmark_schema_version==1 and s.run_id and s.profile_name=='Derisor')
assert(s.seed==nil,'the input seed must not become a strategic observation')
assert(not B.test_action({type='return_to_menu',run_id='other',abandon=true}))
assert(returned==0)
assert(B.test_action({type='return_to_menu',run_id=s.run_id,abandon=true}))
assert(returned==1)
G.STATE=3;G.STAGE=1;G.GAME.won=true;G.SETTINGS.paused=true
assert(B.test_state('ROUND_EVAL').run_outcome=='win')
assert(B.test_action({type='return_to_menu',run_id=s.run_id}))
assert(returned==2,'a terminal victory overlay permits the normal menu callback')
''').encode()
        lib=C.CDLL(LUA);lib.luaL_newstate.restype=C.c_void_p
        lib.luaL_openlibs.argtypes=[C.c_void_p];lib.luaL_loadstring.argtypes=[C.c_void_p,C.c_char_p]
        lib.lua_pcall.argtypes=[C.c_void_p,C.c_int,C.c_int,C.c_int]
        lib.lua_tolstring.argtypes=[C.c_void_p,C.c_int,C.c_void_p];lib.lua_tolstring.restype=C.c_char_p
        lib.lua_close.argtypes=[C.c_void_p];state=lib.luaL_newstate()
        try:
            lib.luaL_openlibs(state);code=lib.luaL_loadstring(state,program)
            if code==0:code=lib.lua_pcall(state,0,0,0)
            if code:self.fail(lib.lua_tolstring(state,-1,None).decode())
        finally:lib.lua_close(state)


if __name__=='__main__':unittest.main()
