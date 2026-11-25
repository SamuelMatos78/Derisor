"""Independent controls for paid Tarot counts, C envelopes and debug caches."""
from copy import deepcopy
from itertools import combinations,permutations
from pathlib import Path
import ctypes as C
import json
import unittest
from unittest.mock import patch

import derrisor as d
from Buyer.connections import PriorityCache
from Buyer.debug import DebugState
from Buyer.model import normalize
from Buyer.response import ResponseEvaluator
from Buyer.tarot import opportunities,CurveCache
from tests.test_buyer import state,card,owned,offer


class ProgressionTests(unittest.TestCase):
    def scenario(self,money=30):
        return normalize(state([card(14,i) for i in range(3)],hand_limit=1,hands_left=2,money=money,tarot_usage=0,
            next_blind={'kind':'Small','score':10,'hands':2,'discards':0},consumable_limit=1,
            economy={'no_interest':True,'dollars_per_unused_hand':0},
            generation={'weights':{'Tarot':1},'eligible':{'Tarot':['The Hermit']},'slots_per_reroll':1},
            jokers=[owned(mult=1),{'id':'fortune','name':'Fortune Teller','sell_value':0}],
            buyer={'future_targets':[10,80,100],'max_rounds':3,'response_samples':3,'exact_limit':100}))

    def test_count_law_matches_independent_category_and_name_draws(self):
        c=self.scenario();c['raw']['consumable_limit']=2
        source={'slots_per_reroll':2,'weights':{'Tarot':1,'Joker':1},'eligible':{'Tarot':['The Hermit','The Magician','Unknown']}}
        with patch('Buyer.market.generation',return_value=source):q=opportunities(c)
        for k,expected in enumerate((5/12,1/2,1/12)):self.assertAlmostEqual(q['mass'][k],expected)
        self.assertAlmostEqual(sum(q['mass'].values()),1)

    def test_growth_is_paid_after_survival_and_stops_before_post_game_shop(self):
        c=self.scenario();before=deepcopy(c);e=ResponseEvaluator();q=e.evaluate(c,formation=False);e.close()
        self.assertEqual(c,before);g=q['tarot_projection']
        self.assertEqual(g['selected'],'funded_opportunities')
        self.assertEqual([r['mean_tarot_usage'] for r in g['rounds']],[0,1,2])
        self.assertAlmostEqual(g['expected_spending'],6)
        self.assertAlmostEqual(g['frozen']['discounted_clearance_utility'],1.8)
        self.assertAlmostEqual(q['discounted_clearance_utility'],3)
        self.assertEqual(g['rounds'][0]['counter_distribution'],{0:1.0})

    def test_no_cash_no_free_tarot(self):
        e=ResponseEvaluator();q=e.evaluate(self.scenario(0),formation=False);e.close()
        self.assertEqual(q['tarot_projection']['expected_spending'],0)
        self.assertTrue(all(r['mean_tarot_usage']==0 for r in q['tarot_projection']['rounds']))

    def test_missing_generation_and_no_final_shop(self):
        c=self.scenario();c['raw'].pop('generation');e=ResponseEvaluator();q=e.evaluate(c,formation=False);e.close()
        self.assertEqual(q['tarot_projection']['status'],'unavailable')
        c=self.scenario();c['options']['future_targets']=[10];e=ResponseEvaluator();q=e.evaluate(c,formation=False);e.close()
        self.assertNotIn('tarot_projection',q)

    def test_statistical_and_surface_ablation_preserve_the_objective(self):
        c=self.scenario();fast=ResponseEvaluator();a=fast.evaluate(c,formation=False);fast.close()
        c['options'].update(response_surface=False,statistical_suppression=False)
        slow=ResponseEvaluator();b=slow.evaluate(c,formation=False);slow.close()
        for key in ('discounted_clearance_utility','terminal_cash','terminal_liquidation_wealth','clear_probability_interval'):
            self.assertEqual(a[key],b[key],key)
        c=self.scenario();c['options'].update(future_tarot_growth=False,future_targets=[100000,200000,400000])
        fast=ResponseEvaluator();a=fast.evaluate(c,formation=False)
        self.assertEqual(a['evaluated_horizon_rounds'],1);self.assertEqual(fast.suppressed['unreachable_horizon_rounds'],2);fast.close()

    def test_market_change_invalidates_growth_forecast(self):
        c=self.scenario();e=ResponseEvaluator();a=e.evaluate(c,formation=False)
        c['raw']['generation']['weights']={'Joker':1,'Tarot':0}
        b=e.evaluate(c,formation=False);e.close()
        self.assertGreater(a['discounted_clearance_utility'],b['discounted_clearance_utility'])

    def test_recorded_ante_two_replacement_values_growth_without_fabricating_current_mult(self):
        from Buyer.model import candidate
        s=json.loads((Path(__file__).parent/'fixtures/buyer-fortune-ante2.json').read_text())
        s['buyer']={'model':'graph-v3','live_execution':True};c=normalize(s)
        row=next(r for r in c['offers'] if r['name']=='Fortune Teller')
        sold=next(r for r in c['jokers'] if r['name']=='Gluttonous Joker')
        e=ResponseEvaluator();a=e.evaluate(c,formation=False);b=e.evaluate(candidate(c,row,sell=sold['id']),formation=False);e.close()
        self.assertEqual(c['tarot_usage'],0);self.assertEqual(a['mean_score_per_played_hand'],1993.5)
        self.assertEqual(b['mean_score_per_played_hand'],1676.125)
        self.assertGreater(b['tarot_projection']['funded']['discounted_clearance_utility'],b['tarot_projection']['frozen']['discounted_clearance_utility'])


