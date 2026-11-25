"""Public Series035 failures and independent finite-population/count controls."""
from copy import deepcopy
from dataclasses import asdict
from itertools import combinations,permutations
from math import comb
from pathlib import Path
from unittest.mock import patch
import importlib.util,json,os,unittest
import derrisor as d
from Buyer.tarot_chain import count_law,draws,best_pack_use,forecast,E,F
from Buyer.model import normalize,CONSUMABLES
from Buyer.context_graph import context,intrinsic
from tests.test_buyer import state,card
ROOT=Path(__file__).resolve().parents[1];FIX=Path(__file__).parent/'fixtures/series35'
def fixture(n):return json.loads((FIX/(n+'.json')).read_text())['snapshot']
def adapter():
 path=Path(os.environ.get('DERISOR_BRIDGE_PROJECT',ROOT.parent.parent/'capangas/derisor-bridge'))/'engine_adapter.py'
 spec=importlib.util.spec_from_file_location('series35_adapter',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

class TarotLawTests(unittest.TestCase):
 def test_exchangeable_name_suppression_matches_literal_identity_control(self):
  pool=(E,F,'The High Priestess','The Wheel of Fortune','A','B','C','D')
  for capacity in (1,2,3):
   for showman in (False,True):
    args=(pool,capacity,(E,),None,('A','B','C'),showman,1,1,12)
    fast=count_law(*args);literal=count_law(*args,False)
    self.assertEqual(set(fast['probabilities']),set(literal['probabilities']))
    for k,p in fast['probabilities'].items():self.assertAlmostEqual(p,literal['probabilities'][k],places=12)
    self.assertAlmostEqual(fast['tail_probability'],literal['tail_probability'],places=12)
    self.assertAlmostEqual(fast['expected_uses_interval'][0],literal['expected_uses_interval'][0],places=12)
    self.assertLessEqual(fast['states_cached'],literal['states_cached'])
 def test_aggregation_preserves_held_duplicates_and_fool_target(self):
  pool=(E,F,'A','B','C','D','The Wheel of Fortune')
  args=(pool,4,(E,'A','B','B'),'A',('A','B','C'),True,1,1,10)
  fast=count_law(*args);literal=count_law(*args,False)
  self.assertEqual(set(fast['probabilities']),set(literal['probabilities']))
  for k,p in fast['probabilities'].items():self.assertAlmostEqual(p,literal['probabilities'][k],places=12)
  self.assertAlmostEqual(fast['expected_uses_interval'][0],literal['expected_uses_interval'][0],places=12)
 def test_observed_purchase_cost_is_removed_from_future_tarot_budget(self):
  from Buyer.fast import Graph
  c=normalize(state([card(14)],ante=2,hand_limit=8,hands_left=1,consumable_limit=2,money=9,generation={'weights':{'Tarot':1},'slots_per_reroll':2,'eligible':{'Tarot':[E,F,'The Hermit','The Empress']}},buyer={'max_rounds':6}))
  c['economy']['reward_by_kind']={'Small':0,'Big':0,'Boss':0};c['economy']['rental_rate']=0
  g=Graph(c,{});before=deepcopy(g.progress_ctx);row={'name':'Fortune Teller','id':'ft','kind':'Joker'}
  funded,trace=g.continuation([row]);spent,other=g.continuation([row],-9)
  self.assertEqual(trace['conditional_funding'],9);self.assertEqual(other['conditional_funding'],0)
  self.assertGreater(funded,spent);self.assertEqual(g.progress_ctx,before)
 def test_uniform_without_replacement_matches_independent_ordered_draws(self):
  pool=('A','B','C','D');law=dict(draws(pool,('A',),2,False));control={}
  for a,b in permutations(pool[1:],2):
   key=tuple(sorted(('A',a,b)));control[key]=control.get(key,0)+1/6
  self.assertEqual(law,control)
 def test_blocked_generated_cards_occupy_slots_and_are_not_uses(self):
  law=count_law(('A','B','C'),2,(E,),None,('A',))
  self.assertAlmostEqual(law['probabilities'][1],1/3);self.assertAlmostEqual(law['probabilities'][2],2/3)
  self.assertAlmostEqual(law['expected_uses_interval'][0],5/3)
 def test_fool_cannot_copy_itself_or_an_unknown_target(self):
  for previous in (F,None):self.assertEqual(count_law((E,F,'A'),2,(F,),previous,('A',))['probabilities'],{0:1})
 def test_six_uses_require_actual_generation_and_room_in_correct_order(self):
  requests=[]
  def known(pool,held,count,showman):
   requests.append((held,count));children=(F,'A') if len(requests)==1 else ('B','C')
   return ((tuple(sorted((*held,*children[:count]))),1.0),)
  with patch('Buyer.tarot_chain.draws',side_effect=known):
   law=count_law.__wrapped__((E,F,'A','B','C'),2,(E,),None,('A','B','C'))
  self.assertEqual(law['probabilities'],{6:1});self.assertEqual(requests,[((),2),((),2)])
  with patch('Buyer.tarot_chain.draws',return_value=((('blocked','A'),1.0),)):
   law=count_law.__wrapped__((E,F,'A','B','C'),2,(E,'blocked'),None,('A',))
  self.assertEqual(law['probabilities'],{2:1})
 def test_emperor_does_not_receive_six_automatically_and_tail_is_retained(self):
  pool=tuple(sorted(n for n,r in CONSUMABLES.items() if r.get('type')=='Tarot' or n in (E,F)))
  if len(pool)<20:pool=tuple((E,F,*('A'+str(i) for i in range(20))))
  law=count_law(pool,2,(E,),None,tuple(n for n in pool if n not in (E,F)),max_uses=32)
  self.assertLess(law['probabilities'].get(6,0),.2);self.assertGreater(law['tail_probability'],0)
  self.assertAlmostEqual(sum(law['probabilities'].values())+law['tail_probability'],1)
  low,high=law['expected_uses_interval'];self.assertGreater(high,low);self.assertLess(low,6)
 def test_wheel_use_eligibility_updates_after_first_success(self):
  law=count_law((E,F,'A'),2,('The Wheel of Fortune',)*2,None,(),True,1,1)
  self.assertEqual(law['probabilities'],{1:.25,2:.75});self.assertEqual(law['expected_uses_interval'][0],1.75)
 def test_pack_best_choice_matches_exhaustive_public_names(self):
  values=(0,0,1,1,1,3.3)
  for n in (1,3,5):self.assertAlmostEqual(best_pack_use(values,n),sum(max(v) for v in combinations(values,n))/comb(6,n))
 def test_growth_respects_shared_money_horizon_and_no_forced_source_activation(self):
  c=normalize(state([card(2)],ante=2,hand_limit=8,consumable_limit=2,money=30,generation={'weights':{'Tarot':1},'slots_per_reroll':2,'eligible':{'Tarot':[E,F,'The Hermit','The Empress']}},buyer={'max_rounds':20}))
  ctx=context(c);q=forecast(c,ctx);self.assertLessEqual(q['expected_purchase_spending'],ctx['spendable_cash']);self.assertGreater(q['expected_uses'],0)
  self.assertEqual(forecast(c,dict(ctx,spendable_cash=0))['expected_uses'],0)
  self.assertGreater(q['expected_uses'],forecast(c,dict(ctx,rounds=1,tarots_available=2))['expected_uses'])
  c['jokers']=[{'name':'Vagabond'}];q=forecast(c,ctx);v=next(s for s in q['sources'] if s['source']=='Vagabond');self.assertEqual(v['expected_uses'],0)

class ConfirmationTests(unittest.TestCase):
 def test_fool_waits_for_actual_copy_and_public_last_use_event(self):
  from pairplay.shopping import AutoBuyer
  s=fixture('D0000013-failure');s['state']['consumables']=[{'id':'f','name':F,'kind':'Tarot'}];s['state']['last_consumable']={'name':E,'kind':'Tarot'}
  b=AutoBuyer();b.proposed={'type':'use_consumable','id':'f'};b.sent(s)
  q=deepcopy(s);q['action_revision']+=1;q['state']['busy']=False;q['state']['consumables']=[{'id':'new-E','name':E,'kind':'Tarot'}]
  self.assertFalse(b._confirmed(q));q['state']['last_consumable']={'name':F,'kind':'Tarot'};self.assertTrue(b._confirmed(q))
 def test_first_emperor_also_waits_for_last_use_event_from_nullable_api_field(self):
  from pairplay.shopping import AutoBuyer
  s=fixture('D0000013-failure');s['state']['consumables']=[{'id':'e','name':E,'kind':'Tarot'}];s['state']['last_consumable']=None
  b=AutoBuyer();b.proposed={'type':'use_consumable','id':'e'};b.sent(s)
  q=deepcopy(s);q['action_revision']+=1;q['state']['busy']=False;q['state']['consumables']=[{'id':'new-f','name':F},{'id':'new-t','name':'The Hermit'}]
  self.assertFalse(b._confirmed(q));q['state']['last_consumable']={'name':E,'kind':'Tarot'};self.assertTrue(b._confirmed(q))
 def test_fool_purchase_counts_exactly_one_tarot_use_in_native_projection(self):
  from Buyer.model import candidate
  c=normalize(state([card(2)],money=20,consumable_limit=2,last_consumable={'name':E,'kind':'Tarot'},tarot_usage=4))
  q=candidate(c,{'id':'f','name':F,'kind':'Tarot','cost':3})
  self.assertEqual(q['tarot_usage'],5);self.assertEqual(c['tarot_usage'],4)
 def test_consumed_public_emperor_is_restored_to_eligible_count_pool(self):
  from Buyer.tarot_chain import ordinary_pool
  c=normalize(state([card(2)],consumable_limit=2,consumables=[{'id':'e','name':E,'kind':'Tarot'}],generation={'eligible':{'Tarot':[F,'The Hermit']}}))
  _,pool=ordinary_pool(c,{'name':E});self.assertIn(E,pool)

class HookTests(unittest.TestCase):
 def test_held_removal_matches_independent_enumeration_with_steel_queens_and_retriggers(self):
  hand=[card(14),card(13,enchant='ENCHANT_STEEL'),card(12),card(2),card(7)]
  js=[d.Jocker('fist',effect='JOCKER_RAISED_FIST'),d.Jocker('queen',effect='JOCKER_HELD_LEVEL_MULT',level=12,amount=13),d.Jocker('mime',effect='JOCKER_HELD_RETRIGGER',amount=1)]
  s=d.GameState(1000,hand,jockers=js,random_held_discard_count=2);actual=d.evaluate(s,[0])['evaluation'];rows=[]
  for removed in combinations(range(1,5),2):
   control=deepcopy(s);control.random_held_discard_count=0;control.cards_in_hand=[c for i,c in enumerate(hand) if i not in removed];rows.append(d.evaluate(control,[0])['evaluation'])
  for key in ('expected_score','expected_awarded_score','win_probability','expected_money'):
   self.assertAlmostEqual(actual[key],sum(r[key] for r in rows)/6,key)
  self.assertEqual(actual['minimum_score'],min(r['minimum_score'] for r in rows));self.assertEqual(actual['maximum_score'],max(r['maximum_score'] for r in rows))
  self.assertEqual(actual['held_removal_outcomes'],6);self.assertIsNone(actual['held_queens']);self.assertIsNone(actual['lucky_step'])
 def test_all_remaining_cards_removed_and_no_discard_counter_cost(self):
  s=d.GameState(100,[card(14),card(2)],discard=3,random_held_discard_count=2,jockers=[d.Jocker('banner',effect='JOCKER_DISCARD_CHIPS',amount=30)])
  actual=d.evaluate(s,[0])['evaluation'];s.random_held_discard_count=0;s.cards_in_hand=s.cards_in_hand[:1]
  self.assertEqual(actual['expected_score'],d.evaluate(s,[0])['evaluation']['expected_score']);self.assertEqual(actual['held_removed_count'],1)

class NativeMathControls(unittest.TestCase):
 def test_order_suppression_agrees_with_exhaustive_small_current_actions(self):
  from Buyer.model import JOKERS
  h=[card(14),card(12,1),card(3,2)]
  for names in (('Photograph','Scholar'),('Photograph','Scholar','Pareidolia')):
   js=[]
   for name in names:
    spec=dict(JOKERS[name]['pairplay']['jocker']);ranks=spec.pop('ranks',None)
    if ranks:spec['rank_mask']=sum(1<<r for r in ranks)
    js.append(d.Jocker(name,**spec))
   s=d.GameState(1e9,h,jockers=js)
   best=0
   for order in permutations(js):
    probe=deepcopy(s);probe.jockers=list(order)
    for n in range(1,4):
     for slots in permutations(range(3),n):best=max(best,d.evaluate(probe,list(slots))['evaluation']['expected_awarded_score'])
   self.assertEqual(d.decide(s)['evaluation']['expected_awarded_score'],best)
 def test_fortune_current_counter_is_permanent_and_suit_independent(self):
  for suit in range(4):
   h=[card(r,suit) for r in (2,3,4,5,6)];s=d.GameState(100,h,jockers=[d.Jocker('fortune',effect='JOCKER_TAROT_MULT',amount=1)],tarot_usage=6)
   actual=d.evaluate(s,list(range(5)))['evaluation'];s.tarot_usage=0;plain=d.evaluate(s,list(range(5)))['evaluation']
   self.assertEqual(actual['mult']-plain['mult'],6)
 def test_flush_recovery_probability_matches_independent_combinations(self):
  h=[card(2,3),card(6,3),card(9,3),card(5,0),card(10,1),card(4,2,enchant='ENCHANT_WILD')]
  pool=[card(3,3),card(8,3),card(7,0),card(12,0),card(13,1),card(14,2,enchant='ENCHANT_STONE')]
  from Buyer.model import HANDS
  s=d.GameState(9999,h,deck=pool,discard=2,hands=2,hand_type_commitment=True,forbidden_hands=[v for v in HANDS.values() if v!='FLUSH'])
  r=d.decide_blind(s);self.assertEqual(r['action']['type'],'DISCARD_CARDS');ids={t['id'] for t in r['action']['targets']};kept=[c for c in h if c.id not in ids]
  count=total=0
  for drawn in combinations(pool,len(ids)):
   cards=kept+list(drawn);wild=sum(c.enchant=='ENCHANT_WILD' for c in cards);count+=any(sum(c.nipe==su and c.enchant not in ('ENCHANT_WILD','ENCHANT_STONE') for c in cards)+wild>=5 for su in range(4));total+=1
  self.assertAlmostEqual(r['decision_context']['suit_completion_probability'],count/total)

class PublicReplayTests(unittest.TestCase):
 def test_six_recorded_snapshots_now_return_current_ids_without_mutation(self):
  a=adapter()
  for n in ('D0000007','D0000010','D0000011','D0000013','D0000016','D0000018'):
   with self.subTest(seed=n):
    s=fixture(n+'-failure');before=deepcopy(s);r=a.choose(s,ROOT);self.assertEqual(s,before);action=r['bridge_action'];self.assertIn(action['type'],('play_cards','discard_cards','use_consumable','reorder_jokers'))
    self.assertLessEqual(set(action.get('cards',[])),{c['id'] for c in s['state']['hand']})
    if n=='D0000016':
     self.assertEqual(action['type'],'discard_cards');self.assertIn('suit',r['evaluation_scope']);self.assertIsNone(r['evaluation']['win_probability'])
 def test_hook_does_not_silently_certify_unrepresented_discard_triggers(self):
  a=adapter();s=fixture('D0000013-failure');s['state']['jokers'].append({'id':'castle','name':'Castle'})
  with self.assertRaisesRegex(a.SnapshotError,'gatilho de descarte'):a._make_state(s,ROOT)
 def test_recorded_ante_five_keeps_fortune_and_sells_wily_for_free_family(self):
  from Buyer.purchase import analyze_shop
  s=fixture('D0000000-fortune-15');s['buyer']={'model':'graph-fast','live_execution':True};before=deepcopy(s)
  r=analyze_shop(s);p=next(p for p in r['buylist'] if p['plan_id']==r['recommended'])
  self.assertEqual(s,before);self.assertEqual([j['name'] for j in s['state']['jokers'] if j['id'] in p['sell_ids']],['Wily Joker'])
  self.assertEqual(p['items'][0]['name'],'The Family');self.assertEqual(p['items'][0]['cost'],0);self.assertTrue(p['native_eligible'])
 def test_hidden_rng_and_future_cards_do_not_enter_native_transport(self):
  a=adapter();s=fixture('D0000013-failure');before=asdict(a._make_state(s,ROOT)[1]);s['state'].update(seed='secret',rng_state={'next':1},next_cards=['secret'])
  self.assertEqual(before,asdict(a._make_state(s,ROOT)[1]))
 def test_stale_stone_sort_is_invalidated_instead_of_inventing_hidden_identity(self):
  r=adapter().choose(fixture('D0000010-failure'),ROOT)
  self.assertTrue(r['uncertainty']['public_model'].get('ordering_invalidated_by_visible_facts'))
 def test_fool_requires_current_public_copy_target_and_c_receives_it(self):
  a=adapter();s=fixture('D0000013-failure');s['state']['consumables']=[{'id':'fool','name':F,'kind':'Tarot','index':0,'sell_value':1}]
  s['actions_available']=[{'type':'use_consumable','parameters':{'id':{'item_ids':['fool']}}}];s['state']['last_consumable']={'name':E,'kind':'Tarot','key':'c_emperor'}
  _,native,*_=a._make_state(s,ROOT);self.assertEqual(native.items[0].effect,'ITEM_COPY_LAST');self.assertTrue(native.items[0].copies_tarot_generator)
  s['state']['last_consumable']['name']=F;_,native,*_=a._make_state(s,ROOT);self.assertEqual(native.items[0].effect,'ITEM_UNMODELED')
 def test_gluttonous_counts_scored_clubs_in_each_blind_without_per_run_cap(self):
  h=[card(r,1) for r in (2,4,6,8,10)];j=d.Jocker('clubs',effect='JOCKER_SCORED_SUIT_MULT',level=1,amount=3)
  # Native Clubs enum is 1 in the API mapping. Count actual scored cards;
  # the same physical cards can trigger again in a later Blind.
  s=d.GameState(1,h,jockers=[j],expose_activation_counts=True);r=d.evaluate(s,list(range(5)))['evaluation']
  plain=deepcopy(s);plain.jockers=[];b=d.evaluate(plain,list(range(5)))['evaluation'];self.assertEqual(r['mult']-b['mult'],15)
  self.assertEqual(d.evaluate(s,list(range(5)))['evaluation']['expected_score'],r['expected_score'])
if __name__=='__main__':unittest.main()
