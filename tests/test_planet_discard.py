"""Exact occupancy, native score-resource math and recorded fatal decisions."""
from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
from itertools import combinations
from math import log
from pathlib import Path
import ctypes as C
import json,unittest

import derrisor as d
from Buyer.hand_stats import composition,rank_selection,TYPES
from Buyer.model import normalize,ROOT
from Buyer.response import ResponseEvaluator
from Buyer.strategy import interests,item_value
from Buyer.purchase import analyze_shop
from Buyer.market import analyze_pack
from pairplay.catalog import state_from_dict
from tests.test_buyer import card,state
from tests import test_refactor as refactor


def oracle(future,current,redraw,hands,discards,bins=64):
    def key(v):return (round(v[0],12),-round(v[1],12),-round(v[2],12),-round(v[3],12))
    def mix(law,fn):return tuple(sum(p*fn(b)[i] for b,p in law.items()) for i in range(4))
    def add(v,h=0,d=0):return (v[0],v[1],v[2]+h,v[3]+d)
    def play(h,d,r,b):return add(value(h-1,d,max(0,r-b)),h=1)
    def observed(h,d,r,b):
        p=play(h,d,r,b)
        return max((p,add(value(h,d-1,r),d=1)),key=key) if d else p
    @lru_cache(None)
    def value(h,d,r):
        if not r:return (1,0,0,0)
        if not h:return (0,r,0,0)
        return mix(future,lambda b:observed(h,d,r,b))
    return mix(current,lambda b:play(hands,discards,bins,b)),add(mix(redraw,lambda b:observed(hands,discards-1,bins,b)),d=1)


