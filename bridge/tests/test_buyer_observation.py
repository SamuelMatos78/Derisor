"""Public Buyer extraction tested against the installed game's pool function."""
import ctypes as C
import ctypes.util
import json
import os
from pathlib import Path
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[1]
GAME=Path.home()/'.local/share/Steam/steamapps/common/Balatro/Balatro.exe'
LUA=C.util.find_library('luajit-5.1')


def run_lua(case, source):
    lib=C.CDLL(LUA)
    lib.luaL_newstate.restype=C.c_void_p
    lib.luaL_openlibs.argtypes=[C.c_void_p]
    lib.luaL_loadstring.argtypes=[C.c_void_p,C.c_char_p]
    lib.lua_pcall.argtypes=[C.c_void_p,C.c_int,C.c_int,C.c_int]
    lib.lua_tolstring.argtypes=[C.c_void_p,C.c_int,C.c_void_p];lib.lua_tolstring.restype=C.c_char_p
    lib.lua_close.argtypes=[C.c_void_p]
    state=lib.luaL_newstate()
    try:
        lib.luaL_openlibs(state)
        status=lib.luaL_loadstring(state,source.encode())
        if not status:status=lib.lua_pcall(state,0,0,0)
        if status:case.fail(lib.lua_tolstring(state,-1,None).decode())
    finally:lib.lua_close(state)


