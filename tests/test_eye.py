"""Native Eye legality and temporary orchestrator history regressions."""
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import derrisor as d
from pairplay import eye
from pairplay.__main__ import _run_bridge
from pairplay.balatrobot import InvalidState

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = Path(os.environ.get("DERISOR_BRIDGE_PROJECT", ROOT.parent.parent / "capangas/derisor-bridge"))


def snapshot():
    return json.loads((ROOT / "tests/fixtures/eye-api.json").read_text())


class EyeNativeTests(unittest.TestCase):
    def test_exact_hand_restriction_leaves_other_contains_pair_types_legal(self):
        cards = [d.Card("a",14,11,0), d.Card("b",14,11,1),
                 d.Card("c",2,2,2), d.Card("d",2,2,3)]
        state = d.GameState(1000, cards, forbidden_hands=["PAIR"])
        with self.assertRaises(d.Error):
            d.evaluate(state, [0,1])
        self.assertEqual(d.evaluate(state, [0,1,2,3])["evaluation"]["hand"], "Two Pair")
        self.assertEqual(d.decide_blind(state)["evaluation"]["hand"], "Two Pair")
        blocked_two = replace(state, forbidden_hands=["TWO_PAIR"])
        self.assertEqual(d.evaluate(blocked_two, [0,1])["evaluation"]["hand"], "Pair")

    def test_royal_flush_and_straight_flush_share_the_eye_category(self):
        for ranks, forbidden in ((range(10,15), "STRAIGHT_FLUSH"), (range(2,7), "ROYAL_FLUSH")):
            state = d.GameState(1000, [d.Card(str(r),r,min(r,10),0) for r in ranks],
                                forbidden_hands=[forbidden])
            with self.subTest(forbidden=forbidden), self.assertRaises(d.Error):
                d.evaluate(state, list(range(5)))

    def test_preparations_cannot_produce_a_forbidden_hand(self):
        state = d.GameState(1000, [d.Card("a",14,11,0), d.Card("b",2,2,1)],
                            items=[d.Item("death", effect="ITEM_DEATH")], forbidden_hands=["PAIR"])
        with self.assertRaises(d.Error):
            d.evaluate(state, [0,1], item=0, lucky_first=0, lucky_second=1)

    def test_no_legal_current_action_fails_and_empty_constraint_preserves_baseline(self):
        base = d.GameState(100, [d.Card("a",14,11,0)])
        self.assertEqual(d.evaluate(base,[0])["evaluation"]["expected_score"],16)
        with self.assertRaises(d.Error):
            d.decide_blind(replace(base, forbidden_hands=["HIGH_CARD"]))
        with self.assertRaises(ValueError):
            d.decide_blind(replace(base, forbidden_hands=["POKER_TYPE_COUNT"]))


class EyeHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "history.json"
        self.history = eye.EyeHistory(self.path, "http://127.0.0.1:8765")
        self.snap = snapshot()

    def test_acknowledged_play_is_committed_after_counter_advances_and_survives_restart(self):
        self.assertTrue(self.history.observe(self.snap))
        self.history.prepare({"evaluation":{"hand":"Pair"}})
        self.history.acknowledge()
        self.assertFalse(self.history.observe(self.snap))
        self.assertEqual(self.history.hands, [])
        after = deepcopy(self.snap)
        after["state"]["hands_played"] = 1
        after["state"]["hand_score"]["name"] = "Pair"
        resumed = eye.EyeHistory(self.path, "http://127.0.0.1:8765")
        self.assertTrue(resumed.observe(after))
        self.assertEqual(resumed.hands, ["Pair"])
        with self.assertRaisesRegex(InvalidState, "previously"):
            resumed.prepare({"evaluation":{"hand":"Pair"}})
        next_blind = deepcopy(self.snap)
        next_blind["state"]["ante"] += 1
        self.assertTrue(resumed.observe(next_blind))
        self.assertEqual(resumed.hands, [])

    def test_missing_history_manual_play_and_unacknowledged_play_are_not_guessed(self):
        missing = deepcopy(self.snap)
        missing["state"]["hands_played"] = 1
        with self.assertRaisesRegex(InvalidState, "missing"):
            self.history.observe(missing)
        self.history.observe(self.snap)
        with self.assertRaisesRegex(InvalidState, "outside"):
            self.history.observe(missing)
        self.history.prepare({"evaluation":{"hand":"Pair"}})
        with self.assertRaisesRegex(InvalidState, "acknowledgement"):
            self.history.observe(missing)
        self.history.cancel_rejected()
        self.assertEqual(self.history.hands, [])

    def test_boss_reward_ante_change_confirms_the_last_play_in_the_original_scope(self):
        self.history.observe(self.snap)
        self.history.prepare({"evaluation":{"hand":"Two Pair"}})
        self.history.acknowledge()
        after = deepcopy(self.snap)
        after["state"]["hands_played"] = 1
        self.history.observe(after)
        self.history.prepare({"evaluation":{"hand":"Full House"}})
        self.history.acknowledge()
        after["state"].update(ante=4,phase="ROUND_EVAL",hands_played=2)
        after["state"]["blind"]["name"] = ""
        resumed = eye.EyeHistory(self.path,"http://127.0.0.1:8765")
        self.assertTrue(resumed.observe(after))
        self.assertEqual(resumed.hands,["Two Pair","Full House"])
        self.assertEqual(resumed.data["context"][2],3)
        self.assertIsNone(resumed.data["pending"])


