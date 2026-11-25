"""Independent mechanism, native-envelope and exact public-redraw controls."""
from copy import deepcopy
from dataclasses import replace
from itertools import combinations
import importlib.util
from math import comb
from pathlib import Path
import random
import sys
import unittest

import derrisor as d
from Buyer.context_graph import interaction, build_report, intrinsic, context
from Buyer.model import normalize
from Buyer.response import ResponseEvaluator
from Buyer.evaluate import horizon
from tests.test_buyer import state, card, owned

ROOT=Path(__file__).resolve().parents[1]


def row(name,kind='Joker',**extra):
    return {'id':name,'name':name,'kind':kind,**extra}


def config(ante=1,money=20,names=()):
    s=state([card(rank,suit) for suit in range(4) for rank in range(2,15)],
            money=money,ante=ante,jokers=[row(n) for n in names],hands_left=4,hand_limit=8)
    return normalize(s)


class MechanismTests(unittest.TestCase):
    def test_real_producers_match_consumers_without_feature_overlap(self):
        c=config()
        self.assertGreater(interaction(row('Hologram'),row('Standard Pack','Booster'),c)[0],0)
        self.assertEqual(interaction(row('Hologram'),row('Pluto','Planet'),c)[0],0)
        self.assertGreater(interaction(row('Constellation'),row('Pluto','Planet'),c)[0],0)
        self.assertEqual(interaction(row('Vampire'),row('The Hermit','Tarot'),c)[0],0)
        self.assertGreater(interaction(row('Vampire'),row('The Empress','Tarot'),c)[0],0)
        self.assertEqual(interaction(row('Pareidolia'),row('Baron'),c)[0],0)
        self.assertGreater(interaction(row('Pareidolia'),row('Photograph'),c)[0],0)
        self.assertLess(interaction(row('Pareidolia'),row('Ride the Bus'),c)[0],0)

    def test_native_repeat_and_cash_mechanics_keep_their_actual_resources(self):
        c=config()
        self.assertGreater(interaction(row('Baron'),row('Mime'),c)[0],0)
        self.assertGreater(interaction(row('Photograph'),row('Hanging Chad'),c)[0],0)
        self.assertGreater(interaction(row('Scary Face'),row('Justice','Tarot'),c)[0],0)
        c['graph_hand_probabilities']={'TWO_PAIR':.5}
        self.assertGreater(interaction(row('Spare Trousers'),row('Stuntman'),c)[0],0)
        self.assertGreater(interaction(row('Bull'),row('Justice','Tarot'),config(money=80))[0],
                           interaction(row('Bull'),row('Justice','Tarot'),config(money=2))[0])
        debt=config(money=-10,names=('Credit Card',))
        self.assertEqual(interaction(row('Bull'),row('Justice','Tarot'),debt)[0],0)
        from Buyer.connections import interaction as scheduled
        c=config(names=('Hologram',))
        c['jokers'][0]['visible_properties']={'x_mult':3}
        self.assertGreater(scheduled(row('Stuntman'),c['jokers'][0],c)[0],0)

    def test_repeatable_growth_uses_remaining_antes_and_order_condition(self):
        a,b=row('Midas Mask'),row('Vampire')
        early=interaction(a,b,config(1,names=('Vampire','Midas Mask')))
        late=interaction(a,b,config(8,names=('Midas Mask','Vampire')))
        self.assertGreater(early[0],late[0])
        self.assertFalse(early[1][0]['order_satisfied'])
        self.assertTrue(late[1][0]['order_satisfied'])
        self.assertGreater(interaction(row('Egg'),row('Swashbuckler'),config(1))[0],
                           interaction(row('Egg'),row('Swashbuckler'),config(8))[0])

    def test_round_end_producers_do_not_grow_before_the_final_blind(self):
        c=config(8);c['next_kind']='Boss'
        self.assertEqual(interaction(row('Egg'),row('Swashbuckler'),c)[0],0)
        from math import comb
        _,terms=interaction(row('Vampire'),row('Arcana Pack','Booster'),config())
        events=next(t['events'] for t in terms if t['channel']=='enhancements')
        self.assertAlmostEqual(events,2-(comb(14,3)+comb(19,3))/comb(22,3))

    def test_familiar_counts_three_added_cards_not_net_two(self):
        _,terms=interaction(row('Hologram'),row('Familiar','Spectral'),config())
        self.assertEqual(terms[0]['events'],3)
        self.assertEqual(terms[0]['delta'],.25)

    def test_free_planets_relieve_cash_constraint_and_vouchers_create_access(self):
        a,b=row('Constellation'),row('Astronomer')
        self.assertGreater(interaction(a,b,config(money=0))[0],interaction(a,b,config(money=100))[0])
        for name in ('Planet Merchant','Planet Tycoon'):
            self.assertGreater(interaction(a,row(name,'Voucher'),config(money=80))[0],0)
        self.assertGreater(interaction(row('Hologram'),row('Magic Trick','Voucher'),config(money=80))[0],0)

    def test_multi_item_build_adds_explained_edges_and_reports_affordability(self):
        c=config(money=2,names=('Hologram','Constellation'))
        before=deepcopy(c)
        report=build_report(c,[row('Standard Pack','Booster',cost=4),row('Pluto','Planet',cost=3)])
        for r in report['ranking']:
            self.assertFalse(r['intrinsic']['affordable'])
            self.assertEqual(r['strength'],r['intrinsic']['strength']+sum(e['strength'] for e in r['edges']))
            self.assertEqual(r['attraction_strength'],sum(e['strength'] for e in r['edges']))
        self.assertEqual(c,before)

    def test_progression_uses_observed_frequency_and_current_counter(self):
        c=config();c['graph_hand_probabilities']={'STRAIGHT':.5}
        early=intrinsic(row('Runner'),c)['strength'];c['ante']=8
        self.assertGreater(early,intrinsic(row('Runner'),c)['strength'])
        a=row('Vampire',visible_properties={'x_mult':1})
        b=row('Vampire',visible_properties={'x_mult':6})
        self.assertGreater(interaction(a,row('The Empress','Tarot'),c)[0],interaction(b,row('The Empress','Tarot'),c)[0])

    def test_default_horizon_stops_at_final_ante(self):
        c=config();c['options'].pop('max_rounds');c['next_kind']='Small'
        self.assertEqual(len(horizon(c)[0]),24)
        c['ante']=8
        self.assertEqual(len(horizon(c)[0]),3)

    def test_editor_preview_aggregates_selection_and_rejects_bad_inputs(self):
        spec=importlib.util.spec_from_file_location('graph_editor',ROOT/'human_data/buyer/graph_editor_server.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        result=module.build_preview({'selected':['Hologram','Constellation'],'money':20,'ante':1})
        names={r['name']:r for r in result['ranking']}
        self.assertGreater(names['Standard Pack']['strength'],0)
        self.assertGreater(names['Pluto']['strength'],0)
        self.assertIsNotNone(names['Vampire']['native_unsupported'])
        self.assertIn('Referências C',result['context']['reference_source'])
        self.assertIsNotNone(names['Familiar']['native_unsupported'])
        credit=module.build_preview({'selected':['Credit Card'],'money':0})
        self.assertEqual(credit['context']['spendable_cash'],20)
        with self.assertRaises(ValueError):module.build_preview({'selected':['missing']})
        with self.assertRaises(ValueError):module.build_preview({'money':float('nan')})

    def test_observed_growth_joker_and_pack_are_evaluated_jointly(self):
        from Buyer.purchase import analyze_shop
        c=state(offers=[{'id':'holo','name':'Hologram','kind':'Joker','cost':1,'sell_value':0},
                       {'id':'pack','name':'Standard Pack','kind':'Booster','cost':1,
                        'pack':{'kind':'Standard','size':1,'choose':1}}])
        c['buyer'].update(max_pairs=4,offer_samples=4)
        report=analyze_shop(c)
        pairs=[p for p in report['buylist'] if p.get('pack_continuation')]
        self.assertTrue(pairs)
        self.assertEqual([i['id'] for i in pairs[0]['items']],['holo','pack'])
        self.assertEqual(pairs[0]['net_cost'],2)

    def test_astronomer_reprices_celestial_pack_after_the_joker_purchase(self):
        from Buyer.purchase import analyze_shop
        s=state(money=1,offers=[{'id':'astro','name':'Astronomer','kind':'Joker','cost':1,'sell_value':0},
                               {'id':'pack','name':'Celestial Pack','kind':'Booster','cost':4,
                                'pack':{'kind':'Celestial','size':1,'choose':1}}])
        s['generation']={'weights':{'Planet':1},'eligible':{'Planet':['Pluto']},'slots_per_reroll':2}
        s['buyer'].update(max_pairs=4,offer_samples=2)
        report=analyze_shop(s)
        pair=next(p for p in report['buylist'] if p.get('pack_continuation'))
        self.assertEqual(pair['items'][1]['cost'],0)
        self.assertEqual(pair['pack_continuation']['cost'],0)
        self.assertEqual(pair['net_cost'],1)
        self.assertEqual(pair['prediction']['mean_score_per_played_hand'],report['baseline']['mean_score_per_played_hand'])
        self.assertGreater(pair['pack_continuation']['graph_expected_gain'],0)
        self.assertEqual(pair['pack_continuation']['simulated_layouts'],0)


class NativeSurfaceTests(unittest.TestCase):
    def test_reused_surface_matches_fresh_exhaustive_native_scores(self):
        rng=random.Random(773)
        for iteration in range(6):
            deck=[card(rng.randrange(2,15),i%4,enchant=rng.choice(('ENCHANT_NONE','ENCHANT_GLASS','ENCHANT_MULT'))) for i in range(8)]
            s=state(deck,hands_left=2,hand_limit=5,jokers=[owned(mult=4),owned(effect='JOCKER_FLAT_CHIPS',amount=12)],target_score=200)
            s['buyer'].update(response_samples=3,exact_limit=0)
            base=normalize(s);fast=ResponseEvaluator();fast.evaluate(base,formation=False)
            for chips,mult in ((0,0),(51,13),(100,100)):
                changed=deepcopy(base)
                changed['jokers'][0]['_values']={'mult':mult}
                changed['jokers'][1]['_values']={'amount':chips}
                if iteration%2:changed['jokers'].append(owned(xmult=1.3))
                actual=fast.evaluate(changed,formation=False)
                changed['options']['response_surface']=False
                control=ResponseEvaluator().evaluate(changed,formation=False)
                for key in ('mean_score_per_played_hand','model_clear_probability_interval','horizon_mean_score_per_hand'):
                    self.assertEqual(actual[key],control[key],(iteration,chips,mult,key))
            self.assertGreater(fast.suppressed['native_response_surface_hits'],0)

    def test_gift_card_sell_value_growth_reaches_swashbuckler(self):
        c=config(names=('Gift Card','Swashbuckler'))
        for r in c['jokers']:r['sell_value']=2
        c['options'].update(max_rounds=3,response_samples=2,future_targets=[1,1,1]);c['next_kind']='Small'
        response=ResponseEvaluator().evaluate(c,formation=False)
        scores=response['horizon_mean_score_per_hand']
        self.assertGreater(scores[1],scores[0])
        self.assertGreater(scores[2],scores[1])


class RedrawTests(unittest.TestCase):
    def test_bound_is_below_exact_exhaustive_redraw_and_has_no_half_cutoff(self):
        held=[card(14,3),card(2,0),card(4,0),card(6,0),card(8,0),card(3,1)]
        pool=[card(11,0),card(14,0),card(9,1),card(10,2),card(12,3),card(13,2)]
        s=d.GameState(300,held,hands=4,discard=2,deck=pool)
        decision=d.decide_blind(s)
        self.assertEqual(decision['action']['type'],'DISCARD_CARDS')
        targets={r['slot'] for r in decision['action']['targets']}
        kept=[c for i,c in enumerate(held) if i not in targets];n=len(targets)
        values=[];closed=[]
        for drawn in combinations(range(len(pool)),n):
            remaining=[c for i,c in enumerate(pool) if i not in drawn]
            after=replace(s,cards_in_hand=kept+[pool[i] for i in drawn],deck=remaining,discard=s.discard-1)
            score=d.decide(after)['evaluation']['minimum_score']
            values.append(min(score,s.target_score));closed.append(score>=s.target_score)
        ctx=decision['decision_context']
        self.assertGreaterEqual(sum(values)/len(values)+1e-10,ctx['redraw_expected_capped_score_lower_bound'])
        self.assertGreaterEqual(sum(closed)/len(closed)+1e-10,ctx['redraw_closure_probability_lower_bound'])
        self.assertIsNone(ctx['discard_probability_floor'])
        self.assertEqual(s.cards_in_hand,held)

    def test_low_probability_positive_gain_can_preserve_hands(self):
        held=[card(14),card(13,1),card(11),card(11,1),card(3,2),card(3,3)]
        pool=[card(11,2)]+[card(4,i%4) for i in range(46)]
        s=d.GameState(600,held,hands=4,discard=1,deck=pool)
        result=d.decide_blind(s)
        self.assertEqual(result['action']['type'],'DISCARD_CARDS')
        ctx=result['decision_context']
        self.assertGreater(ctx['redraw_expected_capped_score_lower_bound'],result['evaluation']['expected_awarded_score'])
        self.assertLess(ctx['redraw_improvement_probability'],.5)

    def test_action_dependent_growth_uses_exact_single_card_consequences_or_closure(self):
        held=[card(14),card(13,1),card(11),card(11,1),card(3,2),card(3,3)]
        pool=[card(11,2)]+[card(4,i%4) for i in range(12)]
        s=d.GameState(100000,held,hands=4,discard=1,deck=pool,
                      jockers=[d.Jocker('trousers',effect='JOCKER_HAND_GROWTH',hand='TWO_PAIR',amount=2)])
        result=d.decide_blind(s)
        if result['action']['type']=='DISCARD_CARDS':
            self.assertTrue(len(result['action']['targets'])==1 or result['decision_context']['redraw_closure_probability_lower_bound']>result['evaluation']['win_probability'])
        self.assertTrue(result['decision_context']['redraw_bound_available'])

    def test_bridge_reads_current_ramen_counter_and_declared_discard_decay(self):
        bridge=Path('/home/samuel/Área de trabalho/capangas/derisor-bridge')
        if not (bridge/'engine_adapter.py').is_file():self.skipTest('Bridge converter unavailable')
        sys.path.insert(0,str(bridge))
        import json
        from engine_adapter import _make_state
        snapshot=json.loads((ROOT/'tests/fixtures/big-blind-discard-api.json').read_text())
        snapshot['state']['jokers']=[{'id':'ramen','name':'Ramen','sell_value':3,'visible_properties':{'x_mult':1.7}}]
        _,game,_,_=_make_state(snapshot,ROOT)
        self.assertEqual(game.jockers[0].effect,'JOCKER_DISCARD_DECAY_XMULT')
        self.assertEqual(game.jockers[0].xmult,1.7)
        self.assertEqual(game.jockers[0].amount,.01)

    def test_discard_cost_is_included_and_certain_win_is_played(self):
        held=[card(14),card(14,1),card(3,2)]
        pool=[card(14,2),card(2,1)]
        s=d.GameState(10000,held,hands=2,discard=1,deck=pool,
                      jockers=[d.Jocker('banner',effect='JOCKER_DISCARD_CHIPS',amount=1000)])
        self.assertEqual(d.decide_blind(s)['action']['type'],'PLAY_CARDS')
        self.assertEqual(d.decide_blind(replace(s,target_score=10))['action']['type'],'PLAY_CARDS')
        ramen=replace(s,jockers=[d.Jocker('ramen',effect='JOCKER_DISCARD_DECAY_XMULT',xmult=1.01,amount=.01)])
        self.assertEqual(d.decide_blind(ramen)['action']['type'],'PLAY_CARDS')


if __name__=='__main__':unittest.main()
