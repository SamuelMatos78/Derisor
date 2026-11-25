"""Series33 public-state replays and independent finite-population controls."""
from collections import Counter
from copy import deepcopy
from itertools import combinations, permutations, product
from math import comb
from pathlib import Path
from unittest.mock import Mock,patch
import importlib.util,json,os,unittest
import derrisor as d
from Buyer.hand_stats import composition
from Buyer.market import analyze_pack,_attach_hand
from Buyer.model import normalize,liquidation,candidate,Unsupported
from Buyer.response import ResponseEvaluator
from Buyer.fast import Graph,native_config
from pairplay.shopping import AutoBuyer
ROOT=Path(__file__).resolve().parents[1];FIX=Path(__file__).parent/'fixtures/series33'
def record(name):return json.loads((FIX/(name+'.json')).read_text())
def fixture(name):
 q=record(name)['snapshot'];q['buyer']={'model':'graph-fast','live_execution':True};return q
def adapter():
 path=Path(os.environ.get('DERISOR_BRIDGE_PROJECT',ROOT.parent.parent/'capangas/derisor-bridge'))/'engine_adapter.py'
 spec=importlib.util.spec_from_file_location('series33_adapter',path);a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a);return a

def card(i,r,s=0,**kw):return d.Card(str(i),r,11 if r==14 else min(r,10),s,**kw)

class ProbabilityTests(unittest.TestCase):
 def test_lucky_glass_order_has_exact_law_without_bloodstone(self):
  s=d.GameState(400,[card('l',5,enchant='ENCHANT_LUCKY'),card('g',5,enchant='ENCHANT_GLASS')])
  for order,outcomes in (([0,1],[80,880]),([1,0],[80,480])):
   a=d.evaluate(s,order)['evaluation'];self.assertEqual(a['expected_awarded_score'],.8*outcomes[0]+.2*outcomes[1]);self.assertAlmostEqual(a['win_probability'],.2)
   self.assertEqual(a['minimum_score'],min(outcomes));self.assertEqual(a['maximum_score'],max(outcomes))
 def test_rank_law_matches_enumeration_of_old_draws_and_random_additions(self):
  deck=[card(i,r,i%4) for i,r in enumerate((2,2,3,4,7))];deck[-1].enchant='ENCHANT_STONE';deck[0].debuffed=True
  weights={2:.5,3:.5};names=('PAIR','TWO_PAIR','THREE_OF_A_KIND','FULL_HOUSE','FOUR_OF_A_KIND','FIVE_OF_A_KIND')
  for draws in (3,4,5):
   expected=Counter();total=0
   for ranks in product((2,3),repeat=2):
    population=deck+[card('new'+str(i),r) for i,r in enumerate(ranks)]
    for sample in combinations(population,draws):
     counts=Counter(c.level for c in sample if c.enchant!='ENCHANT_STONE');v=list(counts.values());pairs=sum(n>=2 for n in v);maximum=max(v,default=0)
     present=(pairs>=1,pairs>=2,maximum>=3,pairs>=2 and maximum>=3,maximum>=4,maximum>=5)
     p=.25/comb(7,draws);total+=p
     for name,found in zip(names,present):expected[name]+=p*found
   actual=composition(deck,draws,{},added=2,rank_weights=weights)
   self.assertAlmostEqual(total,1);self.assertAlmostEqual(actual['mass'],1)
   for name in names:self.assertAlmostEqual(actual[name],expected[name],msg=(draws,name))
 def test_flush_law_matches_wild_suit_mixture_and_stone_mass(self):
  from Buyer.hand_stats import flush_probability
  deck=[card(0,2,0),card(1,3,1),card(2,4,2,enchant='ENCHANT_WILD'),card(3,5,0,enchant='ENCHANT_STONE'),card(4,6,0,enchant='ENCHANT_WILD',debuffed=True)]
  law=[(s,w,.2 if w else .2) for s,w in [(0,True),(0,False),(1,False),(2,False),(3,False)]]
  expected=0
  for generated in product(law,repeat=2):
   new=[card('n'+str(i),2,s,enchant='ENCHANT_WILD' if w else 'ENCHANT_NONE') for i,(s,w,_) in enumerate(generated)]
   for sample in combinations(deck+new,4):
    wild=sum(c.enchant=='ENCHANT_WILD' and not c.debuffed for c in sample)
    colors=Counter(c.nipe for c in sample if c.enchant!='ENCHANT_STONE' and (c.enchant!='ENCHANT_WILD' or c.debuffed))
    expected+=.04/comb(7,4)*any(wild+colors[s]>=3 for s in range(4))
  self.assertAlmostEqual(flush_probability(deck,4,2,.2,3),expected)
 def test_cash_option_grouping_matches_every_ordered_revelation(self):
  from Buyer.order import cash_option
  names=('The Hermit','Temperance','Other1','Other2','Other3');rows=[{'name':n,'kind':'Tarot'} for n in names]
  def options(c,g,excluded,**kw):
   left=[r for r in rows if r['name'] not in excluded];return [(r,1/len(left)) for r in left]
  config={'jokers':[{'sell_value':6}]};pack={}
  for choose in (1,2):
   expected=prob=0
   for reveal in permutations(names,3):
    cash=[n for n in reveal if n in ('The Hermit','Temperance')];best=0
    for length in range(1,min(choose,len(cash))+1):
     for order in permutations(cash,length):
      money=4
      for name in order:money+=min(money,20) if name=='The Hermit' else 6
      best=max(best,money-4)
    expected+=best/60;prob+=bool(cash)/60
   with patch('Buyer.market.generation',return_value={}),patch('Buyer.market._options',side_effect=options),patch('Buyer.market.pack_spec',return_value={'kind':'Arcana','size':3,'choose':choose}):r=cash_option(config,pack,4)
   self.assertAlmostEqual(r['expected_cash_option'],expected);self.assertAlmostEqual(r['cash_reveal_probability'],prob)

