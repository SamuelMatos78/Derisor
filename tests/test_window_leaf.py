"""Recorded failure vectors; no hidden draw order and no live actions."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

import derrisor as d
from pairplay.catalog import state_from_dict
from pairplay.__main__ import _joker_sale_complete,_run_bridge
from pairplay.balatrobot import InvalidState

FIXTURES=Path(__file__).parent/'fixtures'


def native(name):
    return state_from_dict(json.loads((FIXTURES/'window-leaf-native.json').read_text())[name])


class NativeFailureVectorTests(unittest.TestCase):
    def test_window_uses_remaining_discard_instead_of_certain_terminal_loss(self):
        s=native('window');before=deepcopy(s)
        control=d.decide_blind(s,allow_discard=False)
        self.assertEqual(control['evaluation']['expected_awarded_score'],1998)
        self.assertEqual(s.target_score,2134)
        result=d.decide_blind(s)
        self.assertEqual(result['action']['type'],'DISCARD_CARDS')
        self.assertEqual({r['slot'] for r in result['action']['targets']},{6})
        self.assertEqual(result['decision_context']['discard_reason'],'last_hand_guaranteed_loss_without_discard')
        self.assertAlmostEqual(result['decision_context']['redraw_closure_probability_lower_bound'],1)
        # The new one-card certificate beats the former two-card escape.
        # Verify every eligible physical replacement in both held orders.
        for i,drawn in enumerate(s.deck):
            held=s.cards_in_hand[:6]+s.cards_in_hand[7:]+[drawn]
            for cards in (held,list(reversed(held))):
                probe=replace(s,cards_in_hand=cards,deck=s.deck[:i]+s.deck[i+1:],discard=0)
                self.assertGreaterEqual(d.decide(probe)['evaluation']['minimum_score'],s.target_score)
        self.assertEqual(s,before)

    def test_window_change_does_not_spend_a_winning_hand_or_invent_resources(self):
        s=native('window')
        for modified in (replace(s,target_score=1900),replace(s,discard=0),replace(s,deck=[])):
            self.assertEqual(d.decide_blind(modified)['action']['type'],'PLAY_CARDS')
        two=d.decide_blind(replace(s,hands=2));ctx=two['decision_context']
        self.assertEqual(two['action']['type'],'DISCARD_CARDS')
        self.assertAlmostEqual(ctx['discard_model_clearance'],ctx['play_model_clearance'])
        self.assertLess(ctx['discard_model_hands'],ctx['play_model_hands'])

    def test_leaf_chooses_recovered_scoring_not_the_largest_sale_price(self):
        s=native('leaf');before=deepcopy(s);result=d.decide_blind(s)
        self.assertEqual(result['action']['type'],'SELL_JOKER')
        self.assertEqual(result['action']['id'],'jokers:14042') # Swashbuckler, $2; Blackboard pays $4.
        self.assertEqual(result['evaluation']['expected_awarded_score'],11890)
        self.assertEqual(result['evaluation_scope'],'post_sale_current_play_projection')
        self.assertEqual(s,before)
        slot=result['action']['slot'];post=replace(s,joker_sale_clears_debuff=False,
            cards_in_hand=[replace(c,debuffed=False) for c in s.cards_in_hand],
            jockers=s.jockers[:slot]+s.jockers[slot+1:],money=s.money+s.jockers[slot].sell_value)
        observed=d.decide_blind(post,allow_discard=False)
        self.assertEqual(observed['evaluation']['expected_awarded_score'],11890)
        self.assertNotEqual(observed['action']['type'],'SELL_JOKER')

    def test_leaf_does_not_require_an_illegal_sale_or_sell_when_budget_already_met(self):
        s=native('leaf')
        for modified in (replace(s,joker_sale_clears_debuff=False),replace(s,target_score=1),replace(s,target_score=60000),
                         replace(s,jockers=[replace(j,eternal=True) for j in s.jockers]),replace(s,jockers=[])):
            self.assertNotEqual(d.decide_blind(modified,allow_discard=False)['action']['type'],'SELL_JOKER')
        protected=replace(s,jockers=[replace(j,eternal=True) if j.id=='jokers:14042' else j for j in s.jockers])
        self.assertNotEqual(d.decide_blind(protected)['action']['id'],'jokers:14042')
        with self.assertRaises(TypeError):d.decide_blind(replace(s,joker_sale_clears_debuff=1))

    def test_second_run_preserves_current_scores_and_all_certain_winning_actions(self):
        rows=json.loads((FIXTURES/'second-run-regression.json').read_text());count=0
        for index,row in enumerate(rows):
            if 'native_state' not in row:continue
            actual=d.decide_blind(state_from_dict(row['native_state']))
            evaluation=actual['evaluation'];previous_evaluation=row['decision']['evaluation']
            if evaluation.get('non_scoring_fillers'):
                self.assertEqual(actual['action']['type'],'PLAY_CARDS')
                self.assertLess(evaluation['win_probability'],1)
                self.assertEqual(set(previous_evaluation['play_slots'])|set(evaluation['scored_card_slots']),set(previous_evaluation['play_slots']))
                self.assertTrue(set(previous_evaluation['play_slots'])<=set(evaluation['play_slots']))
                self.assertEqual(len(evaluation['play_slots'])-len(previous_evaluation['play_slots']),evaluation['non_scoring_fillers'])
                self.assertGreaterEqual(evaluation['filler_pair_probability_after'],evaluation['filler_pair_probability_before'])
                omitted={'play_slots','non_scoring_fillers','filler_pair_probability_before','filler_pair_probability_after','held_queens'}
                native_state=state_from_dict(row['native_state'])
                self.assertEqual(evaluation['held_queens'],sum(c.level==12 and not c.debuffed
                    for i,c in enumerate(native_state.cards_in_hand) if i not in evaluation['play_slots']))
                self.assertEqual({k:v for k,v in evaluation.items() if k not in omitted},
                                 {k:v for k,v in previous_evaluation.items() if k not in omitted},index)
            else:self.assertEqual(evaluation,previous_evaluation,index)
            previous=row['decision']['action']
            if previous['type'] not in ('PLAY_CARDS','DISCARD_CARDS') or actual['evaluation']['win_probability']==1:
                self.assertEqual(actual['action'],previous,index)
            if actual['action']['type']=='DISCARD_CARDS' and actual['decision_context']['discard_reason']!='last_hand_guaranteed_loss_without_discard':
                ctx=actual['decision_context']
                if ctx.get('discard_resource_model'):
                    self.assertGreaterEqual(ctx['discard_model_clearance'],ctx['play_model_clearance']-1e-12)
                    self.assertTrue(ctx['discard_model_clearance']>ctx['play_model_clearance']+1e-12 or
                        ctx['discard_model_residual_score']<ctx['play_model_residual_score']-1e-12 or
                        ctx['discard_model_hands']<ctx['play_model_hands']-1e-12)
                else:self.assertTrue(ctx['redraw_closure_probability_lower_bound']>actual['evaluation']['win_probability'] or ctx['redraw_expected_capped_score_lower_bound']>min(actual['evaluation']['expected_awarded_score'],state_from_dict(row['native_state']).target_score))
            count+=1
        self.assertEqual(count,48) # The additional public-hidden case is covered by bridge tests.


class SaleConfirmationTests(unittest.TestCase):
    def test_one_sale_waits_for_money_disabled_blind_and_card_refresh(self):
        s=json.loads((FIXTURES/'leaf-final.json').read_text());game=s['state'];identity='jokers:14042'
        pending={'id':identity,'session':s['session_id'],'run':game['run_id'],'money_after':3}
        self.assertFalse(_joker_sale_complete(s,pending))
        later=deepcopy(s);later['state']['jokers']=[j for j in game['jokers'] if j['id']!=identity]
        later['state']['money']=3
        self.assertFalse(_joker_sale_complete(later,pending))
        later['state']['blind']['disabled']=True
        self.assertFalse(_joker_sale_complete(later,pending))
        for c in later['state']['hand']:c['debuffed']=False
        self.assertTrue(_joker_sale_complete(later,pending))
        later['session_id']='other'
        with self.assertRaisesRegex(InvalidState,'session/run'):_joker_sale_complete(later,pending)

    def test_orchestrator_never_requests_a_second_sale_during_queued_disable(self):
        first=json.loads((FIXTURES/'leaf-final.json').read_text());first['state']['busy']=False
        removed=deepcopy(first);removed['action_revision']+=1
        removed['state']['jokers']=[j for j in first['state']['jokers'] if j['id']!='jokers:14042']
        removed['state']['money']=3
        ready=deepcopy(removed);ready['action_revision']+=1;ready['state']['blind']['disabled']=True
        for c in ready['state']['hand']:c['debuffed']=False
        client=Mock();client.health.return_value={'server':{'status':'running'},'balatro':{'connection':'connected','session_match':True}}
        client.state.side_effect=[first,removed,ready]
        client.decision.side_effect=[{'action_revision':first['action_revision'],'decision':{'bridge_action':{'type':'sell_item','id':'jokers:14042'}}},
                                    {'action_revision':ready['action_revision'],'decision':{'bridge_action':{'type':'play_cards','cards':['hand:6507']}}}]
        client.dispatch.return_value={'message':'accepted'}
        with TemporaryDirectory() as directory:
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(directory)/'eye.json',auto_buy=False,
                shop_advice=False,stop_at_shop=False,observe=False,performance_history=None,poll_interval=.001,max_actions=0,max_plays=1)
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):_run_bridge(args,{}, {},Mock())
        self.assertEqual([c.args[0]['type'] for c in client.dispatch.call_args_list],['sell_item','play_cards'])
        self.assertEqual(client.decision.call_count,2)


if __name__=='__main__':unittest.main()
