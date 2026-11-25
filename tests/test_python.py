"""Integration tests against libderrisor and the original C test executable.

All decisions and statistics come from C. Expected numbers and follow-up
snapshots are explicit fixtures, never a second Python implementation of rules.
"""
from dataclasses import asdict, replace
import json
from pathlib import Path
import re
import subprocess
import unittest

import derrisor as drs
from derrisor import Card, GameState, Hidden, Item, Jocker

ROOT = Path(__file__).resolve().parents[1]


def original_scenarios():
    return [
        GameState(3000, [
            Card("red-jack", 11, 10, 0, seal="SEAL_RED", royal=True),
            Card("jack", 11, 10, 1, royal=True),
            Card("red-ace", 14, 11, 2, seal="SEAL_RED"),
            Card("ace", 14, 11, 3),
        ], items=[Item("magician")]),
        GameState(100, [
            Card("two-a", 2, 2, 0), Card("two-b", 2, 2, 1),
            Card("three-a", 3, 3, 2), Card("three-b", 3, 3, 3),
            Card("four", 4, 4, 0), Card("five", 5, 5, 1), Card("six", 6, 6, 2),
        ], jockers=[Jocker("two-pair-growth", effect="JOCKER_HAND_GROWTH",
                          hand="TWO_PAIR", amount=2)]),
        GameState(500, [Card("ace", 14, 11, 0)], jockers=[
            Jocker("A", sell_value=20),
            Jocker("B", effect="JOCKER_MONEY_MULT", amount=8, money_step=5),
        ]),
        GameState(900, [
            Card("queen-a", 12, 10, 0, enchant="ENCHANT_STEEL", royal=True),
            Card("queen-b", 12, 10, 1, enchant="ENCHANT_STEEL", royal=True),
            Card("queen-c", 12, 10, 2, enchant="ENCHANT_STEEL", royal=True),
            Card("ace", 14, 11, 3),
        ], jockers=[Jocker("held-queens", effect="JOCKER_HELD_LEVEL_MULT",
                          level=12, amount=13)]),
        GameState(250, [
            Card("four-a", 4, 4, 0), Card("hidden", 0, 0),
            Card("four-b", 4, 4, 3), Card("seven-a", 7, 7, 0),
            Card("seven-b", 7, 7, 1),
        ], hidden=[Hidden(1, possible=[
            Card("possible-three", 3, 3, 1), Card("possible-four-a", 4, 4, 1),
            Card("possible-five", 5, 5, 1), Card("possible-four-b", 4, 4, 2),
        ])]),
    ]