class PackTests(unittest.TestCase):
 def test_recorded_paid_buffoons_salvage_known_resale_without_unmodelled_score(self):
  for name in ('D0000000-buffoon-salvage','D0000002-buffoon-salvage'):
   q=fixture(name);original=deepcopy(q);r=analyze_pack(q);self.assertEqual(q,original)
   self.assertEqual(r['action']['type'],'choose_pack_item');self.assertEqual(r['liquidation']['sell_value'],2)
   self.assertEqual(r['prediction']['mean_score_per_played_hand'],r['baseline']['mean_score_per_played_hand'])
   self.assertGreaterEqual(r['prediction']['cash_after_purchase'],r['baseline']['cash_after_purchase']+2)
 def test_liquidation_requires_a_slot_and_sellable_observed_joker(self):
  c=normalize(fixture('D0000000-buffoon-salvage'));row={**c['raw']['pack']['cards'][0],'cost':0}  # Revealed choice: the pack was already paid.
  with self.assertRaises(Unsupported):liquidation(c,{**row,'eternal':True})
  c['joker_limit']=len(c['jokers'])
  with self.assertRaises(Unsupported):liquidation(c,row)
  self.assertGreater(liquidation(c,{**row,'edition_key':'e_negative'})['money'],c['money'])
 def test_salvage_waits_for_acquisition_then_sells_the_observed_owned_id(self):
  s=fixture('D0000000-buffoon-salvage');b=AutoBuyer(options={'model':'graph-fast'});a=b.next_action(s,Mock());b.sent(s)
  q=deepcopy(s);q['action_revision']+=1;q['state']['busy']=False
  self.assertFalse(b._confirmed(q))
  row=next(r for r in s['state']['pack']['cards'] if r['id']==a['id']);q['state']['phase']='SHOP'
  q['state']['jokers'].append({**row,'id':'jokers:owned'});q['actions_available']=[{'type':'sell_item','parameters':{'id':{'item_ids':['jokers:owned']}}}]
  self.assertTrue(b._confirmed(q));self.assertTrue(b._confirmed(q));self.assertEqual(len(b.steps),1)
  self.assertEqual(b.next_action(q,Mock()),{'type':'sell_item','id':'jokers:owned'});b.sent(q)
  done=deepcopy(q);done['action_revision']+=1;done['state']['jokers']=s['state']['jokers'];done['state']['money']+=row['sell_value'];self.assertTrue(b._confirmed(done))
 def test_recorded_grim_integrates_unknown_creation_instead_of_inventing_cards(self):
  s=fixture('grim-pack');r=analyze_pack(s);self.assertEqual(r['action']['type'],'choose_pack_item')
  p=r['buylist'][0];self.assertEqual(p['items'][0]['name'],'Grim');law=p['random_effect']
  self.assertEqual((law['destroyed_count'],law['added_count']),(1,2));self.assertEqual(law['rank_distribution'],{14:1})
  self.assertEqual(p['prediction']['mean_score_per_played_hand'],r['baseline']['mean_score_per_played_hand'])
  self.assertIn('Immolate',r['excluded_choices'])
 def test_random_creation_waits_for_observed_full_deck_population(self):
  s=fixture('grim-pack');row=next(r for r in s['state']['pack']['cards'] if r['name']=='Grim');b=AutoBuyer();b.proposed={'type':'choose_pack_item','id':row['id']};b.sent(s)
  q=deepcopy(s);q['action_revision']+=1;q['state']['phase']='SHOP';q['state']['busy']=False
  self.assertFalse(b._confirmed(q))
  q['state']['shop_analysis']['full_deck'][0]['count']+=1;self.assertTrue(b._confirmed(q))
 def test_hologram_grows_by_created_cards_not_net_deck_size(self):
  from Buyer.random_consumables import value
  s=fixture('grim-pack');c=_attach_hand(normalize(s),s['state']['hand'])
  c['jokers']=[*c['jokers'][:4],{'id':'hologram','name':'Hologram','kind':'Joker','sell_value':3,'visible_properties':{'x_mult':2}}]
  e=ResponseEvaluator()
  try:
   g=Graph(c,e.evaluate(native_config(c)))
   for name,count in (('Familiar',3),('Grim',2),('Incantation',4)):
    law=value(g,{'name':name,'kind':'Spectral'});self.assertEqual(law['known_counter_growth'],[{'name':'Hologram','delta_xmult':.25*count}])
  finally:e.close()
 def test_all_three_verified_spectral_generators_have_formation_laws(self):
  from Buyer.random_consumables import value
  s=fixture('grim-pack');c=_attach_hand(normalize(s),s['state']['hand']);e=ResponseEvaluator();g=Graph(c,e.evaluate(native_config(c)))
  try:
   for name,count in (('Familiar',3),('Grim',2),('Incantation',4)):
    row={'id':'spectral','name':name,'kind':'Spectral','_pack_use':True,'cost':0};r=value(g,row);self.assertEqual(r['added_count'],count);self.assertAlmostEqual(r['formation_after']['mass'],1)
    changed=candidate(c,row);self.assertEqual(changed['deck'],c['deck'])
  finally:e.close()

