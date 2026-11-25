"""Independent finite-population controls and editable purchase policies."""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from itertools import combinations, permutations
from math import comb
from unittest.mock import patch
import json
import unittest

import derrisor as d
from Buyer.model import normalize, candidate, ROOT
from Buyer.priorities import identify, register, RULES, safe, planet_preference
from Buyer.purchase import analyze_shop
from Buyer.connections import interaction
from Buyer.context_graph import build_report
from tests.test_buyer import state, card, owned, offer


class DrawLawTests(unittest.TestCase):
    def fixture(self):
        return d.GameState(300,[card(11),card(11,1),card(2,2),card(2,3),card(14),card(13,3)],
            deck=[card(11,2),card(2,1),card(3),card(4)],hands=2,discard=2)

    def test_exact_conditional_law_matches_every_physical_combination(self):
        s=self.fixture();before=deepcopy(s)
        law=d.redraw_distribution(s,[4,5]);counts=Counter();mean=close=0
        for indices in combinations(range(len(s.deck)),2):
            probe=replace(s,cards_in_hand=s.cards_in_hand[:4]+[s.deck[i] for i in indices],
                deck=[c for i,c in enumerate(s.deck) if i not in indices],discard=1)
            score=d.decide(probe)['evaluation']
            counts[score['hand']]+=1
            mean+=min(s.target_score,score['expected_awarded_score'])
            close+=score['win_probability']
        self.assertAlmostEqual(sum(law['hand_probabilities'].values())+law['no_legal_play_probability'],1)
        self.assertAlmostEqual(law['hand_probabilities']['Full House'],5/6)
        self.assertAlmostEqual(law['hand_probabilities']['Two Pair'],1/6)
        self.assertAlmostEqual(law['expected_capped_score'],mean/6)
        self.assertAlmostEqual(law['closure_probability'],close/6)
        self.assertEqual(s,before)

    def test_capped_expectation_integrates_random_score_before_truncation(self):
        lucky=card(14,0,enchant='ENCHANT_LUCKY')
        s=d.GameState(100,[lucky,card(2)],deck=[card(3)],hands=1,discard=1,required_play_count=1)
        law=d.redraw_distribution(s,[1])
        # Lucky ace: 16 with probability 4/5; 336 with probability 1/5.
        self.assertAlmostEqual(law['expected_capped_score'],.8*16+.2*100)
        self.assertAlmostEqual(law['closure_probability'],.2)

    def test_duplicate_copies_keep_hypergeometric_mass_and_reduce_work(self):
        s=replace(self.fixture(),deck=[replace(card(11,2),id='a'+str(i)) for i in range(40)]+[card(4)])
        law=d.redraw_distribution(s,[4,5],class_limit=2)
        self.assertEqual(law['class_outcomes'],2)
        self.assertAlmostEqual(law['hand_probabilities']['Four of a Kind'],comb(40,2)/comb(41,2))
        self.assertAlmostEqual(law['hand_probabilities']['Full House'],40/comb(41,2))
        altered=replace(s,deck=[card(4),card(5)])
        self.assertNotEqual(law,d.redraw_distribution(altered,[4,5]))

    def test_unknown_is_not_absent_or_a_standard_deck(self):
        s=replace(self.fixture(),deck=[d.Card('hidden',0,0),card(11)])
        with self.assertRaises(d.Error):d.redraw_distribution(s,[5])
        short=d.redraw_distribution(replace(s,deck=[card(11)]),[4,5])
        self.assertEqual(short['class_outcomes'],1)
        self.assertAlmostEqual(sum(short['hand_probabilities'].values()),1)

    def test_repeated_queries_and_deck_order_are_deterministic(self):
        s=self.fixture()
        a=d.redraw_distribution(s,[4,5]);b=d.redraw_distribution(s,[4,5])
        self.assertEqual(a,b)
        c=d.redraw_distribution(replace(s,deck=list(reversed(s.deck))),[4,5])
        for h,p in a['hand_probabilities'].items():self.assertAlmostEqual(p,c['hand_probabilities'][h])

    def test_flint_and_forbidden_types_change_the_actual_native_law(self):
        s=self.fixture();normal=d.redraw_distribution(s,[4,5])
        flint=d.redraw_distribution(replace(s,halve_hand_base=True),[4,5])
        self.assertLess(flint['expected_capped_score'],normal['expected_capped_score'])
        denied=d.redraw_distribution(replace(s,forbidden_hands=['FULL_HOUSE']),[4,5])
        self.assertEqual(denied['hand_probabilities']['Full House'],0)
        with self.assertRaises(d.Error):d.redraw_distribution(replace(s,required_card_slots=[0]),[4,5])

    def test_unobserved_noncommutative_held_order_is_explicitly_unsupported(self):
        s=self.fixture()
        s.cards_in_hand[0]=replace(s.cards_in_hand[0],enchant='ENCHANT_STEEL')
        s.jockers=[d.Jocker('moon',effect='JOCKER_HELD_LEVEL_MULT',amount=13,level=12)]
        with self.assertRaises(d.Error):d.redraw_distribution(s,[5])
        s.jockers=[d.Jocker('baron',effect='JOCKER_HELD_LEVEL_XMULT',amount=1.5,level=13)]
        self.assertTrue(d.redraw_distribution(s,[5])['exact'])

    def test_certain_win_and_sustainable_pace_preserve_discards(self):
        s=self.fixture()
        self.assertEqual(d.decide_blind(replace(s,target_score=10,hands=1))['action']['type'],'PLAY_CARDS')
        for target,hands in ((100,4),(400,5)):
            result=d.decide_blind(replace(s,target_score=target,hands=hands));ctx=result['decision_context']
            if result['action']['type']=='DISCARD_CARDS':
                self.assertGreaterEqual(ctx['discard_model_clearance'],ctx['play_model_clearance']-1e-12)

    def test_45000_points_with_five_hands_is_progress_worth_playing(self):
        s=d.GameState(100000,[d.Card('strong',2,44995,0),card(3,1)],hands=5,discard=4,
            deck=[card(r,r%4) for r in (4,5,6,7,8)])
        result=d.decide_blind(s)
        self.assertEqual(result['evaluation']['expected_awarded_score'],45000)
        self.assertEqual(result['action']['type'],'PLAY_CARDS')

    def test_straight_is_impossible_when_missing_ranks_are_absent(self):
        s=replace(self.fixture(),deck=[card(11),card(2),card(2,1)])
        law=d.redraw_distribution(s,[4,5])
        self.assertEqual(law['hand_probabilities']['Straight'],0)
        self.assertGreater(law['hand_probabilities']['Full House'],0)


