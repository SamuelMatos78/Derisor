from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine_adapter import POKER_HAND_SYMBOLS, _make_state, _validate_cerulean_bell_selection, choose


ENGINE_ROOT = Path(os.environ.get(
    "DERRISOR_ROOT",
    Path(__file__).resolve().parents[2],
)).resolve()


@unittest.skipUnless((ENGINE_ROOT / ".build/libderrisor.so").is_file(), "existing Derisor C library is unavailable")
class ExistingCEngineAdapterTests(unittest.TestCase):
    def test_cerulean_bell_forced_card_must_be_in_play_or_discard(self):
        state = {
            "blind": {"name": "Cerulean Bell", "disabled": False},
            "selected_cards": ["hand:forced"],
            "hand": [{"id": "hand:forced"}, {"id": "hand:other"}],
        }
        _validate_cerulean_bell_selection(state, {"type": "play_cards", "cards": ["hand:forced"]})
        _validate_cerulean_bell_selection(state, {"type": "discard_cards", "cards": ["hand:forced"]})
        with self.assertRaisesRegex(ValueError, "não inclui a carta forçada"):
            _validate_cerulean_bell_selection(state, {"type": "play_cards", "cards": ["hand:other"]})
        with self.assertRaisesRegex(ValueError, "exatamente uma carta forçada"):
            _validate_cerulean_bell_selection(
                {**state, "selected_cards": ["hand:forced", "hand:other"]},
                {"type": "discard_cards", "cards": ["hand:forced", "hand:other"]},
            )

    def test_observed_hand_reaches_real_c_ffi_without_hidden_deck(self):
        snapshot = {
            "schema_version": 1,
            "state_revision": 1,
            "action_revision": 1,
            "state": {
                "phase": "SELECTING_HAND",
                "blind": {"name": "Small Blind", "target_score": 100, "score": 35},
                "money": 4,
                "hands_left": 4,
                "discards_left": 3,
                "hand_limit": 8,
                "consumable_limit": 2,
                "joker_limit": 5,
                "required_play_count": 0,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, 
                    "Pair": 3,
                    "Five of a Kind": 1,
                    "Flush": 2,
                    "Straight Flush": 2,
                },
                "hand": [{
                    "id": "hand:17", "rank_id": 14, "rank": "Ace", "suit": "Hearts",
                    "chips": 44, "enhancement_key": "m_bonus", "edition_key": None,
                    "seal": None, "royal": False, "debuffed": False,
                    "visible_properties": {"perma_bonus": 3},
                }],
                "jokers": [
                    {"id": "joker:1", "name": "Spare Trousers", "sell_value": 3,
                     "eternal": False, "edition_key": None,
                     "visible_properties": {"mult": 8}},
                    {"id": "joker:2", "name": "Popcorn", "sell_value": 2,
                     "eternal": False, "edition_key": None,
                     "visible_properties": {"mult": 4}},
                    {"id": "joker:3", "name": "Ice Cream", "sell_value": 2,
                     "eternal": False, "edition_key": None,
                     "visible_properties": {"extra": {"chips": 75}}},
                ],
                "consumables": [],
                "tarot_usage": 0,
                "deck_count": 5,
            },
        }
        _, game, _, _ = _make_state(snapshot, ENGINE_ROOT)
        self.assertEqual(game.target_score, 65)
        self.assertEqual(len(game.deck), 5)
        self.assertTrue(all(card.level == 0 for card in game.deck))
        self.assertEqual((game.cards_in_hand[0].chips, game.cards_in_hand[0].enchant),
                         (14, "ENCHANT_BONUS"))
        self.assertEqual(game.jockers[0].mult, 8)
        self.assertEqual(game.jockers[1].mult, 4)
        self.assertEqual(game.jockers[2].amount, 75)
        self.assertEqual(game.poker_hands["ROYAL_FLUSH"], game.poker_hands["STRAIGHT_FLUSH"])
        result = choose(snapshot, ENGINE_ROOT)
        self.assertEqual(result["protocol_version"], 1)
        self.assertIn(result["action"]["type"], {"PLAY_CARDS", "DISCARD_CARDS"})
        self.assertEqual(result["bridge_action"]["cards"], ["hand:17"])
        self.assertFalse(result["information_boundary"]["draw_pile_cards_read"])
        self.assertFalse(result["information_boundary"]["rng_or_seed_read"])

    def test_blueprint_copies_supported_right_neighbor_at_its_own_slot(self):
        snapshot = {
            "schema_version": 1,
            "state_revision": 1,
            "action_revision": 1,
            "state": {
                "phase": "SELECTING_HAND",
                "blind": {"name": "Small Blind", "target_score": 100, "score": 0},
                "money": 0,
                "hands_left": 4,
                "discards_left": 3,
                "hand_limit": 8,
                "consumable_limit": 2,
                "joker_limit": 5,
                "required_play_count": 0,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, "High Card": 1},
                "hand": [{
                    "id": "hand:1", "rank_id": 14, "suit": "Hearts",
                    "enhancement_key": None, "edition_key": None, "seal": None,
                    "royal": False, "debuffed": False, "visible_properties": {},
                }],
                "jokers": [
                    {"id": "joker:blueprint", "name": "Blueprint", "sell_value": 5,
                     "eternal": False, "edition_key": "e_polychrome", "debuffed": False,
                     "visible_properties": {}},
                    {"id": "joker:lusty", "name": "Lusty Joker", "sell_value": 2,
                     "eternal": False, "edition_key": None, "debuffed": False,
                     "visible_properties": {"extra": {"s_mult": 3, "suit": "Hearts"}}},
                ],
                "consumables": [],
                "tarot_usage": 0,
                "deck_count": 0,
            },
        }
        _, game, _, _ = _make_state(snapshot, ENGINE_ROOT)
        copied, target = game.jockers
        self.assertEqual(copied.id, "joker:blueprint")
        self.assertEqual(copied.effect, "JOCKER_BLUEPRINT")
        self.assertEqual((copied.level, copied.amount), (0, 0))
        self.assertEqual(copied.edit, "EDIT_POLYCHROME")
        self.assertEqual(copied.sell_value, 5)
        self.assertEqual(target.effect, "JOCKER_SCORED_SUIT_MULT")
        self.assertEqual(target.edit, "EDIT_NONE")
        result = choose(snapshot, ENGINE_ROOT)
        self.assertEqual(result["bridge_action"]["type"], "play_cards")
        self.assertEqual(result["bridge_action"]["cards"], ["hand:1"])

    def test_blueprint_copies_current_growth_bonus_in_c(self):
        snapshot = {
            "state": {
                "phase": "SELECTING_HAND",
                "money": 0,
                "hands_left": 4,
                "discards_left": 3,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, "High Card": 1},
                "blind": {"name": "Small Blind", "target_score": 100, "score": 0},
                "hand": [{"id": "hand:1", "rank_id": 14, "suit": "Hearts"}],
                "deck_count": 0,
                "jokers": [
                    {"id": "joker:blueprint", "name": "Blueprint"},
                    {"id": "joker:trousers", "name": "Spare Trousers",
                     "visible_properties": {"mult": 8}},
                ],
            },
        }
        result = choose(snapshot, ENGINE_ROOT)
        self.assertEqual(result["evaluation"]["expected_score"], 272)

    def test_hallucination_is_neutral_during_hand_selection(self):
        snapshot = {
            "state": {
                "phase": "SELECTING_HAND",
                "money": 0,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, "High Card": 1},
                "blind": {"name": "Small Blind", "target_score": 10, "score": 0},
                "hands_left": 4,
                "discards_left": 4,
                "hand": [{"id": "hand:1", "rank_id": 14, "suit": "Hearts"}],
                "deck_count": 0,
                "jokers": [{
                    "id": "joker:hallucination", "name": "Hallucination",
                    "sell_value": 2, "debuffed": False,
                    "visible_properties": {"extra": 2},
                }],
            },
        }
        _, game, _, _ = _make_state(snapshot, ENGINE_ROOT)
        self.assertEqual(game.jockers[0].effect, "JOCKER_NONE")
        result = choose(snapshot, ENGINE_ROOT)
        self.assertEqual(result["bridge_action"]["type"], "play_cards")


    def test_misprint_is_mapped_without_inventing_its_random_bonus(self):
        snapshot = {
            "state": {
                "phase": "SELECTING_HAND",
                "money": 0,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, "High Card": 1},
                "blind": {"name": "Small Blind", "target_score": 10, "score": 0},
                "hands_left": 4,
                "discards_left": 4,
                "hand": [{"id": "hand:1", "rank_id": 14, "suit": "Hearts"}],
                "deck_count": 0,
                "jokers": [{
                    "id": "joker:misprint", "name": "Misprint",
                    "sell_value": 2, "debuffed": False,
                    "visible_properties": {"extra": {"min": 0, "max": 23}},
                }],
            },
        }
        _, game, _, _ = _make_state(snapshot, ENGINE_ROOT)
        self.assertEqual(game.jockers[0].effect, "JOCKER_RANDOM_MULT")
        result = choose(snapshot, ENGINE_ROOT)
        self.assertIn(result["bridge_action"]["type"], {"play_cards", "discard_cards"})


    def test_gift_card_is_neutral_for_scoring_and_keeps_observed_sale_value(self):
        snapshot = {
            "state": {
                "phase": "SELECTING_HAND",
                "money": 0,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, "High Card": 1},
                "blind": {"name": "Small Blind", "target_score": 10, "score": 0},
                "hands_left": 4,
                "discards_left": 4,
                "hand": [{"id": "hand:1", "rank_id": 14, "suit": "Hearts"}],
                "deck_count": 0,
                "jokers": [{
                    "id": "joker:gift-card", "name": "Gift Card",
                    "sell_value": 3, "debuffed": False,
                    "visible_properties": {"extra": 1},
                }],
            },
        }
        _, game, _, _ = _make_state(snapshot, ENGINE_ROOT)
        self.assertEqual(game.jockers[0].effect, "JOCKER_NONE")
        self.assertEqual(game.jockers[0].sell_value, 3)
        result = choose(snapshot, ENGINE_ROOT)
        self.assertIn(result["bridge_action"]["type"], {"play_cards", "discard_cards"})


    def test_hologram_uses_observed_current_xmult_not_increment(self):
        snapshot = {
            "state": {
                "phase": "SELECTING_HAND",
                "money": 0,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, "High Card": 1},
                "blind": {"name": "Small Blind", "target_score": 10, "score": 0},
                "hands_left": 4,
                "discards_left": 4,
                "hand": [{"id": "hand:1", "rank_id": 14, "suit": "Hearts"}],
                "deck_count": 0,
                "jokers": [{
                    "id": "joker:hologram", "name": "Hologram",
                    "sell_value": 3, "debuffed": False,
                    "visible_properties": {"extra": 0.25, "x_mult": 1.75},
                }],
            },
        }
        _, game, _, _ = _make_state(snapshot, ENGINE_ROOT)
        self.assertEqual(game.jockers[0].effect, "JOCKER_NONE")
        self.assertEqual(game.jockers[0].xmult, 1.75)
        result = choose(snapshot, ENGINE_ROOT)
        self.assertIn(result["bridge_action"]["type"], {"play_cards", "discard_cards"})

        snapshot["state"]["jokers"][0]["visible_properties"].pop("x_mult")
        with self.assertRaisesRegex(ValueError, "valor atual xmult de Hologram"):
            _make_state(snapshot, ENGINE_ROOT)


    def test_wee_joker_uses_current_accumulated_chips_not_chip_increment(self):
        snapshot = {
            "state": {
                "phase": "SELECTING_HAND",
                "money": 0,
                "poker_hand_levels": {**{name: 1 for name in POKER_HAND_SYMBOLS if name != "Royal Flush"}, "High Card": 1},
                "blind": {"name": "Small Blind", "target_score": 100, "score": 0},
                "hands_left": 4,
                "discards_left": 4,
                "hand": [{"id": "hand:2", "rank_id": 2, "suit": "Clubs"}],
                "deck_count": 0,
                "jokers": [{
                    "id": "joker:wee", "name": "Wee Joker",
                    "sell_value": 3, "debuffed": False,
                    "visible_properties": {"extra": {"chip_mod": 8, "chips": 16}},
                }],
            },
        }
        _, game, _, _ = _make_state(snapshot, ENGINE_ROOT)
        joker = game.jockers[0]
        self.assertEqual(joker.effect, "JOCKER_WEE_CHIPS")
        self.assertEqual(joker.amount, 8)
        self.assertEqual(joker.chips, 16)
        result = choose(snapshot, ENGINE_ROOT)
        self.assertIn(result["bridge_action"]["type"], {"play_cards", "discard_cards"})

        snapshot["state"]["jokers"][0]["visible_properties"]["extra"].pop("chips")
        with self.assertRaisesRegex(ValueError, "valor atual chips de Wee Joker"):
            _make_state(snapshot, ENGINE_ROOT)


if __name__ == "__main__":
    unittest.main()