def c_baseline():
    completed = subprocess.run([str(ROOT / ".build" / "test")], cwd=ROOT,
                               text=True, capture_output=True, check=True)
    current = None
    selected = {}
    for line in completed.stdout.splitlines():
        match = re.match(r"SCENARIO (\d+):", line)
        if match:
            current = int(match.group(1))
        if line.startswith("SELECTED "):
            selected[current] = line
    if set(selected) != {1, 2, 3, 4, 5}:
        raise AssertionError("C baseline did not expose its five selected actions")
    return selected


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = c_baseline()

    def assert_score(self, result, score, probability=None):
        self.assertAlmostEqual(result["evaluation"]["expected_score"], score, places=8)
        if probability is not None:
            self.assertAlmostEqual(result["evaluation"]["win_probability"], probability, places=10)

    def test_five_original_scenarios_match_real_c_baseline(self):
        actions = ["USE_CONSUMABLE", "PLAY_CARDS", "SELL_JOKER", "PLAY_CARDS", "PLAY_CARDS"]
        fields = {"chips": "chips", "mult": "mult", "lucky_step": "lucky_step",
                  "lucky_processings": "n", "win_probability": "P(win)",
                  "expected_score": "E(score)", "expected_money": "E(money_delta)",
                  "permanent_mult": "gain", "held_queens": "heldQ"}
        for number, state in enumerate(original_scenarios(), 1):
            with self.subTest(scenario=number):
                unchanged = asdict(state)
                result = drs.decide(state)
                self.assertEqual(asdict(state), unchanged)
                self.assertEqual(result, drs.decide(state))
                self.assertEqual(result["protocol_version"], 1)
                self.assertNotIn("next_state", result)
                self.assertEqual(result["action"]["type"], actions[number - 1])
                match = re.search(r"play=\[([^]]*)\] (.*?) chips=", self.baseline[number])
                self.assertEqual(result["evaluation"]["play_slots"],
                                 [int(slot) for slot in match.group(1).split(",")])
                self.assertEqual(result["evaluation"]["hand"], match.group(2))
                for python_name, c_name in fields.items():
                    value = re.search(re.escape(c_name) + r"=([-+0-9.eE]+)", self.baseline[number])
                    self.assertIsNotNone(value, c_name)
                    self.assertAlmostEqual(result["evaluation"][python_name],
                                           float(value.group(1)), places=6)
                if number == 1:
                    self.assertIn("prep=Lucky(item=0,cards=0,2)", self.baseline[number])
                    self.assertEqual(result["action"]["slot"], 0)
                    self.assertEqual(result["action"]["id"], "magician")
                    self.assertEqual(result["action"]["targets"],
                                     [{"slot": 0, "id": "red-jack"}, {"slot": 2, "id": "red-ace"}])
                elif number == 3:
                    self.assertIn("prep=sell(0)", self.baseline[number])
                    self.assertEqual(result["action"]["slot"], 0)
                    self.assertEqual(result["action"]["id"], "A")
                if number == 5:
                    self.assertEqual(result["inferences"], [
                        {"slot": 1, "id": "hidden", "level": 4, "nipe": 255, "probability": 1}])
                    self.assertEqual(state.cards_in_hand[1].level, 0)
                print(f"FFI scenario {number}: {result['action']['type']}; "
                      f"P(win)={result['evaluation']['win_probability']:.6f}; "
                      f"E(score)={result['evaluation']['expected_score']:.3f}; "
                      "matches original C baseline")

    def test_original_alternatives_and_observed_snapshots(self):
        lucky, growth, sale, queens, _ = original_scenarios()
        for a, b, chance in ((1, 3, .04), (0, 3, .104), (0, 2, .1808)):
            result = drs.evaluate(lucky, [0, 1, 2, 3], item=0, lucky_first=a, lucky_second=b)
            self.assertAlmostEqual(result["evaluation"]["win_probability"], chance)
        self.assert_score(drs.evaluate(growth, [0, 2, 4, 5, 6]), 200, 1)
        self.assert_score(drs.evaluate(sale, [0]), 16, 0)
        self.assert_score(drs.evaluate(sale, [0], sell=1), 16, 0)
        self.assert_score(drs.evaluate(queens, [0, 3]), 556, 0)
        # Literal observations after preparation, not a Python effect applier.
        observed_lucky = GameState(3000, [
            Card("red-jack", 11, 10, 0, enchant="ENCHANT_LUCKY", seal="SEAL_RED", royal=True),
            Card("jack", 11, 10, 1, royal=True),
            Card("red-ace", 14, 11, 2, enchant="ENCHANT_LUCKY", seal="SEAL_RED"),
            Card("ace", 14, 11, 3),
        ], tarot_usage=1, usage_cards=[Item("magician")])
        result = drs.decide(observed_lucky)
        self.assertEqual(result["action"]["type"], "PLAY_CARDS")
        self.assert_score(result, 1494, .1808)
        observed_sale = GameState(500, [Card("ace", 14, 11, 0)], money=20,
                                  jockers=[Jocker("B", effect="JOCKER_MONEY_MULT", amount=8, money_step=5)])
        result = drs.decide(observed_sale)
        self.assertEqual(result["action"]["type"], "PLAY_CARDS")
        self.assert_score(result, 528, 1)
        self.assertEqual(drs.decide(sale)["action"]["type"], "SELL_JOKER")

    def test_real_bonus_foil_red_debuff_and_eternal_joker(self):
        data = json.loads((ROOT / "human_data/cards/enhancements.json").read_text())
        self.assertIn("Bonus", [entry["name"] for entry in data["enhancements"]])
        self.assertIn("Foil", [entry["name"] for entry in data["editions"]])
        self.assertIn("Red Seal", [entry["name"] for entry in data["seals"]])
        catalog = json.loads((ROOT / "human_data/jokers/jokers.json").read_text())
        joker = next(entry for entry in catalog if entry["name"] == "Joker")
        self.assertEqual(joker["description"], "+4 Mult")
        state = GameState(1000, [
            Card("ás ativo ♥", 14, 11, 0, enchant="ENCHANT_BONUS",
                 edit="EDIT_FOIL", seal="SEAL_RED", scored=False),
            Card("ás debuffado ♠", 14, 11, 1, enchant="ENCHANT_BONUS",
                 edit="EDIT_FOIL", seal="SEAL_RED", debuffed=True),
        ], jockers=[Jocker(joker["name"], mult=4, sell_value=1, eternal=True)])
        result = drs.decide(state)
        self.assertEqual(result["action"]["type"], "PLAY_CARDS")
        self.assertEqual(result["action"]["targets"],
                         [{"slot": 0, "id": "ás ativo ♥"}, {"slot": 1, "id": "ás debuffado ♠"}])
        self.assertEqual(result["evaluation"]["hand"], "Pair")
        self.assertEqual(result["evaluation"]["scored_processings"], 2)
        self.assert_score(result, 1152, 1)
        self.assert_score(drs.evaluate(state, [0]), 935, 0)
        with self.assertRaises(drs.Error):
            drs.evaluate(state, [0, 1], sell=0)
        cheap = replace(state, target_score=0)
        self.assertEqual(drs.decide(cheap)["action"]["type"], "PLAY_CARDS")
        sellable = replace(cheap, jockers=[replace(cheap.jockers[0], eternal=False)])
        self.assertEqual(drs.decide(sellable)["action"]["type"], "SELL_JOKER")
        for field, absent, expected in (("enchant", "ENCHANT_NONE", 792),
                                         ("edit", "EDIT_NONE", 552), ("seal", "SEAL_NONE", 606)):
            changed = replace(state, cards_in_hand=[
                replace(state.cards_in_hand[0], **{field: absent}), state.cards_in_hand[1]])
            self.assert_score(drs.evaluate(changed, [0, 1]), expected, 0)
        print("FFI real A: Bonus+Foil+Red; debuffed Ace still makes Pair; "
              "1152 vs active Ace alone 935; eternal sale rejected by C")

    def test_real_constellation_pluto_and_observed_reordering(self):
        catalog = json.loads((ROOT / "human_data/jokers/jokers.json").read_text())
        self.assertTrue(any(entry["name"] == "Constellation" for entry in catalog))
        raw = json.loads((ROOT / "parsed/joker_guides_raw.json").read_text())
        self.assertIn("xmult=1, extra=0.1", raw["Constellation"]["text"])
        self.assertIn("×0.1 Mult permanently every time a Planet card is used", raw["Constellation"]["text"])
        consumables = json.loads((ROOT / "human_data/consumables/consumables.json").read_text())
        pluto = next(entry for entry in consumables["planet"] if entry["name"] == "Pluto")
        self.assertEqual((pluto["poker_hand"], pluto["chips_per_level"], pluto["mult_per_level"]),
                         ("High Card", 10, 1))
        t0 = GameState(170, [Card("ace", 14, 11, 0)],
                       jockers=[Jocker("constellation", effect="JOCKER_PLANET_GROWTH",
                                       xmult=1.2, amount=.1, target="TARGET_XMULT"),
                                Jocker("joker", mult=4)],
                       items=[Item("Pluto", effect="ITEM_PLANET", hand="HIGH_CARD")])
        first = drs.decide(t0)
        self.assertEqual(first["action"]["type"], "USE_PLANET")
        self.assertEqual((first["action"]["slot"], first["action"]["id"]), (0, "Pluto"))
        self.assert_score(drs.evaluate(t0, [0]), 83.2, 0)
        self.assert_score(drs.evaluate(t0, [0], swap_first=0, swap_second=1), 96, 0)
        self.assert_score(first, 171.6, 1)
        self.assertAlmostEqual(first["evaluation"]["permanent_xmult"], .1)
        # Explicit new real observations; C has returned no next_state.
        t1 = GameState(170, [Card("ace", 14, 11, 0)], poker_hands={"HIGH_CARD": 2},
                       jockers=[Jocker("constellation", effect="JOCKER_PLANET_GROWTH",
                                       xmult=1.3, amount=.1, target="TARGET_XMULT"),
                                Jocker("joker", mult=4)],
                       usage_cards=[Item("Pluto", effect="ITEM_PLANET", hand="HIGH_CARD")])
        second = drs.decide(t1)
        self.assertEqual(second["action"]["type"], "REORDER_JOKERS")
        self.assertEqual(second["action"]["order"],
                         [{"slot": 1, "id": "joker"}, {"slot": 0, "id": "constellation"}])
        self.assert_score(second, 202.8, 1)
        t2 = GameState(170, [Card("ace", 14, 11, 0)], poker_hands={"HIGH_CARD": 2},
                       jockers=[Jocker("joker", mult=4),
                                Jocker("constellation", effect="JOCKER_PLANET_GROWTH",
                                       xmult=1.3, amount=.1, target="TARGET_XMULT")],
                       usage_cards=[Item("Pluto", effect="ITEM_PLANET", hand="HIGH_CARD")])
        third = drs.decide(t2)
        self.assertEqual(third["action"]["type"], "PLAY_CARDS")
        self.assert_score(third, 202.8, 1)
        self.assertEqual(drs.decide(t0), first)
        print("FFI real B: observed T0 -> USE_PLANET (171.6); "
              "observed T1 -> REORDER_JOKERS (202.8); observed T2 -> PLAY_CARDS (202.8)")

    def test_classification_all_thirteen_types_and_levels(self):
        # ranks, one suit, base chips, base mult, increments, scoring count
        fixtures = [
            ("HIGH_CARD", [14, 3, 8, 9, 10], False, 5, 1, 10, 1, 1),
            ("PAIR", [3, 14, 3, 4, 7], False, 10, 2, 15, 1, 2),
            ("TWO_PAIR", [2, 2, 14, 14, 7], False, 20, 2, 20, 1, 4),
            ("THREE_OF_A_KIND", [4, 2, 4, 3, 4], False, 30, 3, 20, 2, 3),
            ("STRAIGHT", [14, 2, 3, 4, 5], False, 30, 4, 30, 3, 5),
            ("FLUSH", [2, 5, 7, 11, 14], True, 35, 4, 15, 2, 5),
            ("FULL_HOUSE", [4, 4, 5, 5, 4], False, 40, 4, 25, 2, 5),
            ("FOUR_OF_A_KIND", [14, 9, 9, 9, 9], False, 60, 7, 30, 3, 4),
            ("STRAIGHT_FLUSH", [2, 3, 4, 5, 6], True, 100, 8, 40, 4, 5),
            ("ROYAL_FLUSH", [10, 11, 12, 13, 14], True, 100, 8, 40, 4, 5),
            ("FIVE_OF_A_KIND", [3, 3, 3, 3, 3], False, 120, 12, 35, 3, 5),
            ("FLUSH_HOUSE", [2, 2, 3, 3, 3], True, 140, 14, 40, 4, 5),
            ("FLUSH_FIVE", [6, 6, 6, 6, 6], True, 160, 16, 50, 3, 5),
        ]
        for hand, ranks, same_suit, chips, mult, inc_chips, inc_mult, scores in fixtures:
            with self.subTest(hand=hand):
                cards = [Card(str(i), rank, 0, 0 if same_suit else i % 4)
                         for i, rank in enumerate(ranks)]
                state = GameState(0, cards)
                base = drs.evaluate(state, [0, 1, 2, 3, 4])["evaluation"]
                self.assertEqual(base["hand_id"], drs._symbol(hand))
                self.assertEqual((base["chips"], base["mult"], base["scored_processings"]),
                                 (chips, mult, scores))
                reversed_play = drs.evaluate(state, [4, 3, 2, 1, 0])["evaluation"]
                self.assertEqual(reversed_play["hand_id"], base["hand_id"])
                upgraded = drs.evaluate(replace(state, poker_hands={hand: 3}),
                                        [0, 1, 2, 3, 4])["evaluation"]
                self.assertEqual((upgraded["chips"], upgraded["mult"]),
                                 (chips + 2 * inc_chips, mult + 2 * inc_mult))
        unknown_suit = GameState(0, [Card(str(i), rank, 0)
                                    for i, rank in enumerate([14, 2, 3, 4, 5])])
        self.assertEqual(drs.evaluate(unknown_suit, [0, 1, 2, 3, 4])["evaluation"]["hand"], "Straight")

    def test_full_red_processing_and_non_scoring_cards(self):
        state = GameState(0, [Card("jack", 11, 10, 0, enchant="ENCHANT_BONUS", edit="EDIT_FOIL")],
                          jockers=[Jocker("scored-jack", effect="JOCKER_SCORED_LEVEL_MULT", level=11, amount=3)])
        result = drs.evaluate(state, [0])["evaluation"]
        self.assertEqual((result["chips"], result["mult"]), (95, 4))
        red = replace(state, cards_in_hand=[replace(state.cards_in_hand[0], seal="SEAL_RED")])
        result = drs.evaluate(red, [0])["evaluation"]
        self.assertEqual((result["chips"], result["mult"]), (185, 7))
        lucky = replace(red, cards_in_hand=[replace(red.cards_in_hand[0], enchant="ENCHANT_LUCKY", edit="EDIT_HOLOGRAPHIC")])
        result = drs.evaluate(lucky, [0])["evaluation"]
        self.assertEqual((result["chips"], result["mult"], result["lucky_processings"],
                          result["expected_money"]), (25, 27, 2, 2))
        gold = replace(lucky, cards_in_hand=[replace(lucky.cards_in_hand[0], seal="SEAL_GOLD")])
        self.assertEqual(drs.evaluate(gold, [0])["evaluation"]["expected_money"], 4)
        held = GameState(0, [Card("queen", 12, 10, 0, enchant="ENCHANT_STEEL", seal="SEAL_RED"),
                             Card("ace", 14, 11, 1)],
                         jockers=[Jocker("held-queen", effect="JOCKER_HELD_LEVEL_MULT", level=12, amount=13)])
        self.assert_score(drs.evaluate(held, [1]), 556)
        not_scored = replace(held, cards_in_hand=[replace(held.cards_in_hand[0], enchant="ENCHANT_LUCKY"),
                                                 held.cards_in_hand[1]])
        result = drs.evaluate(not_scored, [0, 1])
        self.assert_score(result, 16)
        self.assertEqual(result["evaluation"]["lucky_processings"], 0)
        self.assertEqual(result["evaluation"]["held_queens"], 0)
        self.assertEqual(len(drs.decide(not_scored, fewest_cards=True)["evaluation"]["play_slots"]), 1)

    def test_item_sale_eternal_flags_and_jocker_editions(self):
        sale = GameState(500, [Card("ace", 14, 11, 0)],
                         jockers=[Jocker("cash", effect="JOCKER_MONEY_MULT", amount=8, money_step=5)],
                         items=[Item("sellable-item", sell_value=20)])
        result = drs.decide(sale)
        self.assertEqual(result["action"]["type"], "SELL_ITEM")
        self.assertEqual((result["action"]["slot"], result["action"]["id"]), (0, "sellable-item"))
        self.assert_score(result, 528, 1)
        eternal = replace(sale, items=[replace(sale.items[0], eternal=True)])
        with self.assertRaises(drs.Error):
            drs.evaluate(eternal, [0], sell_item=0)
        self.assertEqual(drs.decide(eternal)["action"]["type"], "PLAY_CARDS")
        for edition, expected in (("EDIT_FOIL", 330), ("EDIT_HOLOGRAPHIC", 240),
                                  ("EDIT_POLYCHROME", 120)):
            state = GameState(0, [Card("ace", 14, 11, 0)],
                              jockers=[Jocker("joker", mult=4, edit=edition)])
            self.assert_score(drs.evaluate(state, [0]), expected, 1)

    def test_deck_counts_removal_and_dynamic_collections(self):
        # Rank/chip pairs are fixture data, not a game-rule implementation.
        identities = [(14, 11), (2, 2), (3, 3), (4, 4), (5, 5), (6, 6),
                      (7, 7), (8, 8), (9, 9), (10, 10), (11, 10), (12, 10), (13, 10)]
        deck = [Card(f"{suit}:{rank}", rank, chips, suit)
                for suit in range(4) for rank, chips in identities]
        state = GameState(0, [Card("played-ace", 14, 11, 0)], deck=deck)
        self.assertAlmostEqual(drs.deck_chance(state, 1, 2, 0), 1 / 52)
        self.assertAlmostEqual(drs.deck_chance(state, 1, 2), 4 / 52)
        self.assertAlmostEqual(drs.deck_chance(state, 2, 2), 1 - (48 * 47) / (52 * 51))
        removed = replace(state, deck=deck[:1] + deck[2:])
        self.assertEqual(drs.deck_chance(removed, 1, 2, 0), 0)
        self.assertAlmostEqual(drs.deck_chance(removed, 1, 2), 3 / 51)
        self.assertEqual(drs.deck_chance(removed, 60, 2), 1)
        self.assertEqual(drs.deck_chance(removed, 0, 2), 0)
        expanded = replace(removed, deck=removed.deck + [Card(f"extra-{i}", 2, 2, 0) for i in range(30)],
                           cards_in_hand=state.cards_in_hand + [Card(f"held-{i}", 2, 2, 1) for i in range(10)],
                           items=[Item(f"item-{i}") for i in range(10)],
                           jockers=[Jocker(f"jocker-{i}") for i in range(11)])
        self.assertAlmostEqual(drs.deck_chance(expanded, 1, 2), 33 / 81)
        self.assert_score(drs.evaluate(expanded, [0]), 16)
        self.assertEqual(drs.deck_chance(replace(state, deck=[]), 1, 2), 0)

    def test_cash_boundaries_and_unsupported_joint_income(self):
        state = GameState(500, [Card("ace", 14, 11, 0)],
                          jockers=[Jocker("cash", effect="JOCKER_MONEY_MULT", amount=8, money_step=5)])
        for money, expected in ((4, 16), (5, 144), (19, 400), (20, 528)):
            self.assert_score(drs.evaluate(replace(state, money=money), [0]), expected)
        random_income = replace(state, cards_in_hand=[replace(state.cards_in_hand[0], enchant="ENCHANT_LUCKY")])
        with self.assertRaises(drs.Error):
            drs.evaluate(random_income, [0])

    def test_inference_ambiguity_contradiction_and_suit_boundaries(self):
        possible = [Card("p3", 3, 3, 1), Card("p4", 4, 4, 1), Card("p5", 5, 5, 1)]
        state = GameState(0, [Card("left", 3, 3, 0), Card("hidden", 0, 0), Card("right", 5, 5, 2)],
                          hidden=[Hidden(1, possible=possible)])
        with self.assertRaises(drs.Error):
            drs.decide(state)
        ranked = replace(state, cards_in_hand=[Card("left", 4, 4, 0), Card("hidden", 0, 0), Card("right", 4, 4, 2)])
        with self.assertRaises(drs.Error):
            drs.decide(replace(ranked, hidden=[Hidden(1, "SORT_NIPE", possible)]))
        with self.assertRaises(drs.Error):
            drs.decide(replace(ranked, hidden=[Hidden(1, possible=[possible[0], possible[2]])]))
        same_suit = replace(ranked, cards_in_hand=[Card("left", 4, 4, 1), Card("hidden", 0, 0), Card("right", 4, 4, 1)],
                            hidden=[Hidden(1, "SORT_NIPE", possible)])
        result = drs.decide(same_suit)
        self.assertEqual(result["inferences"][0]["level"], 4)
        self.assertEqual(result["inferences"][0]["nipe"], 1)

    def test_ffi_rejects_invalid_values_without_truncation(self):
        state = GameState(0, [Card("ace", 14, 11, 0)])
        with self.assertRaises(ValueError):
            drs.decide(replace(state, cards_in_hand=[replace(state.cards_in_hand[0], enchant="ENCHANT_UNKNOWN")]))
        with self.assertRaises(ValueError):
            drs.decide(replace(state, cards_in_hand=[replace(state.cards_in_hand[0], enchant="SEAL_RED")]))
        with self.assertRaises(ValueError):
            drs.decide(replace(state, poker_hands={"SEAL_RED": 2}))
        for invalid in (2**40, -(2**40)):
            with self.subTest(overflow=invalid), self.assertRaises(ValueError):
                drs.decide(replace(state, money=invalid))
        for invalid in (float("nan"), float("inf"), -float("inf")):
            with self.subTest(nonfinite=invalid), self.assertRaises(ValueError):
                drs.decide(replace(state, target_score=invalid))
        with self.assertRaises(TypeError):
            drs.decide(replace(state, money=True))
        with self.assertRaises(TypeError):
            drs.decide(replace(state, cards_in_hand=[replace(state.cards_in_hand[0], debuffed=1)]))
        with self.assertRaises(TypeError):
            drs.decide(state, fewest_cards=1)
        with self.assertRaises(ValueError):
            drs.decide(replace(state, cards_in_hand=[replace(state.cards_in_hand[0], id="a\0b")]))
        for invalid in (256, -1):
            with self.subTest(rank=invalid), self.assertRaises(drs.Error):
                drs.decide(replace(state, cards_in_hand=[replace(state.cards_in_hand[0], level=invalid)]))
        for slots in ([0, 0], [1], [-1], []):
            with self.subTest(slots=slots), self.assertRaises(drs.Error):
                drs.evaluate(state, slots)
        with self.assertRaises(drs.Error):
            drs.decide(replace(state, hands=0))
        self.assert_score(drs.decide(state), 16, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
