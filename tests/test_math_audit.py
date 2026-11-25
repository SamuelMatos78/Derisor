"""Independent numeric regressions for current scoring and live policy."""
from dataclasses import asdict, replace
from itertools import count, product
from math import comb, floor
import unittest

import derrisor as d
from pairplay.catalog import joker


def card(rank=14, suit=0, **kw):
    return d.Card(f"card-{next(IDS)}", rank, 11 if rank == 14 else min(rank, 10), suit, **kw)


def j(name, **kw):
    return replace(joker(name, f"joker-{next(IDS)}", count=5, money=0), **kw)


class MathAuditTests(unittest.TestCase):
    def score(self, state, slots):
        return d.evaluate(state, slots)["evaluation"]

    def test_blueprint_retargets_after_a_native_live_reorder(self):
        state = d.GameState(130, [card()], jockers=[j("Joker"), j("Blueprint")])
        self.assertEqual(self.score(state, [0])["expected_score"], 80)
        decision = d.decide_blind(state)
        self.assertEqual(decision["action"]["type"], "REORDER_JOKERS")
        self.assertEqual(decision["evaluation"]["expected_score"], 144)
        order = [r["slot"] for r in decision["action"]["order"]]
        after = replace(state, jockers=[state.jockers[i] for i in order])
        self.assertEqual(d.decide_blind(after)["action"]["type"], "PLAY_CARDS")

    def test_copy_chains_cycles_and_physical_editions(self):
        chain = d.GameState(0, [card()], jockers=[j("Blueprint"), j("Blueprint"), j("Joker")])
        self.assertEqual(self.score(chain, [0])["expected_score"], 208)
        cycle = replace(chain, jockers=[j("Blueprint", edit="EDIT_FOIL"), j("Brainstorm")])
        self.assertEqual(self.score(cycle, [0])["expected_score"], 66)
        own = replace(chain, jockers=[j("Blueprint", edit="EDIT_POLYCHROME"), j("Joker")])
        self.assertEqual(self.score(own, [0])["expected_score"], 16 * ((1 + 4) * 1.5 + 4))

    def test_seeing_double_and_triboulet_are_multiplicative(self):
        pair = d.GameState(0, [card(14, 1), card(14, 0)],
                           jockers=[j("Joker"), j("Seeing Double")])
        self.assertEqual(self.score(pair, [0, 1])["expected_score"], 32 * (2 + 4) * 2)
        king = d.GameState(0, [card(13)], jockers=[j("Triboulet")])
        self.assertEqual(self.score(king, [0])["expected_score"], 30)
        queens = replace(king, cards_in_hand=[card(12), card(12, 1)])
        self.assertEqual(self.score(queens, [0, 1])["expected_score"], 30 * 2 * 2 * 2)

    def test_stencil_multiplies_and_physical_stencils_count_as_empty(self):
        base = d.GameState(0, [card()], jockers=[j("Joker Stencil")])
        self.assertEqual(self.score(base, [0])["expected_score"], 16 * 5)
        both = replace(base, jockers=[j("Joker Stencil"), j("Joker Stencil")])
        self.assertEqual(self.score(both, [0])["expected_score"], 16 * 5 * 5)
        copied = replace(base, jockers=[j("Blueprint"), j("Joker Stencil")])
        self.assertEqual(self.score(copied, [0])["expected_score"], 16 * 4 * 4)

    def test_wee_is_global_accumulated_chips_with_per_scoring_growth(self):
        wee = j("Wee Joker", chips=16, amount=8)
        state = d.GameState(0, [card()], jockers=[wee])
        self.assertEqual(self.score(state, [0])["expected_score"], 5 + 11 + 16)
        pair = replace(state, cards_in_hand=[card(2, seal="SEAL_RED"), card(2, 1)])
        self.assertEqual(self.score(pair, [0, 1])["expected_score"], (10 + 2 * 3 + 16 + 8 * 3) * 2)
        copied = replace(pair, jockers=[j("Blueprint"), wee])
        self.assertEqual(self.score(copied, [0, 1])["expected_score"],
                         (10 + 2 * 3 + 2 * (16 + 8 * 3)) * 2)

    def test_runner_keeps_accumulated_chips_on_non_straights(self):
        runner = j("Runner", chips=60)
        state = d.GameState(0, [card()], jockers=[runner])
        self.assertEqual(self.score(state, [0])["expected_score"], 76)
        straight = replace(state, cards_in_hand=[card(2), card(3, 1), card(4, 2), card(5, 3), card(6)])
        self.assertEqual(self.score(straight, list(range(5)))["expected_score"], (30 + 20 + 60 + 15) * 4)

    def test_raised_fist_uses_nominal_chips_and_held_order_retriggers(self):
        state = d.GameState(0, [card(2), card(14, 1, enchant="ENCHANT_STEEL")],
                            jockers=[j("Raised Fist")])
        self.assertEqual(self.score(state, [0])["expected_score"], 7 * (1 * 1.5 + 22))
        state.cards_in_hand[1].seal = "SEAL_RED"
        self.assertEqual(self.score(state, [0])["expected_score"], 7 * ((1 * 1.5 + 22) * 1.5 + 22))
        state.cards_in_hand[1].debuffed = True
        self.assertEqual(self.score(state, [0])["expected_score"], 7)

    def test_last_hand_counters_control_dusk_and_acrobat(self):
        state = d.GameState(0, [card()], hands=2, jockers=[j("Dusk"), j("Acrobat")])
        self.assertEqual(self.score(state, [0])["expected_score"], 16)
        self.assertEqual(self.score(replace(state, hands=1), [0])["expected_score"], 27 * 3)

    def test_multiple_oops_stack_and_blueprint_does_not_copy_passive_probability(self):
        state = d.GameState(300, [card(enchant="ENCHANT_LUCKY")],
                            jockers=[j("Oops! All 6s"), j("Oops! All 6s")],
                            lucky_money_denominator=15)
        result = self.score(state, [0])
        self.assertAlmostEqual(result["win_probability"], 0.8)
        self.assertAlmostEqual(result["expected_money"], 20 * 4 / 15)
        copied = replace(state, jockers=[j("Blueprint"), j("Oops! All 6s")])
        self.assertAlmostEqual(self.score(copied, [0])["win_probability"], 0.4)

    def test_misprint_exact_distribution_and_order_match_independent_outcome_oracle(self):
        state = d.GameState(600, [card()], jockers=[
            j("Misprint", id="m1"), j("Cavendish"), j("Misprint", id="m2")])
        scores = [16 * ((1 + x) * 3 + y) for x, y in product(range(24), repeat=2)]
        stats = self.score(state, [0])
        self.assertAlmostEqual(stats["expected_score"], sum(scores) / len(scores))
        self.assertAlmostEqual(stats["win_probability"], sum(x >= 600 for x in scores) / len(scores))
        self.assertEqual((stats["minimum_score"], stats["maximum_score"]), (min(scores), max(scores)))
        self.assertEqual(stats["random_mult_processings"], 2)

    def test_hypergeometric_probability_matches_combinations_and_unknown_is_not_zero(self):
        deck = [card(14, i % 4) for i in range(4)] + [card(2, i % 4) for i in range(43)]
        for draws in (1, 2, 5, 47, 99):
            n = min(draws, 47)
            oracle = 1 - (comb(43, n) / comb(47, n) if n <= 43 else 0)
            self.assertAlmostEqual(d.deck_chance(d.GameState(0, [], deck=deck), draws, level=14), oracle)
        with self.assertRaises(d.Error):
            d.deck_chance(d.GameState(0, [], deck=[d.Card("unknown", 0, 0)]), 1, level=14)

    def test_discard_uses_hands_budget_and_known_probability(self):
        cards = [card(11), card(11, 1), card(2, 2), card(2, 3), card(14), card(13, 3)]
        state = d.GameState(300, cards, discard=2,
                            deck=[card(11, 2), card(2, 1), card(3), card(4)])
        last = d.decide_blind(state)
        self.assertEqual(last["action"]["type"], "DISCARD_CARDS")
        self.assertAlmostEqual(last["discard_rank_completion_probability"], 5 / 6)
        pace = d.decide_blind(replace(state, hands=4))
        self.assertEqual(pace["action"]["type"], "DISCARD_CARDS")
        self.assertEqual(pace["decision_context"]["current_play_pace_probability"],1)
        ctx=pace['decision_context']
        self.assertGreaterEqual(ctx['discard_model_clearance'],ctx['play_model_clearance']-1e-12)
        rare = replace(state, hands=2, deck=[card(11)] + [card(3, i % 4) for i in range(46)])
        result = d.decide_blind(rare)
        self.assertEqual(result["action"]["type"], "DISCARD_CARDS")
        self.assertAlmostEqual(result["discard_rank_completion_probability"],len(result["action"]["targets"]) / 47)
        self.assertIsNone(result["decision_context"]["discard_probability_floor"])
        unknown = d.decide_blind(replace(state, hands=2, deck=[d.Card("hidden", 0, 0)]))
        self.assertEqual(unknown["action"]["type"], "PLAY_CARDS")
        self.assertIsNone(unknown["discard_rank_completion_probability"])
        self.assertEqual(unknown["decision_context"]["discard_reason"], "remaining_deck_distribution_unknown")

    def test_fewest_cards_does_not_choose_high_card_when_no_play_wins(self):
        state = d.GameState(10000, [card(), card(14, 1)])
        result = d.decide_blind(state, fewest_cards=True)
        self.assertEqual(result["evaluation"]["hand"], "Pair")
        self.assertEqual(len(result["action"]["targets"]), 2)

    def test_permanent_chips_survive_stone_and_strength(self):
        stone = d.GameState(0, [d.Card("stone", 2, 7, enchant="ENCHANT_STONE")])
        self.assertEqual(self.score(stone, [0])["expected_score"], 5 + 50 + 7)
        state = d.GameState(0, [d.Card("nine", 9, 16)],
                            items=[d.Item("strength", effect="ITEM_STRENGTH")])
        self.assertEqual(d.evaluate(state, [0], item=0, lucky_first=0)["evaluation"]["expected_score"], 5 + 10 + 7)
        known = d.GameState(0, [d.Card("stone", 13, 7, nipe=0, enchant="ENCHANT_STONE")],
                            items=[d.Item("justice", effect="ITEM_GLASS")])
        self.assertEqual(d.evaluate(known, [0], item=0, lucky_first=0)["evaluation"]["expected_score"], 44)
        hidden = replace(known, cards_in_hand=[replace(known.cards_in_hand[0], level=2, nipe=255)])
        with self.assertRaises(d.Error):
            d.evaluate(hidden, [0], item=0, lucky_first=0)

    def test_business_card_expected_income_and_money_dependent_rejection(self):
        state = d.GameState(0, [card(13, seal="SEAL_RED")], jockers=[j("Business Card")])
        self.assertEqual(self.score(state, [0])["expected_money"], 2)
        state.jockers.append(j("Oops! All 6s"))
        self.assertEqual(self.score(state, [0])["expected_money"], 4)
        state.jockers.append(j("Bull"))
        with self.assertRaises(d.Error):
            self.score(state, [0])

    def test_rank_groups_can_coexist_with_flush_or_four_fingers_straight(self):
        flush = d.GameState(0, [card(2), card(2), card(3), card(4), card(5)],
                           jockers=[j("Jolly Joker")])
        stats = self.score(flush, list(range(5)))
        self.assertEqual(stats["hand"], "Flush")
        self.assertEqual(stats["expected_score"], (35 + 2 + 2 + 3 + 4 + 5) * (4 + 8))
        straight = d.GameState(0, [card(2), card(3, 1), card(4, 2), card(5, 3), card(2, 2)],
                              jockers=[j("Four Fingers"), j("Jolly Joker")])
        stats = self.score(straight, list(range(5)))
        self.assertEqual(stats["hand"], "Straight")
        self.assertEqual(stats["mult"], 12)

    def test_four_fingers_straight_flush_uses_union_of_different_subsets(self):
        state = d.GameState(0, [card(2), card(3), card(4), card(5, 1), card(8)],
                           jockers=[j("Four Fingers")])
        stats = self.score(state, list(range(5)))
        self.assertEqual(stats["hand"], "Straight Flush")
        self.assertEqual(stats["scored_processings"], 5)
        self.assertEqual(stats["expected_score"], (100 + 2 + 3 + 4 + 5 + 8) * 8)

    def test_awarded_score_rounds_each_outcome_before_taking_expectation(self):
        state = d.GameState(10.25, [card(2, edit="EDIT_POLYCHROME")])
        stats = self.score(state, [0])
        self.assertEqual(stats["expected_score"], 10.5)
        self.assertEqual(stats["expected_awarded_score"], 10)
        self.assertEqual(stats["win_probability"], 0)
        random = replace(state, jockers=[j("Misprint")])
        # The edition is on the playing card: random Joker Mult comes later.
        scores = [7 * (1.5 + x) for x in range(24)]
        result = self.score(random, [0])
        self.assertAlmostEqual(result["expected_awarded_score"], sum(int(x) for x in scores) / 24)
        boundary = d.GameState(39, [d.Card("five", 5, 5)],
                               jockers=[d.Jocker("factor", xmult=3.9)])
        self.assertEqual(self.score(boundary, [0])["expected_awarded_score"], 39)
        self.assertEqual(self.score(boundary, [0])["win_probability"], 1)
        full = d.GameState(0, [card()], max_jokers=2,
                           jockers=[j("Joker Stencil"), j("Joker Stencil")])
        self.assertEqual(self.score(full, [0])["expected_score"], 16 * 2 * 2)