class NativeResources(unittest.TestCase):
    def test_numeric_dp_matches_independent_finite_resource_oracle(self):
        lib=d._lib();fn=lib.score_resource_comparison;p=C.POINTER(C.c_double)
        fn.argtypes=[p,p,p,C.c_int,C.c_int,p];fn.restype=C.c_bool
        laws=[({0:.5,32:.25,64:.25},{32:1},{0:.25,64:.75}),
              ({16:.2,48:.8},{48:1},{0:.5,64:.5}),
              ({0:.8,64:.2},{0:.4,64:.6},{0:.5,64:.5})]
        for future,current,redraw in laws:
            array=lambda law:(C.c_double*65)(*(law.get(i,0) for i in range(65)))
            for h in (1,2,3):
                for discards in (1,2,3):
                    out=(C.c_double*8)();self.assertTrue(fn(array(future),array(current),array(redraw),h,discards,out))
                    a,b=oracle(future,current,redraw,h,discards)
                    expected=[x for pair in zip(a,b) for x in pair]
                    for actual,wanted in zip(out,expected):self.assertAlmostEqual(actual,wanted,places=10)
        out=(C.c_double*8)()
        self.assertFalse(fn(array({0:.9}),array({64:1}),array({64:1}),2,2,out))

    def test_survival_wins_over_uncapped_score_and_more_discards_have_value(self):
        lib=d._lib();fn=lib.score_resource_comparison;p=C.POINTER(C.c_double)
        fn.argtypes=[p,p,p,C.c_int,C.c_int,p];fn.restype=C.c_bool
        array=lambda x:(C.c_double*65)(*(x.get(i,0) for i in range(65)))
        out=(C.c_double*8)()
        self.assertTrue(fn(array({0:.5,64:.5}),array({0:.4,64:.6}),array({0:.6,64:.4}),1,1,out))
        self.assertAlmostEqual(out[0],.6);self.assertAlmostEqual(out[1],.4)
        # Above-target score is capped: an enormous losing bet cannot buy safety.
        one=(C.c_double*8)();three=(C.c_double*8)()
        for n,target in ((1,one),(3,three)):
            self.assertTrue(fn(array({0:.5,64:.5}),array({32:1}),array({0:.5,64:.5}),2,n,target))
        self.assertGreater(three[0],one[0])

    def test_changing_boss_types_do_not_claim_stationary_continuation(self):
        base=refactor.DrawLawTests().fixture()
        for rule,scope in ((dict(forbid_repeat_hand_types=True),'dynamic_hand_types_one_draw_only'),
                           (dict(hand_type_commitment=True),'uncommitted_hand_type_one_draw_only')):
            r=d.decide_blind(replace(base,**rule));c=r['decision_context']
            self.assertEqual(c['discard_continuation_scope'],scope)
            self.assertNotIn('discard_resource_model',c)
            self.assertTrue(c['redraw_bound_available'])
            self.assertEqual(r['action']['type'],'DISCARD_CARDS')

    def test_eye_can_discard_when_every_current_type_is_forbidden(self):
        s=d.GameState(100,[card(14,0),card(2,1)],hands=2,discard=2,
            forbidden_hands=['HIGH_CARD'],forbid_repeat_hand_types=True,
            deck=[card(14,2),card(2,3)])
        r=d.decide_blind(s)
        self.assertEqual(r['action']['type'],'DISCARD_CARDS')
        mask=[x['slot'] for x in r['action']['targets']]
        hits=0
        for drawn in s.deck:
            held=[c for i,c in enumerate(s.cards_in_hand) if i not in mask]+[drawn]
            hits+=len({c.level for c in held})==1
        self.assertAlmostEqual(r['decision_context']['type_recovery_probability'],hits/len(s.deck))

    def test_one_hand_one_discard_matches_exact_physical_combinations(self):
        s=replace(refactor.DrawLawTests().fixture(),hands=1,discard=1)
        r=d.decide_blind(s);self.assertEqual(r['action']['type'],'DISCARD_CARDS')
        mask=[x['slot'] for x in r['action']['targets']]
        expected=d.redraw_distribution(s,mask)['closure_probability']
        best=max(d.redraw_distribution(s,list(mask))['closure_probability'] for n in range(1,6)
                 for mask in combinations(range(len(s.cards_in_hand)),n))
        self.assertAlmostEqual(r['decision_context']['discard_model_clearance'],expected)
        self.assertAlmostEqual(expected,best)

    def test_suit_aggregation_matches_physical_draws_and_random_score_tails(self):
        pool=[d.Card(f'p-{r}-{s}-{bonus}',r,(11 if r==14 else min(r,10))+bonus,s)
              for r in range(2,15) for s in range(4) for bonus in range(3)]
        cases=[(50,[card(8,1)],d.Jocker('hearts',effect='JOCKER_SCORED_SUIT_MULT',amount=10,level=0)),
               (25,[card(8,1)],d.Jocker('blood',effect='JOCKER_BLOODSTONE',amount=2,money_step=2)),
               (300,[card(r,0) for r in (10,11,12,13)]+[card(2,1)],
                d.Jocker('clubs',effect='JOCKER_SCORED_SUIT_MULT',amount=10,level=1))]
        for target,held,joker in cases:
            s=d.GameState(target,held,hands=1,discard=1,deck=pool,jockers=[joker])
            r=d.decide_blind(s);self.assertEqual(r['action']['type'],'DISCARD_CARDS')
            mask=[x['slot'] for x in r['action']['targets']];self.assertEqual(len(mask),1)
            physical=d.redraw_distribution(s,mask,class_limit=200)
            self.assertAlmostEqual(r['decision_context']['redraw_closure_probability_lower_bound'],physical['closure_probability'],places=10)

    def test_pace_is_evidence_not_an_unconditional_discard_veto(self):
        s=replace(refactor.DrawLawTests().fixture(),target_score=100,hands=4)
        r=d.decide_blind(s);c=r['decision_context']
        self.assertEqual(c['current_play_pace_probability'],1)
        self.assertEqual(r['action']['type'],'DISCARD_CARDS')
        self.assertGreaterEqual(c['discard_model_clearance'],c['play_model_clearance']-1e-12)
        self.assertLess(c['discard_model_hands'],c['play_model_hands'])

    def test_raised_fist_no_longer_locks_every_card_or_disables_discard(self):
        rows=json.loads((ROOT/'tests/fixtures/raised-fist-discard.json').read_text())
        for row in rows:
            s=state_from_dict(row['native_state']);before=deepcopy(s)
            r=d.decide_blind(s);c=r['decision_context']
            self.assertNotEqual(c['discard_reason'],'redraw_held_order_not_observed')
            self.assertEqual(r['evaluation']['expected_awarded_score'],row['previous']['evaluation']['expected_awarded_score'])
            self.assertEqual(r['action']['type'],'PLAY_CARDS' if row['source_line']==3498 else 'DISCARD_CARDS')
            self.assertTrue(c['redraw_bound_available']);self.assertEqual(s,before)

    def test_unknown_held_order_retains_a_certified_floor(self):
        s=refactor.DrawLawTests().fixture();s.cards_in_hand[0]=replace(s.cards_in_hand[0],enchant='ENCHANT_STEEL')
        s.jockers=[d.Jocker('moon',effect='JOCKER_HELD_LEVEL_MULT',amount=13,level=12)]
        s.target_score=10000
        r=d.decide_blind(s)
        self.assertTrue(r['decision_context']['redraw_bound_available'])
        self.assertNotEqual(r['decision_context']['discard_reason'],'redraw_held_order_not_observed')
        with self.assertRaises(d.Error):d.redraw_distribution(s,[5]) # No false claim of exact held order.

    def test_terminal_loss_dominance_does_not_lock_all_held_cards(self):
        s=d.GameState(1e9,[card(r,r%4) for r in range(2,10)],hands=1,discard=1,deck=[card(14)],
            jockers=[d.Jocker('fist',effect='JOCKER_RAISED_FIST'),
                     d.Jocker('ramen',effect='JOCKER_DISCARD_DECAY_XMULT',xmult=1.05,amount=.1)])
        r=d.decide_blind(s)
        self.assertEqual(r['evaluation']['win_probability'],0)
        self.assertEqual(r['action']['type'],'DISCARD_CARDS')
        self.assertEqual(r['decision_context']['discard_reason'],'last_hand_guaranteed_loss_without_discard')

    def test_rank_certificate_never_omits_a_conditional_multiplier_penalty(self):
        held=[card(r,(1,3,2)[i%3]) for i,r in enumerate((2,3,5,7,8,10,12,14))]
        pool=[card(2,0) for _ in range(31)]+[card(3,0)]
        s=d.GameState(2000,held,hands=1,discard=1,deck=pool,jockers=[
            d.Jocker('scale',xmult=50),d.Jocker('penalty',effect='JOCKER_IDOL',amount=.01,level=2,target='TARGET_HEARTS')])
        r=d.decide_blind(s)
        self.assertEqual(r['evaluation']['win_probability'],0)
        self.assertEqual(r['decision_context']['redraw_closure_probability_lower_bound'],0)