class PublicContextTests(unittest.TestCase):
 def test_public_boss_is_kept_for_shops_and_reset_at_new_ante_or_session(self):
  s=fixture('mouth-shop-6');context=record('mouth-shop-6')['announced_context'];b=AutoBuyer();seen=[]
  def analyze(q,**kw):seen.append(q);return {'status':'evaluated','buylist':[{'action':'save'}]}
  with patch('Buyer.purchase.analyze_shop',side_effect=analyze),patch('Buyer.market.analyze_held',return_value=None),patch('Buyer.skips.decide_skip',return_value={'action':{'type':'select_blind','blind':'Small'}}):
   menu=deepcopy(s);menu['state']['phase']='BLIND_SELECT';menu['state']['skip_context']=context;menu['actions_available']=[{'type':'select_blind','parameters':{'blind':'Small'}}];b.next_action(menu,Mock())
   s['actions_available']=[{'type':'cash_out'}];b.next_action(s,Mock());self.assertEqual(seen[-1]['state']['announced_blinds'],context)
   c=normalize(seen[-1]);self.assertEqual(c['announced_boss']['name'],'The Mouth')
   s['state']['ante']+=1;b.next_action(s,Mock());self.assertNotIn('announced_blinds',seen[-1]['state'])
   s['session_id']='new';b.next_action(s,Mock());self.assertNotIn('announced_blinds',seen[-1]['state'])
 def test_trousers_availability_includes_full_house_without_double_counting(self):
  from tests.test_fast_graph import fast_state
  cards=[card(i,r,i%4) for i,r in enumerate((2,2,2,3,3))];c=normalize(fast_state(deck=cards,hand_limit=5,target_score=10,offers=[]));c['options']['max_rounds']=3;e=ResponseEvaluator()
  try:
   b=e.evaluate(native_config(c));self.assertEqual(b['hand_formation']['probabilities']['TWO_PAIR'],1);self.assertEqual(b['hand_formation']['probabilities']['FULL_HOUSE'],1)
   g=Graph(c,b);r=g.progression({'id':'trousers','name':'Spare Trousers','kind':'Joker'})
   self.assertGreater(r['strength'],0);event=next(t for t in r['terms'] if t['condition']=='hand_pattern')
   # The graph averages growth exposure across the remaining horizon;
   # one available trigger must not become two overlapping trigger events.
   self.assertAlmostEqual(event['events'],1.5)
  finally:e.close()
 def test_suit_exposure_counts_scored_cards_instead_of_all_five_slots(self):
  from tests.test_fast_graph import fast_state
  cards=[card(i,r,i) for i,r in enumerate((2,5,8,14))]
  c=normalize(fast_state(deck=cards,hand_limit=4,offers=[]));e=ResponseEvaluator()
  try:
   b=e.evaluate(native_config(c));self.assertEqual(b['expected_scored_card_count'],1)
   self.assertEqual(b['expected_suit_processings'],[0,0,0,1]);self.assertEqual(b['scored_card_count_distribution'][1],1)
   g=Graph(c,b);self.assertEqual(g.ctx['suit_processings'],[0,0,0,1])
  finally:e.close()
 def test_announced_mouth_scores_separate_fixed_type_policies(self):
  q=fixture('mouth-shop-6');q['state']['announced_blinds']=record('mouth-shop-6')['announced_context'];c=normalize(q);c['options']['response_samples']=4;c['options']['max_rounds']=1
  e=ResponseEvaluator()
  try:
   r=e.evaluate(native_config(c));g=r['announced_boss_guard'];self.assertIn(g['fixed_type'],g['policies']);self.assertIn('unavailable type scores zero',g['scope']);self.assertIn('Two Pair',g['policies'])
   self.assertGreater(r['expected_scored_card_count'],0);self.assertAlmostEqual(sum(r['scored_card_count_distribution'].values()),1)
  finally:e.close()
 def test_negative_uses_one_slot_and_adds_one_slot(self):
  c=normalize(fixture('negative-skip'));row={'id':'neg','name':'Joker','kind':'Joker','cost':0,'sell_value':1,'edition_key':'e_negative'}
  c['joker_limit']=len(c['jokers']);q=candidate(c,row);self.assertEqual(q['joker_limit']-len(q['jokers']),c['joker_limit']-len(c['jokers']))