class OrderEquivalenceTests(unittest.TestCase):
    def test_bonus_foil_and_red_seals_do_not_introduce_mult_order(self):
        cards=[card(r,i%4,enchant='ENCHANT_BONUS',edit='EDIT_FOIL',seal='SEAL_RED') for i,r in enumerate((2,3,4,5,6))]
        s=d.GameState(10000,cards)
        scores={d.evaluate(s,list(order))['evaluation']['expected_awarded_score'] for order in permutations(range(5))}
        self.assertEqual(len(scores),1)

    def test_duplicate_stochastic_cards_preserve_order_sensitive_score_law(self):
        cards=[card(11,0,enchant='ENCHANT_LUCKY') for _ in range(3)]+[card(11,0,enchant='ENCHANT_GLASS')]
        s=d.GameState(1000000000,cards,jockers=[d.Jocker('chad',effect='JOCKER_FIRST_CARD_RETRIGGER',amount=2)])
        key=lambda v:(v['win_probability'],v['permanent_mult'],v['expected_money'],v['expected_awarded_score'])
        control=max((d.evaluate(s,list(p))['evaluation'] for p in permutations(range(4))),key=key)
        result=d.decide(s)['evaluation']
        for k in ('expected_awarded_score','expected_money','win_probability'):self.assertAlmostEqual(result[k],control[k])


