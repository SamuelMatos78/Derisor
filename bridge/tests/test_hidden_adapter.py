"""Public pool transport, conditional flip rules, and no private identities."""
from copy import deepcopy
from pathlib import Path
import json,os,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine_adapter import choose,SnapshotError
from test_integration_audit import snapshot,ROOT


def fact(rank,suit='Hearts',**extra):
    return {'rank_id':rank,'suit':suit,'visible_properties':{'perma_bonus':0},**extra}


def hidden_snapshot(blind='The House'):
    s=snapshot();g=s['state'];g['blind']['name']=blind
    g.update(hand=[{'id':'opaque-back','face_down':True}],deck_count=2,discard_count=0,play_count=0,
        shop_analysis={'full_deck':[fact(14),fact(12),fact(2,'Spades')]},
        visibility={'schema_version':1,'known_unavailable':[],'normal_probability':1,
                    'ordering':{'verified':False},'hidden_constraints':[]})
    return s

class HiddenAdapterTests(unittest.TestCase):
    def test_all_hidden_cards_produce_a_fixed_legal_native_action(self):
        s=hidden_snapshot();before=deepcopy(s);r=choose(s,ROOT)
        self.assertEqual(r['bridge_action'],{'type':'play_cards','cards':['opaque-back']})
        self.assertTrue(r['uncertainty']['exact_over_public_model'])
        self.assertEqual(r['uncertainty']['outcomes'],3)
        self.assertFalse(r['information_boundary']['hidden_card_identities_read'])
        self.assertEqual(s,before)

    def test_public_unavailable_and_current_visible_cards_are_removed_once(self):
        s=hidden_snapshot();g=s['state'];g['deck_count']=1
        g['visibility']['known_unavailable']=[fact(14)]
        g['discard_count']=1
        r=choose(s,ROOT);probs=r['uncertainty']['slots'][0]['rank_probabilities']
        self.assertEqual(probs,{'2':.5,'12':.5})
        g['hand'].append({'id':'visible-two',**fact(2,'Spades')});g['deck_count']=0
        r=choose(s,ROOT)
        self.assertEqual(r['uncertainty']['slots'][0]['rank_probabilities'],{'12':1})

    def test_wheel_probability_does_not_reweight_already_hidden_ranks(self):
        s=hidden_snapshot('The Wheel');before=choose(s,ROOT)
        s['state']['visibility']['normal_probability']=2;after=choose(s,ROOT)
        self.assertEqual(before['uncertainty']['slots'],after['uncertainty']['slots'])
        self.assertEqual(before['evaluation']['expected_score'],after['evaluation']['expected_score'])
        self.assertAlmostEqual(after['uncertainty']['next_draw_face_down_probability']['after_play'],2/7)

    def test_house_and_fish_after_action_rules_are_different(self):
        house=choose(hidden_snapshot(),ROOT)['uncertainty']['next_draw_face_down_probability']
        fish=choose(hidden_snapshot('The Fish'),ROOT)['uncertainty']['next_draw_face_down_probability']
        self.assertEqual((house['after_play'],house['after_discard']),(0,0))
        self.assertEqual((fish['after_play'],fish['after_discard']),(1,0))

    def test_mark_conditions_only_on_a_publicly_recorded_face_constraint(self):
        s=hidden_snapshot('The Mark');g=s['state']
        g['visibility']['hidden_constraints']=[{'id':'opaque-back','face_only':True}]
        r=choose(s,ROOT)
        self.assertEqual(r['uncertainty']['slots'][0]['rank_probabilities'],{'12':1})
        g['visibility']['hidden_constraints'][0]['face_only']=False
        # A back drawn with Pareidolia must retain the broader distribution.
        g['jokers']=[{'id':'pareidolia','name':'Pareidolia'}]
        r=choose(s,ROOT)
        self.assertEqual(r['uncertainty']['outcomes'],3)
        self.assertEqual(r['uncertainty']['next_draw_face_down_probability']['after_play'],1)

    def test_hidden_fields_stale_order_private_pool_ids_and_missing_counts_reject(self):
        cases=[]
        s=hidden_snapshot();s['state']['visibility']=[];cases.append(s)
        s=hidden_snapshot();s['state']['visibility']['known_unavailable']=[None];cases.append(s)
        s=hidden_snapshot();s['state']['hand'][0]['rank_id']=14;cases.append(s)
        s=hidden_snapshot();s['state']['visibility']['ordering']={'verified':True,'mode':'rank','ids':['other']};cases.append(s)
        s=hidden_snapshot();s['state']['shop_analysis']['full_deck'][0]['id']='private-deck-id';cases.append(s)
        s=hidden_snapshot();s['state']['deck_count']=3;cases.append(s)
        for s in cases:
            with self.subTest(state=s):
                with self.assertRaises(SnapshotError):choose(s,ROOT)

    def test_opaque_id_text_never_changes_the_identity_distribution(self):
        s=hidden_snapshot();before=choose(s,ROOT)
        s['state']['hand'][0]['id']='this-is-not-an-ace-really';after=choose(s,ROOT)
        self.assertEqual(before['uncertainty']['slots'],after['uncertainty']['slots'])
        self.assertEqual(before['evaluation'],after['evaluation'])

if __name__=='__main__':unittest.main()
