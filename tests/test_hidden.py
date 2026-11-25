"""Hidden identities are hypotheses; actions stay fixed before aggregation."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json,unittest
from unittest.mock import Mock,patch
import derrisor as d


def back(i):return d.Card('back'+str(i),0,0)
def actual(rank,suit=0,**kw):return d.Card(str(rank)+'-'+str(suit),rank,11 if rank==14 else min(10,rank),suit,**kw)
def identity(rank,suit=0,**kw):return d.PublicIdentity(actual(rank,suit,**kw))

class NativeHiddenTests(unittest.TestCase):
    def test_fixed_action_prevents_clairvoyant_world_local_selection(self):
        state=d.GameState(16,[back(0),back(1)],required_play_count=1,
            belief=d.HiddenBelief([identity(14),identity(2,1)]))
        before=deepcopy(state);r=d.decide_hidden(state)
        self.assertEqual(r['evaluation']['win_probability'],.5)
        self.assertEqual(r['evaluation']['expected_awarded_score'],11.5)
        self.assertEqual(len(r['action']['targets']),1)
        self.assertEqual(r['uncertainty']['outcomes'],2)
        self.assertTrue(r['uncertainty']['exact_over_public_model'])
        self.assertEqual(state,before)

    def test_joint_identities_are_drawn_without_replacement(self):
        state=d.GameState(100,[back(0),back(1)],required_play_count=2,
            belief=d.HiddenBelief([d.PublicIdentity(actual(14),2),identity(2,1)]))
        r=d.decide_hidden(state)
        self.assertAlmostEqual(r['uncertainty']['hand_probabilities']['Pair'],1/3)
        self.assertEqual(r['uncertainty']['outcomes'],6)
        self.assertEqual(r['evaluation']['hand'],'Unresolved')

    def test_sorting_duplicate_ranks_does_not_overweight_tied_multisets(self):
        state=d.GameState(100,[back(0),back(1)],required_play_count=2,
            belief=d.HiddenBelief([d.PublicIdentity(actual(14),2),identity(2,1)],sort_mode='rank'))
        exact=d.decide_hidden(state)
        self.assertAlmostEqual(exact['uncertainty']['hand_probabilities']['Pair'],1/3)
        state.belief.exact_limit=1;state.belief.samples=512
        sampled=d.decide_hidden(state)
        self.assertLess(abs(sampled['uncertainty']['hand_probabilities']['Pair']-1/3),.08)

    def test_visible_tie_interleaving_is_marginalized_consistently(self):
        known=replace(actual(14),id='known-ace')
        state=d.GameState(100,[known,back(0)],required_play_count=2,
            belief=d.HiddenBelief([identity(14),identity(2,1)],sort_mode='rank'))
        exact=d.decide_hidden(state)
        self.assertAlmostEqual(exact['uncertainty']['slots'][0]['rank_probabilities']['14'],1/3)
        state.belief.exact_limit=1;state.belief.samples=512
        sampled=d.decide_hidden(state)
        self.assertLess(abs(sampled['uncertainty']['slots'][0]['rank_probabilities']['14']-1/3),.08)

    def test_rank_sort_conditions_on_visible_anchors(self):
        state=d.GameState(50,[actual(13),back(0),actual(12)],required_play_count=3,
            belief=d.HiddenBelief([identity(13,1),identity(10,2)],sort_mode='rank'))
        r=d.decide_hidden(state)
        self.assertEqual(r['uncertainty']['outcomes'],1)
        self.assertEqual(r['uncertainty']['slots'][0]['rank_probabilities'],{'13':1})
        self.assertEqual(r['evaluation']['expected_awarded_score'],60)

    def test_suit_sort_uses_the_games_suit_order(self):
        state=d.GameState(1,[actual(13,3),back(0),actual(14,1)],
            belief=d.HiddenBelief([identity(12,0),identity(2,2)],sort_mode='suit'))
        r=d.decide_hidden(state)
        self.assertEqual(r['uncertainty']['slots'][0]['suit_probabilities'],{'0':1})

    def test_mark_faces_exclude_ace_and_stone_without_pareidolia(self):
        stone=d.PublicIdentity(d.Card('stone',2,0,255,enchant='ENCHANT_STONE'),1,13,3)
        state=d.GameState(1,[back(0)],belief=d.HiddenBelief([identity(14),identity(12),stone],face_only=True))
        r=d.decide_hidden(state)
        self.assertEqual(r['uncertainty']['outcomes'],1)
        self.assertEqual(r['uncertainty']['slots'][0]['rank_probabilities'],{'12':1})

    def test_monte_carlo_extrema_are_not_guaranteed_bounds(self):
        pool=[identity(rank,suit) for rank in range(2,15) for suit in range(4)]
        state=d.GameState(1,[back(i) for i in range(8)],
            deck=[d.Card('deck'+str(i),0,0) for i in range(44)],
            belief=d.HiddenBelief(pool,sort_mode='rank',samples=64))
        r=d.decide_hidden(state,fewest_cards=True);u=r['uncertainty']
        self.assertFalse(u['exact_over_public_model']);self.assertEqual(u['outcomes'],64)
        self.assertIsNone(r['evaluation']['maximum_score'])
        self.assertEqual(r['evaluation']['minimum_score'],0)
        self.assertLess(r['evaluation']['win_probability'],1)
        self.assertEqual(u['win_probability_estimate'],1)
        self.assertGreater(u['simultaneous_probability_error_95'],0)
        self.assertGreater(u['slots'][0]['rank_probabilities'].get('14',0),u['slots'][-1]['rank_probabilities'].get('14',0))

    def test_budget_exhaustion_does_not_return_a_partial_optimum(self):
        state=d.GameState(16,[back(0)],belief=d.HiddenBelief([identity(14),identity(2)],max_evaluations=1))
        with self.assertRaisesRegex(d.Error,'budget'):d.decide_hidden(state)

    def test_contradictory_order_and_missing_cards_fail_controlled(self):
        state=d.GameState(1,[actual(2),back(0)],belief=d.HiddenBelief([identity(14)],sort_mode='rank'))
        with self.assertRaisesRegex(d.Error,'contradictory'):d.decide_hidden(state)
        state.cards_in_hand=[back(0),back(1)]
        with self.assertRaises(d.Error):d.decide_hidden(state)

    def test_unobserved_target_preparations_are_not_assumed_known(self):
        state=d.GameState(100,[back(0)],items=[d.Item('glass',effect='ITEM_GLASS')],
            belief=d.HiddenBelief([identity(14),identity(2)]))
        self.assertEqual(d.decide_hidden(state)['action']['type'],'PLAY_CARDS')

class HiddenHistoryTests(unittest.TestCase):
    def test_actual_hand_type_replaces_an_uncertain_forecast_label(self):
        from Buyer.history import HistoryObserver
        with TemporaryDirectory() as folder:
            observer=HistoryObserver(Path(folder)/'history.json')
            s={'session_id':'s','action_revision':1,'state':{'phase':'SELECTING_HAND','busy':False,'ante':1,
                'hands_played':0,'blind':{'name':'The House','score':0}}}
            observer.observe(s);observer.prepare(s,{'evaluation':{'hand':'Unresolved'},'uncertainty':{'outcomes':128}});observer.acknowledge()
            s['state'].update(hands_played=1,last_hand_played='Pair');s['state']['blind']['score']=100
            observer.observe(s)
            event=next(r for r in observer.history.events if r['kind']=='hand')
            self.assertEqual(event['hand_type'],'Pair');self.assertEqual(event['score'],100)

class HiddenOrderingTests(unittest.TestCase):
    def test_native_sort_is_confirmed_before_the_c_decision(self):
        from pairplay.__main__ import _run_bridge
        from tests.test_shopping import snapshot
        s=snapshot();s['state'].update(phase='SELECTING_HAND',hand=[{'id':'a','face_down':True},{'id':'b','face_down':True}],
            visibility={'schema_version':1,'ordering':{'verified':False}})
        s['actions_available']=[{'type':'sort_hand'}]
        ordered=deepcopy(s);ordered['action_revision']=2
        ordered['state']['visibility']['ordering']={'verified':True,'mode':'suit','ids':['a','b']}
        client=Mock();client.health.return_value={'server':{'status':'running'},'balatro':{'connection':'connected','session_match':True}}
        client.state.side_effect=[s,s,ordered]
        client.dispatch.return_value={'message':'accepted'}
        client.decision.return_value={'action_revision':2,'decision':{'evaluation':{'hand':'Unresolved'},
            'uncertainty':{},'bridge_action':{'type':'play_cards','cards':['a']}}}
        with TemporaryDirectory() as folder:
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(folder)/'eye.json',
                stop_at_shop=False,observe=False,poll_interval=.001,max_actions=0,max_plays=1,
                hidden_sort='suit',performance_history=None)
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):
                _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},Mock())
        self.assertEqual([c.args[0]['type'] for c in client.dispatch.call_args_list],['sort_hand','play_cards'])
        self.assertEqual(client.dispatch.call_args_list[0].args[0]['mode'],'suit')
        client.decision.assert_called_once()

if __name__=='__main__':unittest.main()