class SpaceJokerTests(unittest.TestCase):
    def score(self, state, **kwargs):
        return d.evaluate(state, [0], **kwargs)["evaluation"]

    def test_space_joint_chips_and_mult_are_not_independent_averages(self):
        state = d.GameState(40, [card()], jockers=[j("Space Joker")])
        before = asdict(state)
        stats = self.score(state)
        self.assertEqual(stats["expected_score"], .75 * 16 + .25 * 52)
        self.assertEqual(stats["expected_awarded_score"], 25)
        self.assertEqual(stats["win_probability"], .25)
        self.assertEqual((stats["minimum_score"], stats["maximum_score"]), (16, 52))
        self.assertEqual(stats["hand_level_upgrade_trials"], 1)
        self.assertEqual(stats["expected_hand_level_upgrades"], .25)
        self.assertEqual(stats["score_components_scope"], "conditioned_on_minimum_hand_level_upgrades")
        self.assertEqual(asdict(state), before)

    def test_copied_space_trials_follow_each_current_order(self):
        state = d.GameState(100, [card()], jockers=[
            j("Space Joker"), j("Blueprint"), j("Space Joker")])
        stats = self.score(state)
        scores = [(16 + 10 * k) * (1 + k) for k in range(4)]
        weights = [comb(3, k) * .25 ** k * .75 ** (3 - k) for k in range(4)]
        self.assertEqual(stats["hand_level_upgrade_trials"], 3)
        self.assertAlmostEqual(stats["expected_score"], sum(p * s for p, s in zip(weights, scores)))
        self.assertAlmostEqual(stats["win_probability"], sum(p for p, s in zip(weights, scores) if s >= 100))
        # Blueprint last has no target, so the swap leaves two Space trials.
        swapped = self.score(state, swap_first=1, swap_second=2)
        self.assertEqual(swapped["hand_level_upgrade_trials"], 2)
        brain = replace(state, jockers=[j("Space Joker"), j("Brainstorm")])
        self.assertEqual(self.score(brain)["hand_level_upgrade_trials"], 2)

    def test_heterogeneous_odds_and_oops_probability_saturation(self):
        state = d.GameState(100, [card()], jockers=[
            j("Space Joker", amount=4), j("Space Joker", amount=2)])
        stats = self.score(state)
        self.assertEqual(stats["expected_score"], .375 * 16 + .5 * 52 + .125 * 108)
        self.assertEqual(stats["win_probability"], .125)
        self.assertEqual(stats["expected_hand_level_upgrades"], .75)
        half = self.score(replace(state, jockers=state.jockers + [j("Oops! All 6s")]))
        self.assertEqual(half["win_probability"], .5)
        self.assertEqual(half["minimum_hand_level_upgrades"], 1)
        self.assertEqual((half["minimum_score"], half["maximum_score"]), (52, 108))
        certain = self.score(replace(state, jockers=state.jockers + [j("Oops! All 6s"), j("Oops! All 6s")]))
        self.assertEqual(certain["expected_score"], 108)
        self.assertEqual(certain["win_probability"], 1)
        self.assertEqual(certain["minimum_hand_level_upgrades"], 2)

    def test_space_with_lucky_misprint_rounding_and_held_gold(self):
        state = d.GameState(200, [card(enchant="ENCHANT_LUCKY", seal="SEAL_RED"),
                                  card(2, 1, enchant="ENCHANT_GOLD")],
                            jockers=[j("Space Joker"), j("Misprint", amount=3),
                                     d.Jocker("factor", xmult=1.5)])
        outcomes = []
        for gain, p_gain in ((0, .75), (1, .25)):
            for misprint, hits in product(range(4), range(3)):
                weight = p_gain / 4 * comb(2, hits) * .2 ** hits * .8 ** (2 - hits)
                score = (27 + 10 * gain) * ((1 + gain + misprint) * 1.5 + 30 * hits)
                outcomes.append((weight, score))
        stats = self.score(state)
        self.assertAlmostEqual(stats["expected_score"], sum(p * s for p, s in outcomes))
        self.assertAlmostEqual(stats["expected_awarded_score"], sum(p * floor(s) for p, s in outcomes))
        win = sum(p for p, s in outcomes if floor(s) >= 200)
        self.assertAlmostEqual(stats["win_probability"], win)
        self.assertAlmostEqual(stats["expected_money"], 2 + 3 * win)

    def test_planet_prep_and_observed_level_stack_without_mutation(self):
        state = d.GameState(100, [card()], poker_hands={"HIGH_CARD": 2},
                            jockers=[j("Space Joker"), j("Constellation", xmult=1.2)],
                            items=[d.Item("pluto", effect="ITEM_PLANET")])
        stats = self.score(state, item=0)
        self.assertAlmostEqual(stats["expected_score"], (.75 * 108 + .25 * 184) * 1.3)
        self.assertEqual(state.poker_hands, {"HIGH_CARD": 2})
        self.assertEqual(state.jockers[1].xmult, 1.2)

    def test_invalid_denominator_and_level_overflow_fail(self):
        for amount in (0, .5):
            with self.subTest(amount=amount), self.assertRaises(d.Error):
                self.score(d.GameState(1, [card()], jockers=[j("Space Joker", amount=amount)]))
        with self.assertRaises(d.Error):
            self.score(d.GameState(1, [card()], poker_hands={"HIGH_CARD": 32767},
                                   jockers=[j("Space Joker")]))

