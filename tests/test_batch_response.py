"""Primitive-array FFI transport versus independent scalar C calls."""
from copy import deepcopy
from itertools import combinations
import ctypes as C
import unittest

import derrisor as d
from Buyer.evaluate import _native
from Buyer.model import normalize
from Buyer.response import ResponseEvaluator
from tests.test_buyer import state,card,owned


class BatchResponseTests(unittest.TestCase):
    def test_every_batch_column_matches_scalar_native_statistics(self):
        cards=[card(2,0,enchant='ENCHANT_LUCKY',seal='SEAL_RED'),card(2,1),
               card(13,2,enchant='ENCHANT_STEEL'),card(14,3,edit='EDIT_HOLOGRAPHIC'),card(7,0)]
        for jokers in ([],[owned(effect='JOCKER_WEE_CHIPS',chips=10,amount=8)],
                       [owned(effect='JOCKER_MONEY_MULT',money_step=5,amount=2)]):
            config=normalize(state(cards,hand_limit=5,jokers=jokers,money=25));native=_native(config,cards,[],1,0,1000)
            actions=[slots for size in range(1,6) for slots in combinations(range(5),size)]
            e=ResponseEvaluator();e.budget=[0,10000]
            with d._snapshot(native) as handle:rows=e._many(handle,actions,config)
            for slots,actual in zip(actions,rows):
                try:expected=d.evaluate(native,list(slots))['evaluation']
                except d.Error:
                    self.assertIsNone(actual);continue
                for key in ('hand','hand_id','minimum_score','maximum_score','expected_awarded_score','guaranteed_money','chips','mult'):
                    self.assertEqual(actual[key],expected[key],(slots,key))
                self.assertEqual(actual['scored_rank_processings']['2'],expected['scored_rank_processings'].get('2',0))

    def test_invalid_later_record_is_rejected_and_snapshot_can_still_be_used(self):
        function=d._lib().drs_evaluate_many
        function.argtypes=[C.c_void_p,C.POINTER(C.c_int),C.c_int,C.POINTER(C.c_double)];function.restype=C.c_int
        native=d.GameState(100,[d.Card('ace',14,11,0)])
        records=(C.c_int*12)(1,0,-1,-1,-1,-1,1,99,-1,-1,-1,-1);output=(C.c_double*18)()
        with d._snapshot(native) as handle:
            self.assertEqual(function(handle,records,2,output),0)
            payload=d._lib().drs_evaluate(handle,(C.c_int*1)(0),1,-1,-1,-1,-1,-1,-1,-1)
            self.assertEqual(d._result(handle,payload)['evaluation']['expected_awarded_score'],16)

    def test_bulk_and_scalar_backends_preserve_the_same_response(self):
        config=normalize(state([card(2),card(2,1),card(3)],hand_limit=2))
        a=ResponseEvaluator().evaluate(config,formation=False)
        config['options']['batch_transport']=False
        b=ResponseEvaluator().evaluate(config,formation=False)
        self.assertEqual(a,b)

    def test_classification_suppression_preserves_every_supported_score_and_rejects_held_shortcuts(self):
        cards=[card(2,0,enchant='ENCHANT_LUCKY',seal='SEAL_RED'),card(2,1),card(13,2,enchant='ENCHANT_STEEL'),
               card(12,3,enchant='ENCHANT_GOLD'),card(14,0,edit='EDIT_HOLOGRAPHIC'),
               card(7,1,enchant='ENCHANT_STONE'),card(7,2),card(9,3)]
        actions=[slots for n in range(1,6) for slots in combinations(range(8),n)]
        profiles=[[],[owned(effect='JOCKER_RANDOM_MULT',amount=23),owned(effect='JOCKER_SCORED_ODD_CHIPS',amount=31)],
                  [owned(effect='JOCKER_MONEY_MULT',money_step=5,amount=2)],
                  [owned(effect='JOCKER_RAISED_FIST')],
                  [owned(effect='JOCKER_CONTAINS_XMULT',hand='PAIR',xmult=3)]]
        for jokers in profiles:
            config=normalize(state(cards,hand_limit=8,jokers=jokers));native=_native(config,cards,[],1,0,10000)
            e=ResponseEvaluator();e.budget=[0,10000]
            with d._snapshot(native) as h:a=e._many(h,actions,config,state=native)
            config['options']['selection_suppression']=False
            control=ResponseEvaluator();control.budget=[0,10000]
            with d._snapshot(native) as h:b=control._many(h,actions,config,state=native)
            self.assertEqual(a,b)
            if any(j['engine']['effect'] in ('JOCKER_RAISED_FIST','JOCKER_CONTAINS_XMULT') for j in jokers):
                self.assertEqual(e.suppressed['equivalent_current_selections'],0)


if __name__=='__main__':unittest.main()
