"""Recorded free shop items, Bell redraw constraints and terminal outcomes."""
from copy import deepcopy
from dataclasses import asdict
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock,patch
import importlib.util,json,os,unittest
import derrisor as d
from Buyer.model import normalize,candidate,liquidation,Unsupported
from Buyer.fast import Graph,native_config
from Buyer.response import ResponseEvaluator
from Buyer.purchase import analyze_shop
from pairplay.shopping import AutoBuyer
from pairplay.outcome import run_outcome
ROOT=Path(__file__).resolve().parents[1];FIX=Path(__file__).parent/'fixtures/series34'
def fixture(name):
 q=json.loads((FIX/(name+'.json')).read_text());s=q.get('snapshot',q);s['buyer']={'model':'graph-fast','live_execution':True};return s
def adapter():
 p=Path(os.environ.get('DERISOR_BRIDGE_PROJECT',ROOT.parent.parent/'capangas/derisor-bridge'))/'engine_adapter.py'
 spec=importlib.util.spec_from_file_location('series34_adapter',p);a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a);return a
def card(i,r,s=0,**kw):return d.Card(str(i),r,11 if r==14 else min(r,10),s,**kw)
def remove_offer(s,identity):
 for area,rows in s['state']['shop'].items():s['state']['shop'][area]=[r for r in rows if r['id']!=identity]

class FreeShopTests(unittest.TestCase):
 def test_recorded_free_unsupported_jokers_are_explicit_cash_plans(self):
  for name in ('D0000001-free-0','D0000001-free-2'):
   q=fixture(name);before=deepcopy(q);r=analyze_shop(q);p=r['buylist'][0]
   self.assertEqual(q,before);self.assertEqual(r['guaranteed_cash_gain'],3);self.assertEqual(r['recommended_action'],'buy')
   self.assertIn(p['items'][0]['name'],('Midas Mask','Onyx Agate'));self.assertEqual(p['liquidation']['sell_value'],3)
   self.assertEqual(p['execution_steps'][0]['type'],'buy_item');self.assertEqual(p['execution_steps'][0]['cost'],0)
   self.assertEqual(p['prediction']['mean_score_per_played_hand'],r['baseline']['mean_score_per_played_hand'])
   self.assertFalse(r['reroll']['recommended'])
 def test_acquire_wait_sell_and_reobserve_collect_both_real_resales(self):
  s=fixture('D0000001-free-2');b=AutoBuyer(options={'model':'graph-fast'});original_money=s['state']['money'];taken=[]
  for index in range(2):
   a=b.next_action(s,Mock());self.assertEqual(a['type'],'buy_item');row=next(r for r in s['state']['shop']['jokers'] if r['id']==a['id']);taken.append(row['name']);b.sent(s)
   q=deepcopy(s);q['action_revision']+=1;q['state']['busy']=False
   self.assertFalse(b._confirmed(q));remove_offer(q,a['id']);self.assertFalse(b._confirmed(q))
   owned={**row,'id':'owned:liquidation:'+str(index)};q['state']['jokers'].append(owned)
   q['actions_available'].append({'type':'sell_item','parameters':{'id':{'item_ids':[owned['id']]}}})
   self.assertEqual(b.next_action(q,Mock()),{'type':'sell_item','id':owned['id']});b.sent(q)
   self.assertFalse(b._confirmed(q));q['action_revision']+=1;q['state']['jokers']=[r for r in q['state']['jokers'] if r['id']!=owned['id']]
   self.assertFalse(b._confirmed(q));q['state']['money']+=row['sell_value'];self.assertTrue(b._confirmed(q));s=q
  self.assertEqual(set(taken),{'Midas Mask','Onyx Agate'});self.assertEqual(s['state']['money'],original_money+6)
  self.assertEqual([r['name'] for r in s['state']['jokers']],['Joker Stencil'])
 def test_aggregate_liquidations_record_payment_and_do_not_invent_ownership(self):
  c=normalize(fixture('D0000001-free-2'));e=ResponseEvaluator()
  try:
   g=Graph(c,e.evaluate(native_config(c)));rows=[r for r in c['offers'] if r['kind']=='Joker'];_,cash,steps=g.choose(rows)
   self.assertEqual(cash,6);self.assertEqual(len(steps),2)
   changed=c
   for step in steps:changed=candidate(changed,step['row'],sell=step['sell'])
   self.assertEqual(changed['jokers'],c['jokers']);self.assertEqual(len(changed['prices_paid']),2)
  finally:e.close()
 def test_unaffordable_full_slot_and_eternal_are_not_free_cash(self):
  c=normalize(fixture('D0000001-free-2'));row=next(r for r in c['offers'] if r['name']=='Midas Mask')
  for changed,item in (({**c,'joker_limit':len(c['jokers'])},row),(c,{**row,'eternal':True}),(c,{**row,'cost':c['money']+1})):
   with self.assertRaises(Unsupported):liquidation(changed,item)
  original=deepcopy(c);q=liquidation(c,{**row,'cost':2});self.assertEqual(q['money'],c['money']+1);self.assertEqual(q['prices_paid'][row['id']],2);self.assertEqual(c,original)
 def test_real_price_or_resale_changes_stop_before_unauthorized_sale(self):
  s=fixture('D0000001-free-2');b=AutoBuyer(options={'model':'graph-fast'});a=b.next_action(s,Mock());b.sent(s)
  q=deepcopy(s);q['action_revision']+=1;q['state']['busy']=False;remove_offer(q,a['id']);row=next(r for r in s['state']['shop']['jokers'] if r['id']==a['id']);q['state']['jokers'].append({**row,'id':'new','sell_value':99})
  from pairplay.balatrobot import InvalidState
  with self.assertRaisesRegex(InvalidState,'Liquidation observation'):b._confirmed(q)