class PlanetStatistics(unittest.TestCase):
    def config(self,**kw):
        s=state([card(r,s) for r in range(2,15) for s in range(4)],hand_limit=8,hands_left=4,**kw)
        c=normalize(s);b=ResponseEvaluator().evaluate(c);return s,c,b

    def test_eight_card_probabilities_and_disjoint_rank_selection(self):
        _,c,b=self.config();i=interests(c,b)
        self.assertAlmostEqual(i['availability']['TWO_PAIR'],.4374085619446669)
        self.assertAlmostEqual(i['rank_selection']['HIGH_CARD'],.11208047326238543)
        self.assertAlmostEqual(sum(i['rank_selection'].values()),1)
        self.assertGreater(i['demand']['TWO_PAIR'],i['demand']['HIGH_CARD']*10)
        self.assertGreater(i['demand']['FULL_HOUSE'],i['demand']['HIGH_CARD']*10)

    def test_rank_selection_matches_physical_enumeration_on_modified_deck(self):
        deck=[card(r,n%4) for n,r in enumerate((2,2,2,3,3,4,5))]
        values={h:d.hand_base_value(h,1) for h in TYPES};law=composition(deck,5,{})
        actual=rank_selection(law['rank_patterns'],values);counts=dict.fromkeys(TYPES,0);total=0
        for selected in combinations(deck,5):
            available=d.available_hand_types(d.GameState(1,list(selected)))
            best=max((h for h in TYPES if h in available),key=values.get)
            counts[best]+=1;total+=1
        for h in TYPES:self.assertAlmostEqual(actual[h],counts[h]/total)

    def test_prior_investment_does_not_inflate_demand_and_returns_diminish(self):
        s,c,b=self.config();before=interests(c,b)
        s['poker_hand_levels']={'High Card':12};changed=normalize(s)
        after=interests(changed,b)
        self.assertEqual(before['demand'],after['demand'])
        p=dict(name='Pluto',kind='Planet',cost=3)
        self.assertLess(item_value(p,changed,b)['value'],item_value(p,c,b)['value'])

    def test_early_planets_and_level_balance_follow_marginal_statistics(self):
        s,c,b=self.config(target_score=1)
        s['offers']=[dict(id=n,name=n,kind='Planet',cost=3) for n in ('Pluto','Uranus','Earth')]
        self.assertEqual(analyze_shop(s)['buylist'][0]['items'][0]['name'],'Uranus')
        s['poker_hand_levels']={'Two Pair':3}
        self.assertEqual(analyze_shop(s)['buylist'][0]['items'][0]['name'],'Earth')
        s.update(phase='PLANET_PACK',hand=[],pack=dict(choices_left=1,cards=[dict(id=n,name=n,set='Planet') for n in ('Pluto','Earth')]))
        self.assertEqual(analyze_pack(s)['action']['id'],'Earth')

    def test_specialization_remains_possible_with_real_deck_and_jokers(self):
        s,c,b=self.config()
        flush=deepcopy(s);flush['full_deck']=[card(r,0) for r in range(2,15)]
        cf=normalize(flush);bf=ResponseEvaluator().evaluate(cf);i=interests(cf,bf)
        self.assertGreater(i['demand']['FLUSH'],i['demand']['TWO_PAIR'])
        concentrated=state([card(r,n%4) for n,r in enumerate((2,2,2,3,3))],hand_limit=5)
        cc=normalize(concentrated);bc=ResponseEvaluator().evaluate(cc);j=interests(cc,bc)
        self.assertEqual(j['rank_selection']['FULL_HOUSE'],1)
        self.assertGreater(j['demand']['FULL_HOUSE'],j['demand']['HIGH_CARD'])