@unittest.skipUnless(LUA and GAME.is_file(),'installed Balatro and LuaJIT required')
class BuyerObservationTests(unittest.TestCase):
    def test_public_multisets_eligibility_next_blind_and_resources(self):
        bridge=(ROOT/'bridge.lua').read_text().replace('return Bridge\n',
            'Bridge.test_shop=shop_analysis\nBridge.test_encode=JSON.encode\nreturn Bridge\n')
        with zipfile.ZipFile(GAME) as game:
            code=game.read('functions/common_events.lua').decode()
        begin=code.index('function get_current_pool(');end=code.index('\nfunction ',begin+1)
        official=code[begin:end]
        harness=r'''
local B=(function() BRIDGE end)()
function pseudorandom(_) error('extraction must not consume actual RNG') end
function EMPTY(_) return {} end
local showman=false
function find_joker(_) return showman and {true} or {} end
OFFICIAL
local function center(name,key,set,rarity,extra)
 local result={name=name,key=key,set=set,rarity=rarity,unlocked=true,config={}}
 for k,v in pairs(extra or {}) do result[k]=v end
 return result
end
local joker=center('Joker','j_joker','Joker',1)
local excluded=center('Owned','j_owned','Joker',1)
local locked=center('Locked','j_locked','Joker',1,{unlocked=false})
local gated=center('Gated','j_gate','Joker',2,{enhancement_gate='m_stone'})
local banned=center('Banned','j_banned','Joker',2)
local flagged=center('Flagged','j_flag','Joker',3,{yes_pool_flag='flag'})
local strength=center('Strength','c_strength','Tarot')
local pluto=center('Pluto','c_pluto','Planet')
local secret=center('Eris','c_eris','Planet',nil,{config={softlock=true,hand_type='Flush Five'}})
local soul=center('The Soul','c_soul','Spectral')
local incantation=center('Incantation','c_incantation','Spectral')
local deck={cards={}};local hand={cards={}}
local function card(rank,suit,area,key)
 return {base={id=rank,suit=suit,nominal=rank},ability={perma_bonus=0},area=area,
         config={center={key=key or 'c_base'}}}
end
local a,b,h=card(2,'Spades',deck),card(3,'Hearts',deck,'m_stone'),card(14,'Clubs',hand)
G={ARGS={TEMP_POOL={}},P_CENTER_POOLS={Joker={joker,excluded,locked,gated,banned,flagged},
 Tarot={strength},Planet={pluto,secret},Spectral={soul,incantation}},
 P_JOKER_RARITY_POOLS={{joker,excluded,locked},{gated,banned},{flagged}},
 P_BLINDS={bl_small={dollars=3},bl_big={dollars=4}},
 hand=hand,deck=deck,playing_cards={a,b,h},jokers={cards={}},handlist={'Pair','High Card'},
 GAME={joker_rate=20,tarot_rate=9.6,planet_rate=4,spectral_rate=2,playing_card_rate=4,
 used_jokers={j_owned=true},banned_keys={j_banned=true},pool_flags={flag=true},used_vouchers={v_telescope=true},
 hands={['Pair']={played=3,visible=true},['High Card']={played=3,visible=true},['Flush Five']={played=0}},
 blind_on_deck='Small',round_resets={ante=1,hands=4,discards=3,
 blind_states={Small='Defeated',Big='Upcoming',Boss='Upcoming'}},
 current_round={hands_left=1,discards_left=0,reroll_cost=5},round_bonus={next_hands=1,discards=2},
 shop={joker_max=2},bankrupt_at=-20,interest_cap=50,interest_amount=1,rental_rate=3,
 modifiers={no_interest=true,money_per_hand=2,money_per_discard=1}}}
hand.cards={h};deck.cards={b,a}
function get_blind_amount(_) return 300 end
local first=B.test_shop(G.GAME)
assert(first.next_blind.kind=='Big' and first.next_blind.score==450)
assert(first.next_blind.hands==5 and first.next_blind.discards==5)
assert(first.next_blind.base_hands==4 and first.next_blind.base_discards==3)
assert(first.bankruptcy_floor==-20)
assert(first.economy.no_interest and first.economy.dollars_per_unused_hand==2)
assert(first.generation.slots_per_reroll==2)
assert(first.generation.weights.Tarot==9.6 and first.generation.weights.Spectral==2)
assert(first.generation.telescope_hand=='Pair')
assert(#first.full_deck==3 and #first.available_deck==2)
for _,v in ipairs(first.full_deck) do assert(v.id==nil and v.area==nil and v.deck_order==nil) end
local function real_names(category,roll)
 local pool=get_current_pool(category,roll,false,'test');local names={}
 for _,key in ipairs(pool) do
  if key~='UNAVAILABLE' then
   for _,v in ipairs(G.P_CENTER_POOLS[category]) do if v.key==key then names[#names+1]=v.name end end
  end
 end
 return names
end
local actual={}
for _,r in ipairs({.1,.8,.99}) do for _,n in ipairs(real_names('Joker',r)) do actual[#actual+1]=n end end
table.sort(actual)
assert(table.concat(actual,',')==table.concat(first.generation.eligible.Joker,','))
for _,category in ipairs({'Planet','Tarot','Spectral'}) do
 local actual=real_names(category);table.sort(actual)
 assert(table.concat(actual,',')==table.concat(first.generation.eligible[category],','))
end
G.playing_cards={h,b,a};deck.cards={a,b}
assert(B.test_encode(first.full_deck)==B.test_encode(B.test_shop(G.GAME).full_deck))
h.facing='back'
assert(B.test_shop(G.GAME).available_deck==nil)
assert(#B.test_shop(G.GAME).full_deck==3)
G.GAME.round_resets.blind_states.Boss='Defeated'
assert(B.test_shop(G.GAME).next_blind.kind=='Small')
showman=true;G.jokers.cards={{ability={name='Showman'}}}
assert(#B.test_shop(G.GAME).generation.eligible.Joker==4)
'''
        run_lua(self,harness.replace('BRIDGE',bridge).replace('OFFICIAL',official))

    def test_native_blind_growth_and_voucher_rates_match_data(self):
        engine=Path(os.environ.get('DERRISOR_ROOT',Path(__file__).resolve().parents[2]))
        rules=json.loads((engine/'human_data/buyer/rules.json').read_text())
        with zipfile.ZipFile(GAME) as game:
            common=game.read('functions/misc_functions.lua').decode()
            card=game.read('card.lua').decode()
            globals_=game.read('game.lua').decode()
        # get_blind_amount lives in misc_functions in this installed build.
        start=common.index('function get_blind_amount(');end=common.index('\nfunction ',start+1)
        start2=card.index('function Card:apply_to_run(');end2=card.index('\nfunction ',start2+1)
        program='Card={};G={GAME={modifiers={}},E_MANAGER={add_event=function(_,e) e.func() end}};function Event(e) return e end\n'
        program+=common[start:end]+'\n'+card[start2:end2]+'\n'
        for scaling,amounts in rules['base_blinds'].items():
            program+=f'G.GAME.modifiers.scaling={scaling}\n'
            for ante,amount in enumerate(amounts,1):program+=f'assert(get_blind_amount({ante})=={amount})\n'
        # Parse the ACTUAL center extras rather than passing the expected weights as input.
        import re
        for name,weights in rules['verified_shop_weight_overrides'].items():
            if name=='Ghost Deck':continue
            line=next(line for line in globals_.splitlines() if 'name = '+json.dumps(name) in line and 'config' in line)
            extra=re.search(r'extra\s*=\s*([0-9.]+(?:/[0-9.]+)?)',line).group(1)
            field={'Tarot':'tarot_rate','Planet':'planet_rate','Playing Card':'playing_card_rate'}[next(iter(weights))]
            program+=f"Card.apply_to_run(nil,{{name='{name}',config={{extra={extra}}}}});assert(math.abs(G.GAME.{field}-{next(iter(weights.values()))})<1e-9)\n"
        run_lua(self,program)

class BuyerNativeTransportTests(unittest.TestCase):
    def test_current_ramen_and_deck_dependent_license_reach_existing_c(self):
        import sys
        sys.path.insert(0,str(ROOT))
        from engine_adapter import _make_state
        engine=Path(os.environ.get('DERRISOR_ROOT',Path(__file__).resolve().parents[2]))
        snap=json.loads((ROOT/'tests/fixtures/space-joker-api.json').read_text())
        snap['state']['jokers']=[{'id':'ramen','name':'Ramen','sell_value':2,'visible_properties':{'x_mult':1.75}}]
        snap['state']['consumables']=[]
        _,game,_,_=_make_state(snap,engine)
        self.assertEqual(game.jockers[0].xmult,1.75)
        snap['state']['jokers']=[{'id':'license','name':"Driver's License",'sell_value':2}]
        snap['state']['shop_analysis']={'full_deck':[{'rank_id':2,'suit':'Hearts','enhancement_key':'m_bonus','count':16}]}
        self.assertEqual(_make_state(snap,engine)[1].jockers[0].xmult,3)
        del snap['state']['shop_analysis']
        with self.assertRaisesRegex(ValueError,'updated public full-deck'):_make_state(snap,engine)