class BellTests(unittest.TestCase):
 def test_recorded_last_hand_discards_required_card_with_other_cards(self):
  s=fixture('D0000000-bell-3');before=deepcopy(s);r=adapter().choose(s,ROOT)
  self.assertEqual(s,before);self.assertEqual(r['bridge_action']['type'],'discard_cards')
  self.assertGreater(len(r['bridge_action']['cards']),1);self.assertIn(s['state']['selected_cards'][0],r['bridge_action']['cards'])
  self.assertLessEqual(set(r['bridge_action']['cards']),{c['id'] for c in s['state']['hand']})
  self.assertEqual(r['decision_context']['discard_reason'],'last_hand_guaranteed_loss_without_discard')
  self.assertFalse(r['decision_context']['redraw_bound_available']);self.assertEqual(r['evaluation']['win_probability'],0)
 def test_current_id_is_remapped_after_rank_suit_reordering(self):
  s=fixture('D0000000-bell-3');s['state']['hand'].reverse()
  for i,c in enumerate(s['state']['hand']):c['index']=i
  r=adapter().choose(s,ROOT);self.assertEqual(r['bridge_action']['type'],'discard_cards');self.assertIn(s['state']['selected_cards'][0],r['bridge_action']['cards'])
 def test_one_draw_forced_distribution_matches_independent_slot_enumeration(self):
  held=[card('forced',2,1)]+[card(i,r,0) for i,r in enumerate((3,4,5,6,7))];pool=[card('draw',8,0)]
  s=d.GameState(1030,held,deck=pool,hands=2,discard=2,required_card_slots=[0]);r=d.decide_blind(s)
  self.assertEqual(r['action']['type'],'DISCARD_CARDS');self.assertEqual([v['id'] for v in r['action']['targets']],['forced'])
  new=held[1:]+pool;mean=probability=0
  for slot in range(len(new)):
   state=deepcopy(s);state.cards_in_hand=new;state.deck=[];state.required_card_slots=[slot];a=d.decide_blind(state,allow_discard=False)['evaluation'];mean+=min(s.target_score,a['minimum_score'])/len(new);probability+=a['win_probability']/len(new)
  self.assertAlmostEqual(probability,5/6);self.assertAlmostEqual(r['decision_context']['redraw_closure_probability_lower_bound'],probability)
  self.assertAlmostEqual(r['decision_context']['redraw_expected_capped_score_lower_bound'],mean)
 def test_multi_draw_worst_forced_certificate_is_below_exhaustive_outcomes(self):
  held=[card('f',2),card('a',9),card('b',9,1),card('c',3),card('d',4)];pool=[card('p0',9,2),card('p1',9,3),card('p2',5),card('p3',14)]
  s=d.GameState(2000,held,deck=pool,hands=2,discard=2,required_card_slots=[0]);r=d.decide_blind(s);self.assertEqual(r['action']['type'],'DISCARD_CARDS')
  ids={v['id'] for v in r['action']['targets']};self.assertIn('f',ids);self.assertGreater(len(ids),1);kept=[c for c in held if c.id not in ids]
  mean=probability=total=0
  for drawn in combinations(pool,len(ids)):
   hand=kept+list(drawn)
   for slot in range(len(hand)):
    state=deepcopy(s);state.cards_in_hand=hand;state.deck=[c for c in pool if c not in drawn];state.required_card_slots=[slot];a=d.decide_blind(state,allow_discard=False)['evaluation'];mean+=min(s.target_score,a['minimum_score']);probability+=a['win_probability'];total+=1
  self.assertLessEqual(r['decision_context']['redraw_expected_capped_score_lower_bound'],mean/total+1e-10)
  self.assertLessEqual(r['decision_context']['redraw_closure_probability_lower_bound'],probability/total+1e-10)
 def test_certain_winning_play_keeps_forced_card_and_uses_no_discard(self):
  s=d.GameState(10,[card('f',2),card('a',9)],deck=[card('p',9)],hands=1,discard=2,required_card_slots=[0]);r=d.decide_blind(s)
  self.assertEqual(r['action']['type'],'PLAY_CARDS');self.assertIn('f',[v['id'] for v in r['action']['targets']])
 def test_hidden_rng_fields_cannot_change_the_forced_contract(self):
  s=fixture('D0000000-bell-3');a=adapter();before=asdict(a._make_state(s,ROOT)[1]);s['state'].update(seed='secret',rng_state={'next':9},next_cards=['forced_future'])
  self.assertEqual(before,asdict(a._make_state(s,ROOT)[1]))

