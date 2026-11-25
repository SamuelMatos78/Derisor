"""State transport and action regressions with the real C library."""
import copy
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine_adapter import POKER_HAND_SYMBOLS, SnapshotError, _make_state, choose

ROOT = Path(os.environ.get("DERRISOR_ROOT",
    Path(__file__).resolve().parents[2])).resolve()


def snapshot():
    return {"state": {
        "phase": "SELECTING_HAND", "hands_left": 4, "discards_left": 3,
        "blind": {"name": "Small Blind", "score": 0, "target_score": 300},
        "money": 4, "deck_count": 4, "joker_limit": 5,
        "poker_hand_levels": {name: 1 for name in POKER_HAND_SYMBOLS},
        "hand": [{"id": "hand:ace", "rank_id": 14, "suit": "Hearts"},
                 {"id": "hand:two", "rank_id": 2, "suit": "Spades"}],
        "jokers": [], "consumables": [],
    }}


class IntegrationAuditTests(unittest.TestCase):
    def test_real_fortune_counter_five_to_six_matches_justice_preparation(self):
        fixture=json.loads((Path(__file__).parent/"fixtures/fortune-teller-api.json").read_text())
        before,after=fixture["before"],fixture["after"]
        _,old,_,_=_make_state(before,ROOT)
        _,new,_,_=_make_state(after,ROOT)
        self.assertEqual((old.tarot_usage,new.tarot_usage),(5,6))
        planned=choose(before,ROOT)
        # Isolate the scoring/counter transport from the discard policy.
        observed=choose(after,ROOT,allow_discard=False)
        self.assertEqual(planned["bridge_action"],{
            "type":"use_consumable","id":"consumables:353","cards":["hand:802"]})
        self.assertEqual(observed["bridge_action"]["type"],"play_cards")
        self.assertEqual(planned["evaluation"]["expected_score"],1496)
        self.assertEqual(observed["evaluation"]["expected_score"],1496)
        self.assertEqual(planned["evaluation"]["permanent_mult"],1)
        self.assertEqual(observed["evaluation"]["permanent_mult"],0)
        self.assertEqual((old.hands,old.discard),(new.hands,new.discard))

    def test_fortune_uses_verified_run_counter_not_zero_joker_mult(self):
        snap = snapshot()
        snap["state"]["hand"] = snap["state"]["hand"][:1]
        snap["state"]["tarot_usage_scope"] = "run"
        snap["state"]["jokers"] = [{"id":"fortune","name":"Fortune Teller",
                                     "visible_properties":{"mult":0,"extra":1}}]
        for total in (0,5,6):
            with self.subTest(total=total):
                snap["state"]["tarot_usage"] = total
                _, state, _, _ = _make_state(snap, ROOT)
                self.assertEqual(state.tarot_usage,total)
                result=choose(snap,ROOT,allow_discard=False)
                self.assertEqual(result["evaluation"]["expected_score"],16*(1+total))

    def test_fortune_rejects_old_scope_missing_or_invalid_counter(self):
        for patch_values in ({"tarot_usage":0}, {"tarot_usage_scope":"round","tarot_usage":5},
                             {"tarot_usage_scope":"run"}, {"tarot_usage_scope":"run","tarot_usage":True},
                             {"tarot_usage_scope":"run","tarot_usage":-1}):
            with self.subTest(patch=patch_values):
                snap=snapshot();snap["state"].update(patch_values)
                snap["state"]["jokers"]=[{"id":"fortune","name":"Fortune Teller"}]
                with self.assertRaises(SnapshotError):_make_state(snap,ROOT)

    def test_castle_accumulated_chips_are_observed_including_zero(self):
        snap = snapshot()
        snap["state"]["hand"] = snap["state"]["hand"][:1]
        snap["state"]["jokers"] = [{"id": "castle", "name": "Castle", "chips": 999,
            "visible_properties": {"extra": {"chips": 0, "chip_mod": 3}}},
            {"id": "stencil", "name": "Joker Stencil", "visible_properties": {"x_mult": 4}}]
        for current in (0, 27, 30):
            with self.subTest(current=current):
                snap["state"]["jokers"][0]["visible_properties"]["extra"]["chips"] = current
                _, state, _, _ = _make_state(snap, ROOT)
                self.assertEqual((state.jockers[0].effect, state.jockers[0].amount),
                                 ("JOCKER_FLAT_CHIPS", current))
                # Castle occupies a slot even at zero; Stencil has x4.
                result = choose(snap, ROOT, allow_discard=False)
                self.assertEqual(result["evaluation"]["expected_score"], (16 + current) * 4)

    def test_castle_missing_or_invalid_accumulator_never_uses_chip_mod(self):
        for properties in ({}, {"extra": {"chip_mod": 3}}, {"extra": {"chips": None}},
                           {"extra": {"chips": True}}, {"extra": {"chips": -3}},
                           {"extra": {"chips": "27"}}, {"extra": {"chips": float("nan")}}):
            with self.subTest(properties=properties):
                snap = snapshot()
                snap["state"]["jokers"] = [{"id": "castle", "name": "Castle",
                                             "visible_properties": properties}]
                with self.assertRaisesRegex(SnapshotError, "Castle"):
                    _make_state(snap, ROOT)

    def test_castle_blueprint_copies_current_chips_and_debuff_removes_them(self):
        snap = snapshot()
        snap["state"]["hand"] = snap["state"]["hand"][:1]
        snap["state"]["jokers"] = [{"id": "copy", "name": "Blueprint"},
            {"id": "castle", "name": "Castle", "debuffed": False,
             "visible_properties": {"extra": {"chips": 27, "chip_mod": 3}}}]
        for debuffed, score in ((False, 70), (True, 16)):
            with self.subTest(debuffed=debuffed):
                snap["state"]["jokers"][1]["debuffed"] = debuffed
                self.assertEqual(choose(snap, ROOT, allow_discard=False)
                                 ["evaluation"]["expected_score"], score)

    def test_live_castle_snapshot_reaches_c_with_current_values(self):
        snap = json.loads((Path(__file__).parent / "fixtures/castle-api.json").read_text())
        _, state, _, _ = _make_state(snap, ROOT)
        self.assertEqual((state.jockers[0].effect, state.jockers[0].amount),
                         ("JOCKER_FLAT_CHIPS", 0))
        self.assertEqual((state.hands, state.discard), (6, 3))
        result = choose(snap, ROOT)
        self.assertEqual(result["bridge_action"]["type"], "play_cards")
        self.assertEqual(result["evaluation"]["hand"], "Pair")
        # Pair of fours: (10 base + 4 + 4) * 2 Mult * 4 Stencil.
        self.assertEqual(result["evaluation"]["expected_score"], 144)

    def test_live_space_joker_uses_public_odds_and_reaches_c(self):
        snap = json.loads((Path(__file__).parent / "fixtures/space-joker-api.json").read_text())
        _, state, _, _ = _make_state(snap, ROOT)
        space = next(j for j in state.jockers if j.id == "jokers:135670")
        self.assertEqual((space.effect, space.amount), ("JOCKER_SPACE_LEVEL_UP", 4))
        constellation = next(j for j in state.jockers if j.id == "jokers:133067")
        self.assertAlmostEqual(constellation.xmult, 1.2)
        self.assertEqual(constellation.amount, .1)
        result = choose(snap, ROOT)
        self.assertEqual(result["bridge_action"], {
            "type": "use_consumable", "id": "consumables:136104",
            "cards": ["hand:130076", "hand:129946"]})
        self.assertAlmostEqual(result["evaluation"]["expected_score"], .75 * 5928 + .25 * 6888)
        self.assertEqual(result["evaluation"]["win_probability"], 1)
        self.assertEqual(result["evaluation"]["hand_level_upgrade_trials"], 1)
        self.assertEqual(result["evaluation"]["expected_hand_level_upgrades"], .25)
        snap["state"]["jokers"][1]["visible_properties"].pop("extra")
        with self.assertRaisesRegex(SnapshotError, "Space Joker"):
            _make_state(snap, ROOT)

    def test_live_manacle_foil_snapshot_reaches_c_with_seven_cards(self):
        snap = json.loads((Path(__file__).parent / "fixtures/manacle-foil-api.json").read_text())
        _, state, _, _ = _make_state(snap, ROOT)
        self.assertEqual((state.cards_in_hands_regular, len(state.cards_in_hand)), (7, 7))
        self.assertEqual(state.jockers[0].edit, "EDIT_FOIL")
        result = choose(snap, ROOT, allow_discard=False)
        self.assertEqual(result["bridge_action"], {
            "type": "play_cards", "cards": ["hand:130131"]})
        # High Card level 1: (5 base + 11 Ace + 50 Foil) * 1 Mult.
        self.assertEqual(result["evaluation"]["expected_score"], 66)
        self.assertEqual(result["decision_context"]["hands_remaining"], 4)

    def test_card_and_joker_editions_keep_their_scores_with_both_api_spellings(self):
        for location in ("hand", "jokers"):
            for key, symbol, score in (("foil", "EDIT_FOIL", 66),
                                       ("holo", "EDIT_HOLOGRAPHIC", 176),
                                       ("polychrome", "EDIT_POLYCHROME", 24)):
                for prefix in ("", "e_"):
                    with self.subTest(location=location, key=prefix + key):
                        snap = snapshot()
                        snap["state"]["hand"] = snap["state"]["hand"][:1]
                        snap["state"]["jokers"] = [{"id": "joker:gift", "name": "Gift Card"}]
                        snap["state"][location][0]["edition_key"] = prefix + key
                        _, state, _, _ = _make_state(snap, ROOT)
                        item = state.cards_in_hand[0] if location == "hand" else state.jockers[0]
                        self.assertEqual(item.edit, symbol)
                        self.assertEqual(choose(snap, ROOT, allow_discard=False)
                                         ["evaluation"]["expected_score"], score)

    def test_negative_joker_uses_observed_capacity_without_a_score_bonus(self):
        for key in ("negative", "e_negative"):
            with self.subTest(key=key):
                snap = snapshot()
                snap["state"]["hand"] = snap["state"]["hand"][:1]
                snap["state"]["joker_limit"] = 6
                snap["state"]["jokers"] = [{"id": "joker:gift", "name": "Gift Card", "edition_key": key}]
                _, state, _, _ = _make_state(snap, ROOT)
                self.assertEqual((state.max_jokers, state.jockers[0].edit), (6, "EDIT_NONE"))
                self.assertEqual(choose(snap, ROOT, allow_discard=False)["evaluation"]["expected_score"], 16)

    def test_unknown_editions_still_reject_the_snapshot(self):
        for location in ("hand", "jokers"):
            for value in ("unknown", "e_unknown", [], {}, True, 1, ""):
                with self.subTest(location=location, value=value):
                    snap = snapshot()
                    snap["state"]["jokers"] = [{"id": "joker:gift", "name": "Gift Card"}]
                    snap["state"][location][0]["edition_key"] = value
                    with self.assertRaisesRegex(SnapshotError, "edição"):
                        _make_state(snap, ROOT)
        snap = snapshot()
        snap["state"]["hand"][0]["edition_key"] = "negative"
        with self.assertRaisesRegex(SnapshotError, "edição"):
            _make_state(snap, ROOT)

    def test_debuffed_foil_joker_does_not_apply_edition_bonus(self):
        snap = snapshot()
        snap["state"]["hand"] = snap["state"]["hand"][:1]
        snap["state"]["jokers"] = [{"id": "joker:gift", "name": "Gift Card",
                                   "edition_key": "foil", "debuffed": True}]
        _, state, _, _ = _make_state(snap, ROOT)
        self.assertEqual(state.jockers[0].edit, "EDIT_NONE")
        self.assertEqual(choose(snap, ROOT, allow_discard=False)["evaluation"]["expected_score"], 16)

    def test_histogram_is_unordered_validated_and_never_reads_hidden_fields(self):
        snap = snapshot()
        snap["state"]["remaining_deck_counts"] = [
            {"rank_id": 14, "suit": "Hearts", "count": 1},
            {"rank_id": 2, "suit": "Spades", "count": 3}]
        snap["state"]["seed"] = "secret-seed"
        snap["state"]["draw_order"] = ["secret-next-card"]
        _, state, _, _ = _make_state(snap, ROOT)
        self.assertEqual([(c.level, c.nipe) for c in state.deck], [(14, 0), (2, 3), (2, 3), (2, 3)])
        self.assertEqual(state.lucky_money_denominator, 15)
        self.assertNotIn("secret", repr(state))
        broken = copy.deepcopy(snap)
        broken["state"]["remaining_deck_counts"][0]["count"] = 2
        with self.assertRaises(SnapshotError):
            _make_state(broken, ROOT)
        ordered = copy.deepcopy(snap)
        ordered["state"]["remaining_deck_counts"][0]["id"] = "next"
        with self.assertRaises(SnapshotError):
            _make_state(ordered, ROOT)

    def test_observed_counters_are_not_coerced_or_defaulted(self):
        for field, invalid in (("hands_left", None), ("hands_left", True),
                               ("discards_left", 2.5), ("poker_hand_levels", {})):
            snap = snapshot()
            snap["state"][field] = invalid
            with self.subTest(field=field, value=invalid), self.assertRaises(SnapshotError):
                _make_state(snap, ROOT)

    def test_hidden_card_identity_is_rejected_even_when_api_contains_rank(self):
        snap = snapshot()
        snap["state"]["hand"][0]["face_down"] = True
        with self.assertRaisesRegex(SnapshotError, "oculta"):
            _make_state(snap, ROOT)

    def test_unrepresented_blind_and_deck_formulas_fail_explicitly(self):
        snap = snapshot()
        snap["state"]["blind"]["name"] = "The Flint"
        with self.assertRaisesRegex(SnapshotError, "The Flint"):
            _make_state(snap, ROOT)
        snap["state"]["blind"]["disabled"] = True
        _make_state(snap, ROOT)
        snap["state"]["deck_key"] = "b_plasma"
        with self.assertRaisesRegex(SnapshotError, "Plasma Deck"):
            _make_state(snap, ROOT)

    def test_blueprint_reorder_reaches_the_api_with_real_ids(self):
        snap = snapshot()
        snap["state"]["blind"]["target_score"] = 130
        snap["state"]["hand"] = snap["state"]["hand"][:1]
        snap["state"]["jokers"] = [
            {"id": "joker:flat", "name": "Joker"}, {"id": "joker:copy", "name": "Blueprint"}]
        result = choose(snap, ROOT)
        self.assertEqual(result["bridge_action"], {
            "type": "reorder_jokers", "order": ["joker:copy", "joker:flat"]})
        self.assertEqual(result["evaluation"]["expected_score"], 144)
        self.assertEqual(result["decision_context"]["hands_remaining"], 4)

    def test_consumable_card_targets_are_preserved(self):
        snap = snapshot()
        snap["state"]["consumables"] = [{"id": "item:justice", "name": "Justice"}]
        drs, _, _, _ = _make_state(snap, ROOT)
        decision = {"action": {"type": "USE_CONSUMABLE", "slot": 0, "id": "item:justice",
                               "targets": [{"slot": 1, "id": "hand:two"}]}}
        with patch.object(drs, "decide_blind", return_value=decision):
            result = choose(snap, ROOT)
        self.assertEqual(result["bridge_action"], {
            "type": "use_consumable", "id": "item:justice", "cards": ["hand:two"]})

    def test_available_consumables_reach_available_items_in_c(self):
        snap = snapshot()
        snap["state"]["hand"] = snap["state"]["hand"][:1]
        snap["state"]["blind"]["target_score"] = 30
        snap["state"]["consumables"] = [{"id": "item:justice", "name": "Justice"}]
        _, state, _, _ = _make_state(snap, ROOT)
        self.assertEqual(len(state.items), 1)
        self.assertEqual(state.usage_cards, [])
        result = choose(snap, ROOT)
        self.assertEqual(result["bridge_action"], {
            "type": "use_consumable", "id": "item:justice", "cards": ["hand:ace"]})
        self.assertEqual(result["evaluation"]["expected_score"], 32)

    def test_observed_growth_values_are_not_increment_constants(self):
        snap = snapshot()
        snap["state"]["jokers"] = [
            {"id": "runner", "name": "Runner",
             "visible_properties": {"extra": {"chips": 60, "chip_mod": 15}}},
            {"id": "wee", "name": "Wee Joker",
             "visible_properties": {"extra": {"chips": 16, "chip_mod": 8}}}]
        _, state, _, _ = _make_state(snap, ROOT)
        self.assertEqual([(j.chips, j.amount) for j in state.jockers], [(60, 15), (16, 8)])
        snap["state"]["jokers"][0]["visible_properties"]["extra"].pop("chips")
        with self.assertRaises(SnapshotError):
            _make_state(snap, ROOT)

    def test_live_rank_suit_fixture_keeps_identity_and_scores_220_without_discard(self):
        fixture = json.loads((ROOT / "tests/fixtures/rank-suit-api.json").read_text())
        scores = []
        for snap in fixture["snapshots"]:
            _, state, rows, _ = _make_state(snap, ROOT)
            expected = {"Hearts": 0, "Clubs": 1, "Diamonds": 2, "Spades": 3}
            for card, row in zip(state.cards_in_hand, rows):
                self.assertEqual((card.id, card.level, card.nipe),
                                 (row["id"], row["rank_id"], expected[row["suit"]]))
            result = choose(snap, ROOT)
            self.assertEqual(result["bridge_action"]["type"], "play_cards")
            self.assertEqual(result["evaluation"]["hand"], "Straight")
            self.assertEqual(result["decision_context"]["score_per_remaining_hand"], 75)
            self.assertEqual(result["decision_context"]["discard_reason"], "current_score_meets_per_hand_budget")
            scores.append(result["evaluation"]["expected_score"])
        self.assertEqual(scores, [220] * len(scores))
