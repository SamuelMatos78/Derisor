"""Regression controls from the reported loss; not claims of optimal strategy."""
from contextlib import redirect_stdout
from dataclasses import replace
from math import comb
from pathlib import Path
from tempfile import TemporaryDirectory
import io,json,os,sys,unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock,patch

import derrisor as d
from Buyer.evaluate import simulate
from Buyer.history import HistoryObserver
from Buyer.model import normalize
from pairplay.__main__ import EventLog


def card(rank,suit=0):return d.Card(str(rank)+'-'+str(suit),rank,11 if rank==14 else min(rank,10),suit)


class DiscardQualityTests(unittest.TestCase):
    def test_real_public_big_blind_does_not_spend_high_card_with_four_discards(self):
        bridge=Path(os.environ.get('DERISOR_BRIDGE_PROJECT','/home/samuel/Área de trabalho/capangas/derisor-bridge'))
        sys.path.insert(0,str(bridge))
        from engine_adapter import _make_state
        root=Path(__file__).resolve().parents[1]
        snapshot=json.loads((root/'tests/fixtures/big-blind-discard-api.json').read_text())
        _,state,_,_=_make_state(snapshot,root)
        result=d.decide_blind(state)
        self.assertEqual(result['evaluation']['expected_awarded_score'],16)
        self.assertEqual(result['action']['type'],'DISCARD_CARDS')
        draws=len(result['action']['targets'])
        self.assertAlmostEqual(result['discard_rank_completion_probability'],1-comb(len(state.deck)-sum(c.level==14 for c in state.deck),draws)/comb(len(state.deck),draws))
        self.assertGreater(result['discard_rank_completion_probability_remaining'],result['discard_rank_completion_probability'])
        self.assertNotIn(state.cards_in_hand[0].id,[r['id'] for r in result['action']['targets']])

    def test_two_pair_at_reported_pace_uses_remaining_charges(self):
        hand=[card(14),card(13,1),card(11),card(11,1),card(3,2),card(3,3),card(2)]
        deck=[card(11,2),card(11,3),card(3),card(3,1)]+[replace(card(4,i%4),id='deck'+str(i)) for i in range(41)]
        state=d.GameState(600,hand,hands=4,discard=4,deck=deck,
                          jockers=[d.Jocker('flat',effect='JOCKER_FLAT_CHIPS',amount=10)])
        result=d.decide_blind(state)
        self.assertEqual(result['evaluation']['expected_awarded_score'],112)
        self.assertEqual(result['action']['type'],'DISCARD_CARDS')
        draws=len(result['action']['targets'])
        self.assertAlmostEqual(result['discard_rank_completion_probability'],1-comb(41,draws)/comb(45,draws))
        self.assertAlmostEqual(result['discard_rank_completion_probability_remaining'],1-comb(41,draws*4)/comb(45,draws*4))

    def test_final_hand_certain_loss_uses_even_one_low_probability_discard(self):
        hand=[card(14),card(13,1),card(12,2),card(6),card(6,1),card(4,2),card(3,3)]
        deck=[card(6,2),card(6,3)]+[replace(card(2,i%4),id='deck'+str(i)) for i in range(29)]
        state=d.GameState(364,hand,hands=1,discard=1,deck=deck,
                          jockers=[d.Jocker('flat',effect='JOCKER_FLAT_CHIPS',amount=10)])
        result=d.decide_blind(state)
        self.assertEqual(result['evaluation']['expected_awarded_score'],64)
        self.assertEqual(result['evaluation']['win_probability'],0)
        self.assertLess(result['discard_rank_completion_probability'],.5)
        self.assertEqual(result['action']['type'],'DISCARD_CARDS')
        self.assertEqual(result['decision_context']['discard_reason'],'last_hand_guaranteed_loss_without_discard')
        self.assertEqual(d.decide_blind(state,allow_discard=False)['action']['type'],'PLAY_CARDS')
        self.assertEqual(d.decide_blind(replace(state,discard=0))['action']['type'],'PLAY_CARDS')

    def test_winning_current_play_still_conserves_discards(self):
        state=d.GameState(30,[card(14),card(14,1),card(3)],hands=1,discard=4,deck=[card(2)])
        self.assertEqual(d.decide_blind(state)['action']['type'],'PLAY_CARDS')