class OutcomeTests(unittest.TestCase):
 def test_recorded_false_victory_is_a_loss(self):
  s=fixture('D0000000-last')['state'];self.assertEqual(s['run_outcome'],'win');self.assertEqual(s['phase'],'GAME_OVER');self.assertEqual(run_outcome(s),'loss')
 def test_confirmed_victory_and_saved_low_score_are_not_rejected(self):
  self.assertEqual(run_outcome({'phase':'ROUND_EVAL','run_outcome':'win','win_confirmed':True}),'win')
  self.assertEqual(run_outcome({'phase':'GAME_OVER','run_outcome':'win','win_confirmed':True}),'win')
  self.assertIsNone(run_outcome({'phase':'ROUND_EVAL','run_outcome':'win','win_confirmed':False}))
  self.assertIsNone(run_outcome({'phase':'MENU','run_outcome':'win','win_confirmed':True}))
 def test_benchmark_counts_old_api_game_over_flag_as_loss(self):
  from tests.test_seed_benchmark import FakeGame
  from pairplay.benchmark import Runner,SEEDS
  game=FakeGame()
  def play(_):game.game.update(phase='GAME_OVER',run_outcome='win');return 0
  with TemporaryDirectory() as path,patch('pairplay.benchmark.SEEDS',SEEDS[:1]):
   r=Runner(path,client=game,play=play).run();self.assertEqual(r['summary']['wins'],0);self.assertEqual(r['summary']['losses'],1)
   self.assertEqual(json.loads((Path(path)/SEEDS[0]/'result.json').read_text())['status'],'loss')

if __name__=='__main__':unittest.main()