@unittest.skipUnless((BRIDGE / "engine_adapter.py").is_file(), "existing Bridge converter unavailable")
class EyeOrchestratorTests(unittest.TestCase):
    def setUp(self):
        EyeHistoryTests.setUp(self)
        patcher = patch.dict(os.environ, {"DERISOR_BRIDGE_PROJECT": str(BRIDGE)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_restart_at_busy_reward_finalizes_without_any_new_action(self):
        self.history.observe(self.snap)
        self.history.prepare({"evaluation":{"hand":"Two Pair"}})
        self.history.acknowledge()
        after=deepcopy(self.snap)
        after["state"]["hands_played"]=1
        self.history.observe(after)
        self.history.prepare({"evaluation":{"hand":"Full House"}})
        self.history.acknowledge()
        after["state"].update(ante=4,phase="ROUND_EVAL",hands_played=2,busy=True)
        after["state"]["blind"]["name"]=""
        client=Mock()
        client.health.return_value={"server":{"status":"running"},
            "balatro":{"connection":"connected","session_match":True}}
        client.state.return_value=after
        args=SimpleNamespace(endpoint="http://127.0.0.1:8765",hand_history=self.path,
            stop_at_shop=True,observe=True,poll_interval=.01,max_plays=0,max_actions=0)
        with patch("pairplay.__main__.DerisorBridgeClient",return_value=client):
            _run_bridge(args,{}, {"fewest_cards":False,"allow_discard":True},Mock())
        data=json.loads(self.path.read_text())
        self.assertEqual(data["hands"],["Two Pair","Full House"])
        self.assertIsNone(data["pending"])
        client.dispatch.assert_not_called()
        client.decision.assert_not_called()

    def test_live_fixture_uses_c_constraints_without_changing_the_public_snapshot(self):
        self.history.observe(self.snap)
        before = deepcopy(self.snap)
        game,_,_=eye.decide(self.snap,self.history)
        self.assertTrue(game.forbid_repeat_hand_types)
        policy = {"fewest_cards":False,"allow_discard":False}
        first = eye.decision(self.snap,self.history,policy)["decision"]
        self.assertEqual(first["evaluation"]["hand"],"Two Pair")
        self.history.prepare(first)
        self.history.acknowledge()
        self.snap["state"]["hands_played"] = 1
        self.history.observe(self.snap)
        next_play = eye.decision(self.snap,self.history,policy)["decision"]
        self.assertEqual(next_play["evaluation"]["hand"],"Pair")
        self.assertEqual(next_play["orchestrator_rules"]["played_hand_types"],["Two Pair"])
        self.snap["state"]["hands_played"] = 0
        self.assertEqual(self.snap,before)

    def test_bounded_live_run_persists_pending_before_exit_and_resumes_without_decision_rpc(self):
        args = SimpleNamespace(endpoint="http://127.0.0.1:8765", hand_history=self.path,
                               stop_at_shop=True,observe=False,poll_interval=.01,max_plays=1,max_actions=0)
        policy = {"fewest_cards":False,"allow_discard":False}
        client = Mock()
        client.health.return_value = {"server":{"status":"running"},
            "balatro":{"connection":"connected","session_match":True}}
        client.state.return_value = self.snap
        client.dispatch.return_value = {"action":{"type":"play_cards"},"message":"accepted"}
        with patch("pairplay.__main__.DerisorBridgeClient",return_value=client):
            _run_bridge(args,{},policy,Mock())
        data=json.loads(self.path.read_text())
        self.assertTrue(data["pending"]["acknowledged"])
        self.assertEqual(data["hands"],[])
        client.state.return_value=deepcopy(self.snap)
        client.state.return_value["state"]["hands_played"]=1
        args.observe=True
        with patch("pairplay.__main__.DerisorBridgeClient",return_value=client):
            _run_bridge(args,{},policy,Mock())
        self.assertEqual(json.loads(self.path.read_text())["hands"],["Two Pair"])
        client.decision.assert_not_called()
        self.assertEqual(client.dispatch.call_count,1)
