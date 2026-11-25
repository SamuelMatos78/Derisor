"""Analytic probabilities and independent native response controls."""
from copy import deepcopy
from unittest.mock import patch
import unittest

from Buyer.connections import favorable_encounter, links
from Buyer.model import normalize, candidate
from Buyer.response import ResponseEvaluator, aggregate_round
from Buyer.purchase import analyze_shop
from Buyer.evaluate import _native
from itertools import combinations
import derrisor as d
from tests.test_buyer import state,card,owned,offer


class ConnectionMathTests(unittest.TestCase):
    def test_two_draws_without_replacement_are_not_the_iid_formula(self):
        groups=[{'weight':1,'favorable':[1,0,0,0]}]
        self.assertEqual(favorable_encounter(groups,2),.5)
        self.assertEqual(favorable_encounter(groups,2,replacement=True),.4375)
        mixed=[{'weight':.5,'favorable':[1,0]},{'weight':.5,'favorable':[0,0]}]
        self.assertEqual(favorable_encounter(mixed,2),.5)
        self.assertEqual(favorable_encounter([{'weight':1,'favorable':[.5,0]}],2),.5)

    def test_empirical_convolution_and_unused_hand_dollars(self):
        r=aggregate_round([0,100],2,100)
        self.assertEqual(r,{'clear':.75,'unused_hands':.5,'hands_used':1.5,'expected_score':75,'capped_utility':.75})
        self.assertEqual(aggregate_round([60],4,100)['unused_hands'],2)
        s=state([card()],hands_left=4,target_score=25,economy={'dollars_per_unused_hand':2})
        s['buyer']['max_rounds']=1
        r=ResponseEvaluator().evaluate(normalize(s),formation=False)
        self.assertEqual(r['expected_hands_used_next_blind'],2)
        self.assertEqual(r['expected_unused_hand_income'],4)
        s['economy']['dollars_per_unused_hand']=0
        self.assertEqual(ResponseEvaluator().evaluate(normalize(s),formation=False)['expected_unused_hand_income'],0)

    def test_added_card_inclusion_is_one_in_fifty_three(self):
        s=state([card(2,i%4) for i in range(52)],target_score=10)
        s['buyer']['exact_limit']=0
        c=normalize(s);e=ResponseEvaluator();e.evaluate(c,formation=False)
        improved=candidate(c,{'id':'ace','name':'Ace','kind':'Playing Card','cost':1,'rank_id':14,'suit':'Hearts'})
        r=e.evaluate(improved,formation=False)
        self.assertAlmostEqual(r['model_clear_probability_interval'][0],1/53)
        self.assertEqual(e.suppressed['added_card_inclusion_strata'],1)

    def test_native_money_sensitivity_and_equivalent_non_money_inputs(self):
        s=state(jokers=[owned(effect='JOCKER_MONEY_CHIPS',amount=2)],money=10)
        c=normalize(s);e=ResponseEvaluator();a=e.evaluate(c,formation=False)
        lower=deepcopy(c);lower['money']=2;b=e.evaluate(lower,formation=False)
        self.assertEqual(a['mean_score_per_played_hand'],36)
        self.assertEqual(b['mean_score_per_played_hand'],20)
        c=normalize(state());e=ResponseEvaluator();a=e.evaluate(c,formation=False)
        c['money']-=5;b=e.evaluate(c,formation=False)
        self.assertEqual(a['mean_score_per_played_hand'],b['mean_score_per_played_hand'])
        self.assertGreater(e.suppressed['equivalent_native_inputs'],0)
        self.assertNotEqual(a['terminal_cash'],b['terminal_cash'])

    def test_remaining_deck_and_discard_resources_are_not_zeroed_in_c(self):
        cards=[card(2,i%4) for i in range(52)]
        for effect,amount,discards,expected in [('JOCKER_DECK_CHIPS',2,3,109),
                ('JOCKER_DISCARD_CHIPS',30,3,97),('JOCKER_NO_DISCARD_MULT',20,3,7),
                ('JOCKER_NO_DISCARD_MULT',20,0,147)]:
            c=normalize(state(cards,jokers=[owned(effect=effect,amount=amount)],discards_left=discards))
            self.assertEqual(ResponseEvaluator().evaluate(c,formation=False)['mean_score_per_played_hand'],expected)

    def test_legacy_trajectory_verification_is_an_explicit_control(self):
        s=state(offers=[offer(price=2,mult=4)]);s['buyer']['live_execution']=True
        fast=analyze_shop(s);self.assertIsNone(fast['native_finalist_verification'])
        s['buyer']['verify_native']=True;checked=analyze_shop(s)
        self.assertEqual(fast['recommended'],checked['recommended'])
        self.assertTrue(checked['native_finalist_verification']['plans'][0]['eligible'])

    def test_fresh_throwback_uses_public_skips_instead_of_assuming_a_new_run(self):
        from Buyer.model import joker
        s=state();s['skips']=3;c=normalize(s)
        changed=candidate(c,{'id':'throw','name':'Throwback','kind':'Joker','cost':2})
        self.assertEqual(joker(changed['jokers'][0],changed['deck'],changed['raw'],fresh=True).xmult,1.75)

    def test_troubadour_and_merry_andy_change_both_resources_and_card_limit(self):
        s=state(hands_left=4,discards_left=3,hand_limit=8)
        s['shop_analysis']={'next_blind':{'base_hands':4,'base_discards':3}}
        base=normalize(s)
        for name,hands,discards,size in [('Troubadour',3,3,10),('Merry Andy',4,6,7)]:
            changed=candidate(base,{'id':'resource','name':name,'kind':'Joker','cost':2,'sell_value':1})
            self.assertEqual((changed['hands'],changed['discards'],changed['hand_size']),(hands,discards,size))
            self.assertEqual(changed['analysis']['next_blind']['base_hands'],hands)
            self.assertEqual(changed['analysis']['next_blind']['base_discards'],discards)
            sold=candidate(changed,{'id':'plain','name':'Joker','kind':'Joker','cost':2,'sell_value':1},sell='resource')
            self.assertEqual((sold['hands'],sold['discards'],sold['hand_size']),(4,3,8))
        self.assertEqual((base['hands'],base['discards'],base['hand_size']),(4,3,8))

    def test_connection_edges_do_not_add_fixed_score_bonuses(self):
        self.assertIn('BENEFITS_FROM',links({'name':'Baron'},{'name':'Mime'}))
        self.assertIn('SCALES_WITH',links({'name':'Constellation'},{'name':'Planet'}))
        s=state(offers=[offer(price=2,mult=4),offer(price=2,xmult=3)])
        original=deepcopy(s);a=analyze_shop(s)
        s['buyer']['connection_priority']=False;s['buyer']['response_cache']=False
        b=analyze_shop(s)
        self.assertEqual(a['recommended'],b['recommended'])
        self.assertEqual(a['buylist'][0]['prediction']['mean_score_per_played_hand'],b['buylist'][0]['prediction']['mean_score_per_played_hand'])
        self.assertEqual(original['money'],s['money'])

    def test_live_forecasts_do_not_value_an_unexecutable_deferred_tarot(self):
        s=state();s['buyer']['live_execution']=True
        with self.assertRaisesRegex(ValueError,'not executable'):
            candidate(normalize(s),{'id':'hanged','name':'The Hanged Man','kind':'Tarot','cost':3})

    def test_declared_decay_is_evaluated_on_the_same_current_deal_distribution(self):
        s=state([card(14),card(13)],jokers=[{'id':'pop','name':'Popcorn','visible_properties':{'mult':20}}])
        s['buyer'].update(max_rounds=3,future_targets=[100,100,100])
        r=ResponseEvaluator().evaluate(normalize(s),formation=False)
        self.assertEqual(r['horizon_mean_score_per_hand'],[325.5,263.5,201.5])

    def test_raised_fist_keeps_the_exhaustive_held_card_optimum_after_a_flat_baseline(self):
        s=state([card(rank,i%4) for i,rank in enumerate((2,3,4,5,7,10,13,14))],hand_limit=8)
        c=normalize(s);e=ResponseEvaluator();e.evaluate(c,formation=False)
        changed=candidate(c,{'id':'fist','name':'Raised Fist','kind':'Joker','cost':5,'sell_value':2})
        response=e.evaluate(changed,formation=False)
        native=_native(changed,changed['deck'],[],1,0,changed['target'])
        control=max(d.evaluate(native,list(slots))['evaluation']['expected_awarded_score']
                    for n in range(1,6) for slots in combinations(range(8),n))
        self.assertEqual(response['mean_score_per_played_hand'],control)


if __name__=='__main__':unittest.main()