class BlindIntroTests(unittest.TestCase):
    def test_transient_block_waits_before_asking_c_to_play_five_cards(self):
        from pairplay.__main__ import _run_bridge
        from tests.test_shopping import snapshot
        raw=snapshot();raw['state'].update(phase='SELECTING_HAND')
        raw['state']['blind'].update(name='The Psychic',block_play=True)
        ready=deepcopy(raw);ready['state']['blind']['block_play']=False
        client=Mock();client.health.return_value={'server':{'status':'running'},
            'balatro':{'connection':'connected','session_match':True}}
        client.state.side_effect=[raw,ready]
        client.decision.return_value={'action_revision':1,'decision':{'evaluation':{'hand':'Pair'},
            'bridge_action':{'type':'play_cards','cards':['a','b','c','d','e']}}}
        client.dispatch.return_value={'message':'accepted'}
        with TemporaryDirectory() as directory:
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(directory)/'eye.json',
                stop_at_shop=False,observe=False,poll_interval=.001,max_actions=0,max_plays=1)
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client),patch('pairplay.__main__.time.sleep') as wait:
                _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},Mock())
        wait.assert_called_once();client.decision.assert_called_once()
        self.assertEqual(len(client.dispatch.call_args.args[0]['cards']),5)


class ForecastAndTraceTests(unittest.TestCase):
    def test_no_growth_or_rental_charges_in_rounds_after_game_over(self):
        state={'money':25,'full_deck':[card(14)],'jokers':[{'id':'egg','name':'Egg','sell_value':2,'rental':True}],
               'hands_left':1,'discards_left':0,'hand_limit':1,'target_score':10000}
        result=simulate(normalize(state),0,[10000,10000,10000])
        self.assertEqual(len(result['rounds']),1)
        self.assertEqual(result['terminal_cash'],22) # rental applies once even on a loss
        self.assertEqual(result['terminal_wealth'],27) # Egg grows once, never three times

    def test_game_over_busy_still_records_last_real_hand(self):
        with TemporaryDirectory() as directory:
            observer=HistoryObserver(Path(directory)/'history.json')
            snap={'session_id':'s','action_revision':1,'state':{'phase':'SELECTING_HAND','busy':False,
                'ante':1,'hands_played':3,'blind':{'name':'The Manacle','score':236}}}
            observer.observe(snap);observer.prepare(snap,{'evaluation':{'hand':'Pair'}});observer.acknowledge()
            snap['state'].update(phase='GAME_OVER',busy=True,hands_played=4);snap['state']['blind']['score']=300
            observer.observe(snap)
            self.assertEqual([r['score'] for r in observer.history.events if r['kind']=='hand'],[64])
            self.assertIsNone(observer.pending)

    def test_counter_advancing_during_animation_is_not_a_zero_score_sample(self):
        with TemporaryDirectory() as directory:
            observer=HistoryObserver(Path(directory)/'history.json')
            snap={'session_id':'s','action_revision':1,'state':{'phase':'SELECTING_HAND','busy':False,
                'ante':1,'hands_played':0,'blind':{'name':'Big Blind','score':0}}}
            observer.observe(snap);observer.prepare(snap,{'evaluation':{'hand':'Flush'}});observer.acknowledge()
            snap['state'].update(phase='HAND_PLAYED',hands_played=1)
            observer.observe(snap)
            self.assertFalse(any(e['kind']=='hand' for e in observer.history.events))
            snap['state']['phase']='SELECTING_HAND';snap['state']['blind']['score']=228
            observer.observe(snap)
            self.assertEqual([e['score'] for e in observer.history.events if e['kind']=='hand'],[228])

    def test_record_keeps_full_public_inputs_and_reports_while_stdout_is_compact(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'events.jsonl';stdout=io.StringIO()
            log=EventLog(path)
            with redirect_stdout(stdout):
                log.snapshot({'state':{'hand':[{'rank_id':14}]}})
                log.event('buyer_decision',report={'status':'evaluated','recommended':'save','buylist':[],
                    'generation':{'individual':{'a_very_long_item_name':.1}}})
            log.close()
            events=[json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(events[0]['kind'],'snapshot')
            self.assertIn('generation',events[1]['report'])
            self.assertNotIn('a_very_long_item_name',stdout.getvalue())
            self.assertIn('recommended',stdout.getvalue())


if __name__=='__main__':unittest.main()