class FortuneTellerTests(unittest.TestCase):
    def test_current_run_count_and_blueprint_copy_the_same_bonus(self):
        state=d.GameState(100,[card()],tarot_usage=5,jockers=[j("Fortune Teller")])
        self.assertEqual(d.evaluate(state,[0])["evaluation"]["expected_score"],96)
        copied=replace(state,jockers=[j("Blueprint"),j("Fortune Teller")])
        self.assertEqual(d.evaluate(copied,[0])["evaluation"]["expected_score"],176)
        self.assertEqual(d.evaluate(replace(state,tarot_usage=0),[0])["evaluation"]["expected_score"],16)

    def test_tarot_prep_increments_before_score_and_planets_spectrals_do_not(self):
        state=d.GameState(100,[card()],money=4,tarot_usage=5,jockers=[j("Fortune Teller")])
        cases=(("ITEM_HERMIT",{},112),("ITEM_PLANET",{},182),("ITEM_BLACK_HOLE",{},182),
               ("ITEM_RED_SEAL",{"lucky_first":0},162),
               ("ITEM_GOLD_SEAL",{"lucky_first":0},96))
        for effect,kwargs,score in cases:
            with self.subTest(effect=effect):
                prepared=replace(state,items=[d.Item("item",effect=effect)])
                stats=d.evaluate(prepared,[0],item=0,**kwargs)["evaluation"]
                self.assertEqual(stats["expected_score"],score)
                self.assertEqual(stats["permanent_mult"],1 if effect=="ITEM_HERMIT" else 0)
        self.assertEqual(state.tarot_usage,5)

    def test_lucky_tarot_and_copies_use_the_updated_count_in_each_outcome(self):
        state=d.GameState(200,[card()],tarot_usage=5,jockers=[j("Fortune Teller")],
                          items=[d.Item("magician",effect="ITEM_LUCKY_TWO")])
        stats=d.evaluate(state,[0],item=0,lucky_first=0)["evaluation"]
        self.assertEqual(stats["expected_score"],.8*112+.2*432)
        self.assertAlmostEqual(stats["win_probability"],.2)
        self.assertEqual(stats["permanent_mult"],1)
        copied=replace(state,jockers=[j("Blueprint"),j("Fortune Teller")],
                       items=[d.Item("hermit",effect="ITEM_HERMIT")])
        stats=d.evaluate(copied,[0],item=0)["evaluation"]
        self.assertEqual(stats["expected_score"],208)
        self.assertEqual(stats["permanent_mult"],1)

IDS = count()

