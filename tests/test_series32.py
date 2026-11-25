"""Real series32 failures and independent current-action probability oracles."""
from copy import deepcopy
from dataclasses import asdict
from itertools import product,permutations
from pathlib import Path
from unittest.mock import Mock
import ctypes as C
import importlib.util,json,os,time,unittest
import derrisor as d
from Buyer.model import normalize,candidate,Unsupported
from Buyer.purchase import analyze_shop
from pairplay.shopping import AutoBuyer
ROOT=Path(__file__).resolve().parents[1]
FIX=Path(__file__).parent/'fixtures/series32'
def fixture(name):
 s=json.loads((FIX/(name+'.json')).read_text());s['buyer']={'model':'graph-fast','live_execution':True};return s

def adapter():
 path=Path(os.environ.get('DERISOR_BRIDGE_PROJECT',ROOT.parent.parent/'capangas/derisor-bridge'))/'engine_adapter.py'
 spec=importlib.util.spec_from_file_location('s32_adapter',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def instant_hermit():
 s=fixture('hermit-full');row=next(r for r in s['state']['shop']['jokers'] if r['name']=='The Hermit')
 s['actions_available'].append({'type':'buy_and_use_item','parameters':{'id':{'item_ids':[row['id']]}}})
 return s,row

class BloodstoneTests(unittest.TestCase):
 def blood(self,**kw):return d.Jocker('blood',effect='JOCKER_BLOODSTONE',amount=1.5,money_step=2,**kw)
 def test_edition_and_random_multiplier_are_separate_scoring_phases(self):
  s=d.GameState(180,[d.Card('A',14,11,0)],jockers=[self.blood(edit='EDIT_HOLOGRAPHIC')])
  a=d.evaluate(s,[0])['evaluation']
  self.assertEqual((a['minimum_score'],a['maximum_score'],a['expected_awarded_score'],a['win_probability']),(176,184,180,.5))
 def test_lucky_and_bloodstone_use_joint_distribution_before_floor(self):
  s=d.GameState(200,[d.Card('A',14,11,0,enchant='ENCHANT_LUCKY')],jockers=[self.blood(edit='EDIT_HOLOGRAPHIC')])
  oracle=[((1+20*l)*b+10,pl*.5) for l,pl in [(0,.8),(1,.2)] for b in [1,1.5]]
  a=d.evaluate(s,[0])['evaluation']
  self.assertAlmostEqual(a['expected_awarded_score'],sum(int(16*m)*p for m,p in oracle))
  self.assertAlmostEqual(a['win_probability'],sum(p for m,p in oracle if int(16*m)>=200))
 def test_ordered_per_card_additions_and_independent_triggers(self):
  s=d.GameState(350,[d.Card('a',5,5,0),d.Card('b',5,5,0)],jockers=[d.Jocker('g',effect='JOCKER_SCORED_SUIT_MULT',amount=3,level=0),self.blood()])
  oracle=[int(20*((2+3)*b1+3)*b2) for b1,b2 in product([1,1.5],repeat=2)]
  a=d.evaluate(s,[0,1])['evaluation'];self.assertEqual(a['expected_awarded_score'],sum(oracle)/4)
  self.assertEqual(a['minimum_score'],min(oracle));self.assertEqual(a['maximum_score'],max(oracle))
 def test_retrigger_copier_oops_and_suit_rules(self):
  s=d.GameState(0,[d.Card('a',14,11,0,seal='SEAL_RED')],jockers=[d.Jocker('blue',effect='JOCKER_BLUEPRINT'),self.blood(),d.Jocker('oops',effect='JOCKER_OOPS_ALL_6S')])
  a=d.evaluate(s,[0])['evaluation'];self.assertEqual(a['random_xmult_processings'],4);self.assertEqual(a['minimum_score'],int(27*1.5**4))
  s.jockers=[self.blood()];s.cards_in_hand[0].enchant='ENCHANT_STONE';self.assertEqual(d.evaluate(s,[0])['evaluation'].get('random_xmult_processings',0),0)
  s.cards_in_hand[0].enchant='ENCHANT_WILD';s.cards_in_hand[0].nipe=3;self.assertEqual(d.evaluate(s,[0])['evaluation']['random_xmult_processings'],2)
  s.cards_in_hand[0].debuffed=True;self.assertEqual(d.evaluate(s,[0])['evaluation'].get('random_xmult_processings',0),0)
 def test_recorded_free_holographic_bloodstone_is_eligible(self):
  r=analyze_shop(fixture('bloodstone-free'));p=next(p for p in r['buylist'] if p['items'] and p['items'][0]['name']=='Bloodstone' and not p['sell_ids'])
  self.assertEqual(r['recommended'],p['plan_id']);self.assertEqual(r['recommended_action'],'buy')
  self.assertEqual(p['items'][0]['cost'],0);self.assertGreater(p['prediction']['mean_score_per_played_hand'],r['baseline']['mean_score_per_played_hand'])
  self.assertNotIn('Bloodstone',[x.get('name') for x in r['excluded']])

class InstantCashTests(unittest.TestCase):
 def test_full_storage_hermit_is_used_before_reroll_at_real_price(self):
  s,row=instant_hermit();r=analyze_shop(s)
  self.assertEqual(r['guaranteed_cash_gain'],3);self.assertEqual(r['recommended'],row['id']);self.assertFalse(r['reroll']['recommended'])
  self.assertEqual(r['buylist'][0]['execution_steps'][0]['type'],'buy_and_use_item')
  bot=AutoBuyer(options={'model':'graph-fast'});action=bot.next_action(s,Mock());self.assertEqual(action,{'type':'buy_and_use_item','id':row['id']});bot.sent(s)
  q=deepcopy(s);q['action_revision']+=1;q['state']['shop']['jokers']=[x for x in q['state']['shop']['jokers'] if x['id']!=row['id']];q['state']['money']=6
  self.assertFalse(bot._confirmed(q));q['state']['money']=12;q['state']['busy']=False;self.assertTrue(bot._confirmed(q))
  self.assertEqual(q['state']['consumables'],s['state']['consumables'])
 def test_cap_and_affordability_are_applied_after_payment(self):
  s,row=instant_hermit();s['state']['money']=50;c=normalize(s);offer=next(x for x in c['offers'] if x['id']==row['id'])
  self.assertEqual(candidate(c,offer)['money'],67)
  c['money']=2
  with self.assertRaises(Unsupported):candidate(c,offer)
 def test_old_api_cannot_invent_buy_and_use_permission(self):
  s=fixture('hermit-full');c=normalize(s);row=next(x for x in c['offers'] if x['name']=='The Hermit')
  with self.assertRaisesRegex(Unsupported,'slot'):candidate(c,row)

class NativeProtocolTests(unittest.TestCase):
 def test_bell_constraint_enters_native_selection(self):
  s=fixture('bell');r=adapter().choose(s,ROOT,allow_discard=False)
  self.assertIn(s['state']['selected_cards'][0],r['bridge_action']['cards'])
 def test_tooth_charges_even_non_scoring_cards_before_money_jokers(self):
  s=d.GameState(1000,[d.Card('a',14,11),d.Card('low',2,2)],money=5,played_card_cost=1,jockers=[d.Jocker('bull',effect='JOCKER_MONEY_CHIPS',amount=2)])
  a=d.evaluate(s,[0])['evaluation'];b=d.evaluate(s,[0,1])['evaluation']
  self.assertEqual(a['guaranteed_money'],-1);self.assertEqual(b['guaranteed_money'],-2);self.assertEqual(a['chips']-b['chips'],2)
  _,game,_,_=adapter()._make_state(fixture('tooth'),ROOT);self.assertEqual(game.played_card_cost,1)
 def test_anonymous_deck_has_nominal_chips_and_public_boss_debuffs(self):
  _,s,_,_=adapter()._make_state(fixture('slow-club'),ROOT)
  self.assertTrue(all(c.chips==(0 if c.enchant=='ENCHANT_STONE' else 11 if c.level==14 else min(c.level,10)) for c in s.deck))
  self.assertTrue(all(c.debuffed for c in s.deck if c.nipe==1 and c.enchant!='ENCHANT_STONE'))
 def test_zero_cost_fillers_improve_rank_opportunities_without_reducing_score(self):
  cards=[d.Card(str(i),r,min(r,10),i%4) for i,r in enumerate([10,10,2,7,11,13])]
  pool=[d.Card('deck'+str(i),r,min(r,10),i%4) for i,r in enumerate([14]*4+[4]*4+[6]*4+[12]*4)]
  s=d.GameState(100000,cards,hands=3,cards_in_hands_regular=6,deck=pool)
  r=d.decide_blind(s,allow_discard=False);a=r['evaluation'];self.assertGreater(a['non_scoring_fillers'],0)
  self.assertGreater(a['filler_pair_probability_after'],a['filler_pair_probability_before']);self.assertEqual(a['expected_awarded_score'],d.evaluate(s,[0,1])['evaluation']['expected_awarded_score'])
  self.assertEqual(len(d.decide_blind(s,fewest_cards=True,allow_discard=False)['action']['targets']),2)
 def test_photo_affine_order_matches_all_current_card_permutations(self):
  for pareidolia in (False,True):
   for red in (False,True):
    cards=[d.Card(str(i),r,min(r,10),i%4,enchant=e,seal='SEAL_RED' if red and i==0 else 'SEAL_NONE') for i,(r,e) in enumerate([(11,'ENCHANT_MULT'),(2,'ENCHANT_GLASS'),(12,'ENCHANT_NONE'),(6,'ENCHANT_MULT'),(13,'ENCHANT_NONE')])]
    jokers=[d.Jocker('photo',effect='JOCKER_FIRST_FACE_XMULT',amount=2),d.Jocker('chad',effect='JOCKER_FIRST_CARD_RETRIGGER',amount=2),d.Jocker('glutton',effect='JOCKER_SCORED_SUIT_MULT',amount=3,level=0),d.Jocker('splash',effect='JOCKER_SPLASH')]
    if pareidolia:jokers.append(d.Jocker('pareidolia',effect='JOCKER_PAREIDOLIA'))
    state=d.GameState(100000,cards,jockers=jokers)
    expected=max(d.evaluate(state,list(order))['evaluation']['expected_awarded_score'] for order in permutations(range(5)))
    with d._snapshot(state) as handle:
     slots=(C.c_int*5)(*range(5));actual=d._result(handle,d._lib().drs_evaluate_best(handle,slots,5,-1,-1,-1,-1,-1,-1,-1))
    self.assertEqual(actual['evaluation']['expected_awarded_score'],expected)

 def test_new_pack_after_double_tag_confirms_old_choice(self):
  s=fixture('pack-chain-before');after=fixture('pack-chain-after');bot=AutoBuyer();bot.proposed={'type':'choose_pack_item','id':'pack:66518'};bot.sent(s)
  same=deepcopy(s);same['action_revision']+=1;same['state']['busy']=False;self.assertFalse(bot._confirmed(same))
  after['state']['busy']=False;self.assertTrue(bot._confirmed(after))
  after['state']['phase']='PLANET_PACK';self.assertTrue(bot._confirmed(after))
  bot.pending['step']={'type':'skip_pack'};self.assertTrue(bot._confirmed(after))
 def test_hidden_draw_order_and_game_seed_do_not_enter_engine_contract(self):
  s=fixture('slow-club');a=asdict(adapter()._make_state(s,ROOT)[1]);q=deepcopy(s)
  q['state'].update(seed='LEAK',rng_state={'next':14},draw_pile_cards=[{'rank_id':14}]*100,next_cards=['secret'])
  self.assertEqual(a,asdict(adapter()._make_state(q,ROOT)[1]))
  c=normalize(s);b=normalize(q);self.assertEqual(c['deck'],b['deck']);self.assertEqual(c['options'],b['options'])

if __name__=='__main__':unittest.main()