class NativeGrowthTests(unittest.TestCase):
 def test_recorded_trousers_uses_protected_winning_hand_for_positive_growth(self):
  q=fixture('trousers-Small-Blind');r=adapter().choose(q,ROOT);self.assertEqual(r['bridge_action']['type'],'discard_cards')
  self.assertGreater(r['evaluation']['protected_redraw_permanent_mult_lower_bound'],0);self.assertEqual(r['decision_context']['redraw_closure_probability_lower_bound'],1)
  self.assertNotIn('hand:21877',r['bridge_action']['cards'])
 def test_protected_growth_certificate_is_below_exhaustive_public_outcomes(self):
  held=[card(i,r,i%4) for i,r in enumerate((14,2,3,4,12))];deck=[card('d'+str(i),r,i%4) for i,r in enumerate((2,3,4,5,5,6))]
  s=d.GameState(100,held,deck=deck,discard=2,hands=4,jockers=[d.Jocker('flat',mult=20),d.Jocker('trousers',effect='JOCKER_HAND_GROWTH',hand='TWO_PAIR',amount=2,mult=2)])
  r=d.decide_blind(s);self.assertEqual(r['action']['type'],'DISCARD_CARDS');ids={v['id'] for v in r['action']['targets']};kept=[c for c in held if c.id not in ids];total=gain=0
  for drawn in combinations(deck,len(ids)):
   state=deepcopy(s);state.cards_in_hand=kept+list(drawn);state.deck=[c for c in deck if c not in drawn];state.discard-=1
   best=d.decide_blind(state,allow_discard=False)['evaluation'];self.assertEqual(best['win_probability'],1);gain+=best['permanent_mult'];total+=1
  self.assertGreaterEqual(gain/total+1e-10,r['evaluation']['protected_redraw_permanent_mult_lower_bound'])
 def test_rank_response_bounds_do_not_exceed_brute_force_with_debuffed_draws(self):
  from Buyer.model import HANDS
  held=[card(i,r,i%4,enchant='ENCHANT_GLASS' if i==0 else 'ENCHANT_NONE') for i,r in enumerate((2,2,3,4))]
  pool=[card('d'+str(i),r,i%4,debuffed=i==0) for i,r in enumerate((3,4,5,5))]
  s=d.GameState(100,held,deck=pool,discard=2,hands=2,hand_type_commitment=True,forbidden_hands=sorted(set(HANDS.values())-{'TWO_PAIR'}))
  r=d.decide_blind(s);ids={v['id'] for v in r['action']['targets']};kept=[c for c in held if c.id not in ids];closed=paced=total=0
  for drawn in combinations(pool,len(ids)):
   state=deepcopy(s);state.cards_in_hand=kept+list(drawn);state.deck=[c for c in pool if c not in drawn]
   try:floor=d.decide_blind(state,allow_discard=False)['evaluation']['minimum_score']
   except d.Error:floor=0
   closed+=floor>=s.target_score;paced+=floor*s.hands>=s.target_score;total+=1
  self.assertGreaterEqual(closed/total+1e-10,r['evaluation'].get('rank_recovery_closure_lower',0))
  self.assertGreaterEqual(paced/total+1e-10,r['evaluation'].get('rank_recovery_pace_probability',0))
 def test_locked_recovery_keeps_type_and_score_pace_evidence_separate(self):
  s=fixture('mouth-enhanced-discard');r=adapter().choose(s,ROOT);self.assertIsNone(r['evaluation']['win_probability']);self.assertIsNone(r['evaluation']['expected_awarded_score'])
  self.assertGreater(r['evaluation']['rank_recovery_pace_probability'],0);self.assertGreater(r['decision_context']['type_recovery_probability'],0)

if __name__=='__main__':unittest.main()
