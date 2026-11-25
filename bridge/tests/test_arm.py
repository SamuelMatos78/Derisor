"""The Arm lowers native levels once, with the game's level-one floor."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine_adapter import _make_state,choose,SnapshotError
from test_integration_audit import snapshot,ROOT

class ArmTransportTests(unittest.TestCase):
    def arm(self,level=1):
        s=snapshot();s['state']['blind']['name']='The Arm'
        s['state']['hand']=s['state']['hand'][:1]
        s['state']['poker_hand_levels']['High Card']=level
        return s

    def test_level_one_is_not_reduced_below_one(self):
        s=self.arm();before=deepcopy(s)
        _,game,_,_=_make_state(s,ROOT)
        self.assertEqual(game.poker_hands['HIGH_CARD'],1)
        self.assertEqual(choose(s,ROOT,allow_discard=False)['evaluation']['expected_score'],16)
        self.assertEqual(s,before)

    def test_level_three_is_scored_as_level_two_without_mutating_observation(self):
        s=self.arm(3);_,game,_,_=_make_state(s,ROOT)
        self.assertEqual(game.poker_hands['HIGH_CARD'],2)
        self.assertEqual(choose(s,ROOT,allow_discard=False)['evaluation']['expected_score'],52)
        self.assertEqual(s['state']['poker_hand_levels']['High Card'],3)
        s['state']['blind']['disabled']=True
        self.assertEqual(choose(s,ROOT,allow_discard=False)['evaluation']['expected_score'],108)

    def test_planet_preparation_is_not_scored_with_the_wrong_level_order(self):
        s=self.arm();s['state']['consumables']=[{'id':'pluto','name':'Pluto'}]
        with self.assertRaisesRegex(SnapshotError,'Planet preparation'):_make_state(s,ROOT)
