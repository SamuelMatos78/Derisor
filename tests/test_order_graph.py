"""Current-card order and compiled probability graph, with independent controls."""
import ctypes as C
from itertools import permutations,product
import math
import random
import unittest

import derrisor as d
from Buyer.connections import _raw_features,features,_links,links
from Buyer.graph import compiled_round,load_graph,reward,value_trace
from Buyer.model import normalize
from Buyer.response import aggregate_round
from tests.test_buyer import state,card


class CardOrderTests(unittest.TestCase):
    def sample(self,jokers=()):
        return d.GameState(100000,[d.Card(str(i),rank,rank,i%4,
            enchant='ENCHANT_GLASS' if i==0 else 'ENCHANT_MULT' if i==1 else 'ENCHANT_NONE')
            for i,rank in enumerate((5,2,6,3,4))],jockers=list(jokers))

    def test_unsorted_straight_classification_and_best_scoring_permutation(self):
        native=self.sample()
        all_orders=[d.evaluate(native,list(p)) for p in permutations(range(5))]
        self.assertTrue(all(r['evaluation']['hand']=='Straight' for r in all_orders))
        control=max(r['evaluation']['expected_awarded_score'] for r in all_orders)
        chosen=d.decide(native)
        self.assertEqual({r['slot'] for r in chosen['action']['targets']},set(range(5)))
        self.assertEqual(chosen['evaluation']['expected_awarded_score'],control)
        self.assertGreater(control,all_orders[0]['evaluation']['expected_awarded_score'])

    def test_hanging_chad_can_change_first_card_without_losing_a_straight(self):
        native=self.sample([d.Jocker('chad',effect='JOCKER_FIRST_CARD_RETRIGGER',amount=2)])
        control=max(d.evaluate(native,list(p))['evaluation']['expected_awarded_score'] for p in permutations(range(5)))
        self.assertEqual(d.decide(native)['evaluation']['expected_awarded_score'],control)

    def test_optional_best_batch_preserves_the_old_ordered_query(self):
        native=self.sample();ordered=d.evaluate(native,list(range(5)))['evaluation']['expected_awarded_score']
        lib=d._lib();fn=lib.drs_evaluate_best_many
        fn.argtypes=[C.c_void_p,C.POINTER(C.c_int),C.c_int,C.POINTER(C.c_double)];fn.restype=C.c_int
        rows=(C.c_int*6)(5,0,1,2,3,4);out=(C.c_double*9)()
        with d._snapshot(native) as h:self.assertEqual(fn(h,rows,1,out),1)
        self.assertGreater(out[4],ordered)
        self.assertEqual(d.evaluate(native,list(range(5)))['evaluation']['expected_awarded_score'],ordered)
        rows[2]=99
        with d._snapshot(native) as h:self.assertEqual(fn(h,rows,1,out),0)

    def test_affine_suppression_and_photograph_match_exhaustive_current_orders(self):
        rng=random.Random(5);lib=d._lib();fn=lib.drs_evaluate_best
        fn.argtypes=lib.drs_evaluate.argtypes;fn.restype=lib.drs_evaluate.restype
        for count in range(12):
            ranks=(9,10,11,12,13) if count%2 else (3,3,6,6,8)
            cards=[d.Card(str(i),rank,min(rank,10),i%4,
                enchant=rng.choice(('ENCHANT_NONE','ENCHANT_MULT','ENCHANT_GLASS')),
                edit=rng.choice(('EDIT_NONE','EDIT_HOLOGRAPHIC','EDIT_POLYCHROME')))
                for i,rank in enumerate(ranks)]
            jokers=[]
            if count%3:jokers.append(d.Jocker('chad',effect='JOCKER_FIRST_CARD_RETRIGGER',amount=2))
            if count%4:jokers.append(d.Jocker('photo',effect='JOCKER_FIRST_FACE_XMULT',amount=2))
            native=d.GameState(100000,cards,jockers=jokers)
            control=max(d.evaluate(native,list(p))['evaluation']['expected_awarded_score'] for p in permutations(range(5)))
            with d._snapshot(native) as h:
                result=d._result(h,fn(h,(C.c_int*5)(0,1,2,3,4),5,-1,-1,-1,-1,-1,-1,-1))
            self.assertAlmostEqual(result['evaluation']['expected_awarded_score'],control,places=7)


class CompiledGraphTests(unittest.TestCase):
    def test_count_polynomial_matches_independent_weighted_stopping_paths(self):
        scores=[0,40,130];weights=[.2,.35,.45];h=4;target=200
        expected=dict.fromkeys(('clear','unused_hands','hands_used','expected_score','capped_utility'),0.0)
        for path in product(range(3),repeat=h):
            probability=math.prod(weights[i] for i in path);total=0;used=0
            for i in path:
                total+=scores[i];used+=1
                if total>=target:break
            expected['clear']+=probability*(total>=target)
            expected['unused_hands']+=probability*((h-used) if total>=target else 0)
            expected['hands_used']+=probability*used
            expected['expected_score']+=probability*total
            expected['capped_utility']+=probability*min(1,total/target)
        actual=compiled_round(dict(zip(scores,weights)),h,target)
        for key in expected:self.assertAlmostEqual(actual[key],expected[key],places=11)

    def test_graph_matches_prior_convolution_and_retains_explicit_large_case_fallback(self):
        for h in (1,2,4,6):
            for target in (10,90,250,900):
                scores={0:.125,17:.25,101:.625}
                a=compiled_round(scores,h,target);b=aggregate_round(scores,h,target)
                for key in b:self.assertAlmostEqual(a[key],b[key],places=10)
        self.assertIsNone(compiled_round(list(range(11)),4,30))
        self.assertIsNone(compiled_round([1,2],7,10))
        for scores in ({-1:1},{10:float('nan')},{1:.2}):
            with self.assertRaises(ValueError):compiled_round(scores,4,10)

    def test_compiled_dependencies_equal_the_dataset_rules(self):
        g=load_graph()
        self.assertGreaterEqual(len(g['items']),234)
        self.assertIn('Standard Pack',g['items'])
        self.assertIn('Seed Money',g['items'])
        for name,node in g['items'].items():
            row={'name':name,'kind':node['kind']}
            self.assertEqual(features(row),_raw_features(row),name)
        for a,b in (('Baron','Mime'),('Blueprint','Raised Fist'),('Constellation','Pluto'),('Joker','Stuntman')):
            x={'name':a};y={'name':b}
            self.assertEqual(links(x,y),_links(x,y,_raw_features(x),_raw_features(y)))

    def test_graph_substitutes_ante_and_public_skip_inputs_without_strength_weights(self):
        self.assertEqual(reward('tag_economy',{'money':80,'max':40}),40)
        self.assertEqual(reward('tag_skip',{'skips':3,'skip_bonus':5}),20)
        self.assertEqual(reward('tag_handy',{'hands_played':12,'dollars_per_hand':1}),12)
        early=normalize(state(target_score=300,hands_left=4,ante=1))
        late=normalize(state(target_score=50000,hands_left=4,ante=8))
        prediction={'mean_score_per_played_hand':100}
        self.assertGreater(value_trace(early,prediction)['coverage_by_round'][0],
                           value_trace(late,prediction)['coverage_by_round'][0])


if __name__=='__main__':unittest.main()