class CurveAndDebugTests(unittest.TestCase):
    def test_counter_curves_match_exhaustive_current_actions_and_joker_orders(self):
        from Buyer.evaluate import _native
        cards=[card(2,0),card(3,1),card(3,2)]
        c=normalize(state(cards,hand_limit=3,tarot_usage=0,jokers=[owned(effect='JOCKER_RAISED_FIST'),
            owned(effect='JOCKER_SPLASH'),owned(xmult=1.5),owned(effect='JOCKER_TAROT_MULT',amount=1)]))
        e=ResponseEvaluator();e.budget=[0,100000];cache=CurveCache(e);responses=cache.rows(c,(0,1,7))
        for count in (0,1,7):
            current=deepcopy(c);current['tarot_usage']=count;native=_native(current,cards,[],1,0,1000);best=0
            for order in permutations(native.jockers):
                control=deepcopy(native);control.jockers=list(order)
                for n in range(1,4):
                    for slots in combinations(range(3),n):best=max(best,d.evaluate(control,list(slots))['evaluation']['expected_awarded_score'])
            self.assertEqual(responses[count][0][0]['expected_awarded_score'],best)
        cache.rows(c,(0,1,7));self.assertEqual(e.suppressed['cached_counter_responses'],3)
        self.assertEqual(e.suppressed['counter_snapshots_built'],1);cache.close();e.close()

    def test_evicted_response_surface_is_rebuilt_without_changing_value(self):
        c=normalize(state([card(2),card(3,1),card(3,2)],hand_limit=3,tarot_usage=0,
                          jokers=[owned(effect='JOCKER_TAROT_MULT',amount=1)]))
        c['options']['response_surface_cache_entries']=1
        e=ResponseEvaluator();e.budget=[0,100000];cache=CurveCache(e);cache.rows(c,(0,))
        changed=deepcopy(c);changed['levels']['PAIR']=2;cache.rows(changed,(0,))
        actual=cache.rows(c,(4,))[4][0][0]['expected_awarded_score']
        reference=ResponseEvaluator();reference.budget=[0,100000];other=CurveCache(reference)
        self.assertEqual(actual,other.rows(c,(4,))[4][0][0]['expected_awarded_score'])
        self.assertGreater(e.suppressed['response_surfaces_evicted'],0);cache.close();other.close()

    def test_direct_mandatory_pack_targets_match_native_optional_then_forced_control(self):
        from Buyer.market import _targeted_offer
        cards=[card(2),card(3,1),card(3,2),card(14,3)]
        for name in ('The Magician','The Empress','Strength','Death'):
            c=normalize(state(cards,hand_limit=4));c['raw']['editable_hand_cards']=cards
            c['raw']['editable_card_ids']=[x.id for x in cards]
            row={'id':'pack','name':name,'kind':'Tarot','cost':0}
            e=ResponseEvaluator();e.budget=[0,100000];a=_targeted_offer(c,row,e)
            c['options']['direct_pack_targets']=False
            reference=ResponseEvaluator();reference.budget=[0,100000];b=_targeted_offer(c,row,reference)
            self.assertEqual(a['targets'],b['targets'],name)
            self.assertLessEqual(e.budget[0],reference.budget[0]);e.close();reference.close()

    def test_counter_setter_rejects_invalid_values(self):
        fn=d._lib().drs_tarot_usage;fn.argtypes=[C.c_void_p,C.c_int];fn.restype=C.c_int
        with d._snapshot(d.GameState(10,[card()])) as h:
            self.assertEqual(fn(h,-1),0);self.assertEqual(fn(h,32768),0);self.assertEqual(fn(h,2),1)

    def test_priority_cache_invalidation_and_debug_retention(self):
        from Buyer.purchase import analyze_shop
        c=normalize(state(offers=[offer(mult=4)]));cache=PriorityCache();row=c['offers'][0]
        cache.priority(row,c);cache.priority(row,c);self.assertEqual(cache.hits,1)
        c['raw']['future_boss']='secret';cache.priority(row,c);self.assertEqual(cache.hits,2)
        c['money']+=1;cache.priority(row,c);self.assertEqual(len(cache.entries),2)
        events=[];q=analyze_shop(state(offers=[offer(mult=4)]),on_progress=events.append)
        store=DebugState();store.publish({'kind':'buyer_evaluation'})
        for event in events:store.publish({'kind':'buyer_progress',**event})
        store.publish({'kind':'buyer_decision','report':q});saved=store.snapshot()
        self.assertEqual(saved['statistics'],q['evaluation_statistics']);self.assertEqual(saved['priority_cache'],q['priority_cache'])
        self.assertEqual(saved['report']['coverage'],q['coverage']);self.assertIn('evaluation_cache',saved['candidates'][0])

if __name__=='__main__':unittest.main()
