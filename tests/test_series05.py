"""Series 05: base-hand rounding and lossless suppression of Joker swaps."""
from dataclasses import replace
import json
import os
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import derrisor as d
from pairplay.catalog import state_from_dict
from Buyer.evaluate import _native
from Buyer.skips import _config
from tests.test_skips import menu

ROOT=Path(__file__).resolve().parents[1]
FIXTURES=ROOT/'tests/fixtures'


class FlintTests(unittest.TestCase):
    def test_halves_only_base_values_and_rounds_each_up(self):
        s=d.GameState(1000,[d.Card('a',14,11,0)],halve_hand_base=True)
        self.assertEqual(d.evaluate(s,[0])['evaluation']['minimum_score'],14)
        self.assertEqual(d.evaluate(replace(s,halve_hand_base=False),[0])['evaluation']['minimum_score'],16)
        s.cards_in_hand.append(d.Card('b',14,11,1))
        self.assertEqual(d.evaluate(s,[0,1])['evaluation']['minimum_score'],27)
        s.poker_hands={'PAIR':2}
        self.assertEqual(d.evaluate(s,[0,1])['evaluation']['minimum_score'],70)
        s.jockers=[d.Jocker('add',mult=4,effect='JOCKER_FLAT_CHIPS',amount=50)]
        self.assertEqual(d.evaluate(s,[0,1])['evaluation']['minimum_score'],510)
        with self.assertRaises(TypeError):d.evaluate(replace(s,halve_hand_base=1),[0])

    def test_planet_then_space_upgrade_precede_flint(self):
        s=d.GameState(1000,[d.Card('a',14,11,0),d.Card('b',14,11,1)],halve_hand_base=True,
                      jockers=[d.Jocker('space',effect='JOCKER_SPACE_LEVEL_UP',amount=4)])
        value=d.evaluate(s,[0,1])['evaluation']
        self.assertEqual((value['minimum_score'],value['maximum_score'],value['expected_score']),(27,70,37.75))
        s.items=[d.Item('mercury',effect='ITEM_PLANET',hand='PAIR')]
        value=d.evaluate(s,[0,1],item=0)['evaluation']
        self.assertEqual((value['minimum_score'],value['maximum_score'],value['expected_score']),(70,84,73.5))

    def test_skip_projection_uses_the_same_native_rule(self):
        s=menu();boss=s['state']['skip_context']['blinds'][-1];boss['name']='The Flint'
        c=_config(s,boss,{})
        native=_native(c,[d.Card('a',14,11,0)],[],1,0,600)
        self.assertTrue(native.halve_hand_base)
        a=d.evaluate(native,[0])['evaluation']['minimum_score']
        b=d.evaluate(replace(native,halve_hand_base=False),[0])['evaluation']['minimum_score']
        self.assertLess(a,b)

    def test_recorded_eleven_card_failure_preserves_entire_decision(self):
        row=json.loads((FIXTURES/'series05-large-hand-native.json').read_text())
        actual=d.decide_blind(state_from_dict(row['state']))
        # The recorded action/score remain exact; newer pace diagnostics name
        # why preserving a discard is preferable to the recorded no-gain rule.
        for key in actual.keys()-{'decision_context'}:self.assertEqual(actual[key],row['decision'][key])
        self.assertEqual(actual['decision_context']['current_play_pace_probability'],1)
        self.assertEqual(actual['decision_context']['discard_reason'],'native_score_law_preserves_resources')


class JokerOrderControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory=TemporaryDirectory(prefix='derrisor-swap-control-')
        lib=Path(cls.directory.name)/'control.so'
        subprocess.run(['cc','-std=c11','-O2','-fPIC','-shared','-DDERRISOR_DISABLE_JOKER_DOMINANCE',
                        '-I.', 'derrisor_api.c','decision.c','blind.c','uncertainty.c','poker.c','util.c',
                        '-lm','-o',str(lib)],cwd=ROOT,check=True,capture_output=True)
        normal=d._lib()
        try:
            d._library=None
            with patch.dict(os.environ,{'DERRISOR_LIBRARY':str(lib)}):cls.control=d._lib()
        finally:d._library=normal

    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()

    def test_randomized_exact_control_keeps_order_sensitive_cases(self):
        rng=random.Random(5005)
        effects=['JOCKER_COUNT_MULT','JOCKER_DISCARD_CHIPS','JOCKER_SWASHBUCKLER_MULT',
                 'JOCKER_SCORED_ODD_CHIPS','JOCKER_DISCARD_DECAY_XMULT','JOCKER_NONE',
                 'JOCKER_FIRST_FACE_XMULT','JOCKER_BLUEPRINT','JOCKER_RANDOM_MULT']
        for case in range(120):
            cards=[d.Card(str(i),rank,11 if rank==14 else min(rank,10),rng.randrange(4),royal=11<=rank<=13)
                   for i,rank in enumerate(rng.choices(range(2,15),k=6))]
            jokers=[d.Jocker(str(i),effect=rng.choice(effects),amount=rng.randrange(1,5),
                             mult=rng.choice([0,4]),xmult=rng.choice([0,1,1.93,2]),sell_value=2)
                    for i in range(5)]
            if case < 40:
                # Certified orders: all global additions before one multiplier;
                # include Lucky randomness and Chips-only Jokers after it.
                jokers=[d.Jocker('abstract',effect='JOCKER_COUNT_MULT',amount=3),
                        d.Jocker('swash',effect='JOCKER_SWASHBUCKLER_MULT',sell_value=2),
                        d.Jocker('ramen',effect='JOCKER_DISCARD_DECAY_XMULT',xmult=1.93,amount=.01),
                        d.Jocker('banner',effect='JOCKER_DISCARD_CHIPS',amount=30),
                        d.Jocker('odd',effect='JOCKER_SCORED_ODD_CHIPS',amount=31)]
                if case%2:cards[0]=replace(cards[0],enchant='ENCHANT_LUCKY')
            s=d.GameState(rng.choice([100,1000,10000]),cards,jockers=jokers,discard=3,hands=3)
            normal=d.decide(s)
            original=d._library
            try:
                d._library=self.control
                control=d.decide(s)
            finally:d._library=original
            self.assertEqual(normal,control,case)

    def test_multiplier_before_addition_still_moves(self):
        s=d.GameState(1000,[d.Card('ace',14,11,0)],jockers=[
            d.Jocker('x',xmult=2),d.Jocker('add',mult=10)])
        self.assertEqual(d.decide(s)['action']['type'],'REORDER_JOKERS')


if __name__=='__main__':unittest.main()