class PriorityTests(unittest.TestCase):
    def hermit(self,money,price,**policies):
        config=normalize(state(money=money,buyer={'policies':policies}))
        return identify(dict(id='h',name='The Hermit',kind='Tarot',cost=price),config)

    def test_hermit_economics_cap_and_configured_profit(self):
        self.assertTrue(self.hermit(10,3)['buy'])
        self.assertFalse(self.hermit(5,3)['buy'])
        capped=self.hermit(100,21)
        self.assertEqual(capped['gain'],20);self.assertEqual(capped['net_return'],-1)
        self.assertFalse(capped['buy'])
        self.assertFalse(self.hermit(40,20)['buy'])
        self.assertTrue(self.hermit(40,20,hermit_positive_return=False)['buy'])

    def test_hermit_skips_candidate_score_and_future_projection(self):
        from Buyer.response import ResponseEvaluator
        real=ResponseEvaluator.evaluate;calls=[]
        def counted(evaluator,config,**kwargs):
            calls.append(config['money']);return real(evaluator,config,**kwargs)
        s=state(money=25,offers=[dict(id='h',name='The Hermit',kind='Tarot',cost=3)])
        with patch.object(ResponseEvaluator,'evaluate',counted):r=analyze_shop(s)
        self.assertEqual(calls,[25]);self.assertEqual(r['recommended'],'h')
        self.assertEqual(r['coverage']['score_checks_avoided'],1)
        self.assertFalse(r['reroll']['recommended'])

    def test_priority_cannot_bypass_slots_or_affordability(self):
        h=dict(id='h',name='The Hermit',kind='Tarot',cost=3)
        r=analyze_shop(state(offers=[h],consumable_limit=0))
        self.assertEqual(r['recommended'],'save')
        v=dict(id='g',name='Grabber',kind='Voucher',cost=10)
        self.assertEqual(analyze_shop(state(money=0,offers=[v]))['recommended'],'save')

    def test_voucher_resources_and_real_deck_hand_size_benefit_differ(self):
        config=normalize(state([card(2),card(2,1),card(3),card(3,1),card(4)],hand_limit=3,hands_left=2))
        grab=dict(id='g',name='Grabber',kind='Voucher',cost=10)
        paint=dict(id='p',name='Paint Brush',kind='Voucher',cost=10)
        a=candidate(config,grab);b=candidate(config,paint)
        self.assertEqual((a['hands'],a['hand_size']),(3,3))
        with_base=deepcopy(config);with_base['analysis']['next_blind']={'base_hands':2}
        self.assertEqual(candidate(with_base,grab)['analysis']['next_blind']['base_hands'],3)
        self.assertEqual((b['hands'],b['hand_size']),(2,4))
        self.assertGreater(identify(paint,config)['probability_gain']['TWO_PAIR'],0)
        saturated=normalize(state([card(2)],hand_limit=1))
        self.assertFalse(identify(paint,saturated)['buy'])

    def test_simple_synergy_uses_current_native_math_without_trajectory_simulation(self):
        s=state(jokers=[owned(mult=10)],offers=[offer(effect='JOCKER_FLAT_CHIPS',amount=100)])
        with patch('Buyer.evaluate.simulate',side_effect=AssertionError('future trajectory is unnecessary')):
            report=analyze_shop(s)
        self.assertEqual(report['buylist'][0]['action'],'buy')
        self.assertTrue(report['buylist'][0]['relations']['edges'])

    def test_progression_requiring_an_impossible_pattern_does_not_get_a_bonus(self):
        runner=dict(id='runner',name='Runner',kind='Joker',cost=4,sell_value=1)
        impossible=state([card(2),card(2,1),card(11),card(11,1)],hand_limit=4,offers=[runner])
        viable=state([card(r,i%4) for i,r in enumerate((2,3,4,5,6))],hand_limit=5,offers=[runner])
        self.assertEqual(analyze_shop(impossible)['recommended'],'save')
        self.assertEqual(analyze_shop(viable)['recommended'],'runner')

    def test_replacement_cannot_discard_an_important_multiplier_for_potential(self):
        stencil=dict(id='stencil',name='Joker Stencil',sell_value=0,visible_properties={'x_mult':5})
        neutral=offer(price=1,mult=0)
        report=analyze_shop(state(jokers=[stencil],offers=[neutral]))
        self.assertEqual(report['recommended'],'save')
        self.assertIn('current scoring capacity loss',report['excluded'][0]['reasons'])

    def test_registration_adds_a_rule_without_changing_purchase(self):
        size=len(RULES)
        try:
            @register('my-item',priority=900)
            def rule(row,config):return dict(buy=False,value=0,reason='local block')
            r=analyze_shop(state(offers=[offer(name='my-item',mult=100)]))
            self.assertEqual(r['recommended'],'save')
            self.assertEqual(r['policies'][r['excluded'][0]['id']]['rule'],'my-item')
        finally:del RULES[size:]

    def test_priority_cannot_falsely_declare_a_scoring_purchase_safe(self):
        size=len(RULES)
        try:
            @register('unsafe',priority=900)
            def rule(row,config):return dict(buy=True,value=100,reason='claimed gain',score_check=False)
            s=state(jokers=[dict(id='s',name='Joker Stencil',sell_value=0,visible_properties={'x_mult':5})],
                offers=[offer(name='unsafe',price=1,mult=0)])
            r=analyze_shop(s)
            self.assertEqual(r['recommended'],'save')
            self.assertIn('current scoring capacity loss',r['excluded'][0]['reasons'])
        finally:del RULES[size:]

    def test_general_graph_unchanged_and_match_context_contains_relevant_edges(self):
        source=ROOT/'human_data/buyer/synergies.json';before=source.read_bytes()
        config=normalize(state(jokers=[dict(id='a',name='Astronomer')],offers=[dict(id='c',name='Constellation',kind='Joker',cost=5)]))
        report=build_report(config,config['offers'])
        self.assertTrue(report['ranking'][0]['edges'])
        self.assertEqual(source.read_bytes(),before)
        score,_,polarity=interaction(dict(name='Burglar',kind='Joker'),dict(name='Banner',kind='Joker'),config)
        self.assertEqual(polarity,'repel');self.assertLess(score,0)

    def test_survival_rejects_loss_but_fewer_hands_is_not_score_loss(self):
        config=normalize(state())
        base=dict(clear_probability_interval=[1,1],mean_score_per_played_hand=100,mean_round_score=200)
        self.assertFalse(safe(config,config,{**base,'clear_probability_interval':[.5,1]},base)[0])
        self.assertFalse(safe(config,config,{**base,'mean_score_per_played_hand':10},base)[0])
        uncertain={**base,'clear_probability_interval':[0,1],'model_clear_probability_interval':[1,1]}
        self.assertFalse(safe(config,config,{**uncertain,'model_clear_probability_interval':[.5,1]},uncertain)[0])
        self.assertTrue(safe(config,config,{**base,'mean_round_score':110,'mean_score_per_played_hand':110},base)[0])

    def test_planet_bias_is_bounded_and_only_a_tie_break(self):
        c=normalize(state());row=dict(name='Uranus')
        self.assertEqual(planet_preference(row,c),1)
        c['levels']['TWO_PAIR']=10
        self.assertEqual(planet_preference(row,c),0)
        powerful=offer(price=3,xmult=100)
        s=state(offers=[dict(id='u',name='Uranus',kind='Planet',cost=3),powerful])
        self.assertEqual(analyze_shop(s)['recommended'],powerful['id'])


if __name__=='__main__':unittest.main()
