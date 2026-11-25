"""A manual choice survives capture, review, and an idempotent profile publication."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bridge.learning import Journal, report_choices
from Buyer import profiles


class LearningReviewTests(unittest.TestCase):
    def test_effect_hypothesis_requires_observed_counter_and_a_viable_alternative(self):
        profile = profiles.snapshot()
        profile["graph_edits"] = {"edges": []}
        before = {"state": {"phase": "SPECTRAL_PACK", "ante": 2, "money": 5,
                            "pack": {"cards": [{"id": "grim", "name": "Grim", "set": "Spectral"},
                                               {"id": "cryptid", "name": "Cryptid", "set": "Spectral"}]},
                            "jokers": [{"id": "holo", "name": "Hologram",
                                        "visible_properties": {"x_mult": 1}}],
                            "shop_analysis": {"full_deck": [{"count": 52}]}},
                  "learning_checked": {"choose_pack_item": ["grim", "cryptid"]},
                  "actions_available": [
                      {"type": "choose_pack_item", "parameters": {"id": {"item_ids": ["grim", "cryptid"]}}},
                      {"type": "skip_pack"}]}
        after = deepcopy(before)
        after["state"]["jokers"][0]["visible_properties"]["x_mult"] = 1.5
        after["state"]["shop_analysis"]["full_deck"][0]["count"] = 54
        events = [{"kind": "start", "sequence": 1},
                  {"kind": "choice", "snapshot": before, "sequence": 2, "source": "human",
                   "action": {"type": "choose_pack_item", "id": "grim"}},
                  {"kind": "result", "choice": 2, "sequence": 3,
                   "snapshot": after, "status": "confirmed"}]
        with patch("bridge.learning.recommendations", return_value={}):
            suggestions = report_choices(events, profile)["suggestions"]
            self.assertTrue(any(row["source"] == "Grim" and not row["hypothesis"] for row in suggestions))
            self.assertTrue(any(row["source"] == "Cryptid" and row["hypothesis"] for row in suggestions))
            after["state"]["jokers"][0]["visible_properties"]["x_mult"] = 1.25
            self.assertFalse(report_choices(events, profile)["suggestions"])
            before["learning_checked"]["choose_pack_item"] = []
            self.assertFalse(report_choices(events, profile)["suggestions"])

    def test_purchase_review_uses_legal_options_and_publishes_once(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for section in profiles.SECTIONS:
                (root / f"{section}.json").write_bytes((profiles.DATA / f"{section}.json").read_bytes())
            profile = profiles.snapshot(data=root)
            journal = Journal(root)
            self.addCleanup(journal.worker.shutdown)
            identity = "aabb-1-1"
            card = {"id": "j1", "name": "Joker", "cost": 4, "set": "Joker"}
            expensive = {"id": "j2", "name": "Hologram", "cost": 10, "set": "Joker"}
            snapshot = {"state": {"phase": "SHOP", "money": 7, "ante": 2,
                                  "shop": {"jokers": [card, expensive]}, "jokers": []},
                        "actions_available": [{"type": "buy_item", "parameters": {"id": {"item_ids": ["j1"]}}},
                                              {"type": "cash_out"}]}
            after = deepcopy(snapshot)
            after["state"]["money"] = 3
            events = [
                {"kind": "start", "snapshot": snapshot, "partial": False},
                {"kind": "choice", "snapshot": snapshot, "source": "human", "action": {"type": "buy_item", "id": "j1"}},
                {"kind": "result", "choice": 2, "snapshot": after, "status": "confirmed"},
                {"kind": "finish", "outcome": "win"},
            ]
            for seq, event in enumerate(events, 1):
                (journal.inbox / f"{identity}-{seq}.json").write_text(json.dumps(
                    {**event, "run_id": identity, "sequence": seq}))
            journal.ingest()
            self.assertEqual(journal.runs()[0]["outcome"], "win")
            self.assertEqual(len(journal.events(identity, after=2)), 2)
            with (patch.object(profiles, "snapshot", side_effect=lambda name: original_snapshot(name, data=root)),
                  patch("bridge.learning.recommendations", return_value={"recommended": "save"})):
                analysis = journal.analyze(identity, profile["name"])
                journal.worker.shutdown()
            report = journal.analysis(analysis["id"])
            self.assertEqual(report["status"], "ready")
            self.assertFalse(report["items"][1]["viable_at_least_once"])
            self.assertEqual(report["suggestions"][0]["item"], "Joker")
            selection = {"profile": profile["name"], "expected_revision": 1,
                         "suggestions": [{"id": report["suggestions"][0]["id"]}]}
            with (patch.object(profiles, "snapshot", side_effect=lambda name: original_snapshot(name, data=root)),
                  patch.object(profiles, "store", side_effect=lambda data=root: original_store(data)),
                  patch.object(profiles, "publish", side_effect=lambda *args, **kwargs: original_publish(*args, data=root, **kwargs))):
                first = journal.incorporate(analysis["id"], selection, "receipt")
                again = journal.incorporate(analysis["id"], selection, "receipt")
            self.assertEqual(first, again)
            saved = original_snapshot(data=root)
            self.assertEqual(saved["revision"], 2)
            self.assertEqual(saved["policies"]["rules"][-1]["item"], "Joker")
            original_publish(saved["name"], 2, restore=1, data=root)
            self.assertEqual(original_snapshot(data=root)["policies"]["rules"], profile["policies"]["rules"])


original_snapshot = profiles.snapshot
original_store = profiles.store
original_publish = profiles.publish


class ManualCallbackTests(unittest.TestCase):
    def test_manual_callback_records_before_and_after_without_dispatch(self):
        import shutil
        import subprocess
        lua = shutil.which("lua")
        if lua is None:
            self.skipTest("Lua interpreter not installed")
        source = (Path(__file__).resolve().parents[1] / "bridge.lua").read_text()
        source = source.replace("\nreturn Bridge\n", """
