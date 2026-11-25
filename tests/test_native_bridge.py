"""Regression of 141-debug's stale remote scorer, including live-loop routing."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import derrisor as d
from pairplay import native_bridge as native
from pairplay.balatrobot import InvalidState
from pairplay.catalog import state_from_dict
from pairplay.derisor_bridge import DerisorBridgeClient
from pairplay.__main__ import _run_bridge

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/flint-141-discard.json").read_text())
POLICY = dict(fewest_cards=False, allow_discard=True)
BRIDGE = Path(os.environ.get("DERISOR_BRIDGE_PROJECT",
                                         ROOT / "bridge"))


class FlintNativeRegression(unittest.TestCase):
    def test_all_four_fatal_flint_plays_have_a_statistical_discard(self):
        for row in CASES:
            with self.subTest(line=row['source_line']):
                state=state_from_dict(row['native_state']);before=deepcopy(state)
                self.assertTrue(state.halve_hand_base)
                self.assertEqual(state.discard,4)
                result=d.decide_blind(state);context=result['decision_context']
                self.assertEqual(row['previous']['decision_context']['discard_reason'],
                                 'redraw_held_order_not_observed')
                self.assertEqual(result['action']['type'],'DISCARD_CARDS')
                self.assertTrue(context['redraw_bound_available'])
                self.assertLess(context['discard_model_residual_score'],context['play_model_residual_score'])
                self.assertEqual(result['evaluation']['expected_awarded_score'],
                                 row['previous']['evaluation']['expected_awarded_score'])
                self.assertEqual(state,before)

    def test_a_pre_correction_loaded_library_is_rejected(self):
        native.runtime.cache_clear()
        try:
            with patch.object(d,'_lib',return_value=Mock(spec=['_name'])):
                with self.assertRaisesRegex(InvalidState,'predates the discard correction'):
                    native.runtime()
        finally:native.runtime.cache_clear()

    def test_missing_converter_fails_without_remote_fallback(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(InvalidState,'engine_adapter.py'):
                native._converter(Path(directory)/'engine_adapter.py')


@unittest.skipUnless((BRIDGE/'engine_adapter.py').is_file(),'installed public Bridge converter unavailable')
class LocalBridgeRegression(unittest.TestCase):
    def setUp(self):
        self.snapshot=deepcopy(CASES[-1]['public_snapshot'])
        self.client=DerisorBridgeClient()

    def test_real_snapshot_bypasses_old_remote_decision_and_records_loaded_c(self):
        before=deepcopy(self.snapshot)
        with patch.object(self.client,'_request') as request:
            result=self.client.decision(POLICY,snapshot=self.snapshot)
        request.assert_not_called()
        self.assertEqual(result['action_revision'],self.snapshot['action_revision'])
        decision=result['decision'];self.assertEqual(decision['bridge_action']['type'],'discard_cards')
        self.assertEqual(decision['bridge_action']['cards'],[t['id'] for t in decision['action']['targets']])
        engine=decision['engine_runtime'];self.assertEqual(engine['provider'],'local_c')
        self.assertEqual(Path(engine['library']),Path(d._lib()._name).resolve())
        self.assertEqual(engine['library_sha256'],hashlib.sha256(Path(engine['library']).read_bytes()).hexdigest())
        self.assertEqual(self.snapshot,before)

    def test_explicit_no_discard_policy_is_preserved(self):
        result=self.client.decision(dict(POLICY,allow_discard=False),snapshot=self.snapshot)
        self.assertEqual(result['decision']['bridge_action']['type'],'play_cards')

    def test_revision_and_policy_errors_never_fall_back_to_remote_decisions(self):
        with patch.object(self.client,'_request') as request:
            with self.assertRaises(ValueError):
                self.client.decision(dict(POLICY,allow_discard=1),snapshot=self.snapshot)
            with self.assertRaisesRegex(InvalidState,'revision'):
                self.client.decision(POLICY,snapshot=dict(self.snapshot,action_revision=True))
        request.assert_not_called()

    def test_live_loop_dispatches_local_discard_even_when_remote_would_play(self):
        sent=[];remote=[]
        def request(method,path,payload=None,headers=None):
            if path=='/health':return 200,dict(server={'status':'running'},balatro={'connection':'connected','session_match':True})
            if path=='/state':return 200,deepcopy(self.snapshot)
            if path.startswith('/decision'):
                remote.append(path)
                return 200,dict(action_revision=self.snapshot['action_revision'],
                    decision={'bridge_action':{'type':'play_cards','cards':['hand:74759']}})
            self.assertEqual((method,path),('POST','/action'))
            self.assertEqual(payload['expected_revision'],self.snapshot['action_revision'])
            self.assertTrue(headers['Idempotency-Key'])
            sent.append(payload['action'])
            return 200,dict(status='completed',ok=True,action=payload['action'])
        log=Mock()
        with TemporaryDirectory() as directory:
            args=SimpleNamespace(endpoint=self.client.endpoint,hand_history=Path(directory)/'eye.json',
                auto_buy=False,shop_advice=False,stop_at_shop=False,observe=False,
                performance_history=None,poll_interval=.001,max_actions=1,max_plays=0)
            with patch.object(self.client,'_request',side_effect=request),patch('pairplay.__main__.DerisorBridgeClient',return_value=self.client):
                _run_bridge(args,{},POLICY,log)
        self.assertEqual(remote,[])
        self.assertEqual(len(sent),1);self.assertEqual(sent[0]['type'],'discard_cards')
        decision=next(c.kwargs for c in log.event.call_args_list if c.args[0]=='decision')
        self.assertEqual(decision['engine_runtime']['provider'],'local_c')
        self.assertNotEqual(decision['decision_context']['discard_reason'],'redraw_held_order_not_observed')