Bridge.test_hooks = install_capture_hooks
Bridge.test_publish = publish
Bridge.test_capture = capture
return Bridge
""")
        program = "local bridge = (function()\n" + source + "\nend)()\n" + r"""
local events = {}
bridge.learning_channel = {
    getCount = function() return 0 end,
    push = function(_, event) events[#events + 1] = event end
}
bridge.session_id = 'aabb'
bridge.test_capture.enabled = true
local offer = {sort_id=8, cost=4, ability={name='Joker',set='Joker'}, config={center={key='j_joker'}}}
G = {STATE=1,STATES={SHOP=1, MENU=2},STAGE=1,STAGES={RUN=1,MENU=2},FUNCS={},
    GAME={dollars=12, round_resets={ante=1}, current_round={}, hands={}, modifiers={}},
    jokers={cards={},config={card_limit=5}}, shop_jokers={cards={offer}}, playing_cards={}}
offer.area=G.shop_jokers
G.FUNCS.can_buy = function(e) e.config.button='buy_from_shop' end
G.FUNCS.buy_from_shop = function(e)
    assert(e.config.ref_table==offer)
    G.GAME.dollars=8
    G.shop_jokers.cards={}
    G.jokers.cards={offer}
    return nil, 'preserved'
end
bridge.test_hooks()
bridge.test_publish()
local a,b=G.FUNCS.buy_from_shop({config={ref_table=offer}})
assert(a==nil and b=='preserved')
bridge.test_publish()
G.STAGE,G.STATE=2,2
bridge.test_publish()
for _, record in ipairs(events) do print((record:gsub('^[^\n]*\n',''))) end
"""
        run = subprocess.run([lua, "-"], input=program, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        events = [json.loads(line) for line in run.stdout.splitlines()]
        choice = next(row for row in events if row["kind"] == "choice")
        result = next(row for row in events if row["kind"] == "result")
        self.assertEqual(choice["source"], "human")
        self.assertEqual(choice["action"], {"type": "buy_item", "id": "jokers:8"})
        self.assertEqual(choice["snapshot"]["state"]["money"], 12)
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["snapshot"]["state"]["money"], 8)
        self.assertEqual(events[-1]["outcome"], "left_run")
