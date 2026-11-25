"""Recorded paid-pack and native preparation regressions, with no real RNG."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock,patch
import importlib.util
import json
import os
import unittest
import derrisor as d
from Buyer.market import analyze_pack,analyze_held
from Buyer.fast import Graph,native_config
from Buyer.response import ResponseEvaluator
from Buyer.model import normalize,Unsupported
from Buyer.random_consumables import validate_use,value
from pairplay.shopping import AutoBuyer

FIXTURES=Path(__file__).parent/'fixtures/series31'
def fixture(name):
    q=json.loads((FIXTURES/(name+'.json')).read_text());q['buyer']={'model':'graph-fast','live_execution':True};return q

def bridge_adapter():
    root=Path(__file__).resolve().parents[1]
    project=Path(os.environ.get('DERISOR_BRIDGE_PROJECT',root.parent.parent/'capangas/derisor-bridge'))
    path=project/'engine_adapter.py'
    if not path.is_file():raise unittest.SkipTest('Bridge converter unavailable')
    spec=importlib.util.spec_from_file_location('series31_adapter',path);module=importlib.util.module_from_spec(spec);exec(compile(path.read_bytes(),str(path),'exec'),module.__dict__);return module

class RecordedPackTests(unittest.TestCase):
    def test_priestess_beats_one_dollar_hermit_without_fake_native_planets(self):
        q=fixture('D0000001-pack-11');before=deepcopy(q);r=analyze_pack(q)
        self.assertEqual(q,before);self.assertEqual(r['buylist'][0]['items'][0]['name'],'The High Priestess')
        p=r['buylist'][0];self.assertEqual(p['items'][0]['cost'],0)
        self.assertGreater(p['random_effect']['gain'],0);self.assertEqual(p['random_effect']['resource'],2)
        self.assertEqual(p['prediction']['mean_score_per_played_hand'],r['baseline']['mean_score_per_played_hand'])

    def test_irrelevant_free_planet_is_not_discarded(self):
        r=analyze_pack(fixture('D0000001-pack-7'))
        self.assertEqual(r['action']['type'],'choose_pack_item');self.assertEqual(r['buylist'][0]['items'][0]['kind'],'Planet')
        self.assertEqual(len(r['buylist'][0]['selection_priority']),len(r['selection_order']))

    def test_wheel_is_available_and_has_real_quarter_probability(self):
        q=fixture('D0000002-pack-3');r=analyze_pack(q)
        p=next(p for p in r['buylist'] if p['items'] and p['items'][0]['name']=='The Wheel of Fortune')
        self.assertEqual(p['random_effect']['success_probability'],.25)
        self.assertEqual(p['random_effect']['edition_weights'],{'foil':.5,'holo':.35,'polychrome':.15})
        self.assertGreater(p['random_effect']['gain'],0)
        c=normalize(q);e=ResponseEvaluator();g=Graph(c,e.evaluate(native_config(c)))
        c['jokers'].append({'name':'Oops! All 6s','id':'oops','kind':'Joker'})
        g=Graph(c,g.baseline);self.assertEqual(value(g,{'name':'The Wheel of Fortune'})['success_probability'],.5)
        e.close()

    def test_full_storage_and_editioned_jokers_are_not_invented_opportunities(self):
        c=normalize(fixture('D0000001-pack-11'));c['raw']['consumable_limit']=0
        with self.assertRaises(Unsupported):validate_use(c,{'name':'The High Priestess'})
        c['raw']['consumable_limit']=2;c['raw']['consumables']=[{'name':'The Emperor','id':'held'}]*2
        self.assertEqual(validate_use(c,{'name':'The Emperor','_held_use':True}),1)
        for row in c['jokers']:row['edition_key']='e_negative'
        with self.assertRaises(Unsupported):validate_use(c,{'name':'The Wheel of Fortune'})

    def test_pack_executor_forwards_the_actual_model(self):
        s=fixture('D0000001-pack-7');r={'action':{'type':'skip_pack'}}
        bot=AutoBuyer(options={'model':'graph-fast'})
        with patch('Buyer.market.analyze_pack',return_value=r) as analyze:
            bot.next_action(s,Mock())
        self.assertEqual(analyze.call_args.args[0]['buyer']['model'],'graph-fast')

    def test_generated_planet_is_used_before_leaving_shop_and_ack_is_not_completion(self):
        s=fixture('D0000001-pack-7');g=s['state'];g['phase']='SHOP';g['consumables']=[{**g['pack']['cards'][0],'id':'owned-planet','set':'Planet'}]
        s['actions_available']=[{'type':'use_consumable','parameters':{'id':{'item_ids':['owned-planet']}}}]
        bot=AutoBuyer(options={'model':'graph-fast'});action=bot.next_action(s,Mock())
        self.assertEqual(action,{'type':'use_consumable','id':'owned-planet'});bot.sent(s)
        q=deepcopy(s);q['action_revision']+=1
        self.assertIsNone(bot.next_action(q,Mock()))
        q['state']['consumables']=[];self.assertTrue(bot._confirmed(q))

class GeneratedCompletionTests(unittest.TestCase):
    def test_consumed_emperor_is_not_complete_before_generated_cards_arrive(self):
        s=fixture('emperor-held');s['state']['phase']='SHOP'
        bot=AutoBuyer();bot.proposed={'type':'use_consumable','id':s['state']['consumables'][0]['id']};bot.sent(s)
        self.assertEqual(bot.pending['expected_generated'],2)
        q=deepcopy(s);q['action_revision']+=1;q['state']['consumables']=[]
        self.assertFalse(bot._confirmed(q))
        q['state']['consumables']=[{'id':'new-1','name':'The Fool'}]
        self.assertFalse(bot._confirmed(q))
        q['state']['consumables'].append({'id':'new-2','name':'Strength'})
        self.assertTrue(bot._confirmed(q))

    def test_native_hand_preparation_uses_the_same_generation_confirmation(self):
        s=fixture('emperor-held');bot=AutoBuyer()
        bot.proposed={'type':'use_consumable','id':s['state']['consumables'][0]['id']};bot.sent(s)
        q=deepcopy(s);q['action_revision']+=1;q['state']['consumables']=[]
        self.assertFalse(bot._confirmed(q))
        q['state']['consumables']=[{'id':'one'},{'id':'two'}]
        self.assertTrue(bot._confirmed(q))

    def test_pack_priestess_waits_for_actual_planets_after_pack_closes(self):
        s=fixture('D0000001-pack-11');row=next(r for r in s['state']['pack']['cards'] if r['name']=='The High Priestess')
        bot=AutoBuyer();bot.proposed={'type':'choose_pack_item','id':row['id']};bot.sent(s)
        q=deepcopy(s);q['action_revision']+=1;q['state']['phase']='SHOP'
        self.assertFalse(bot._confirmed(q))
        q['state']['consumables']=[{'id':'new-1','name':'Pluto'},{'id':'new-2','name':'Mars'}]
        self.assertTrue(bot._confirmed(q))

class NativePreparationTests(unittest.TestCase):
    def test_recorded_emperor_returns_a_native_preparation_then_reobserves(self):
        s=fixture('emperor-held');adapter=bridge_adapter();root=Path(__file__).resolve().parents[1]
        r=adapter.choose(s,root);self.assertEqual(r['bridge_action']['type'],'use_consumable')
        self.assertEqual(r['bridge_action']['id'],s['state']['consumables'][0]['id'])
        self.assertTrue(r['random_outcome_requires_observation'])

    def test_known_unmodeled_tarot_occupies_slot_without_being_used_or_sold(self):
        s=fixture('emperor-held');s['state']['consumables'][0]['name']='The Fool'
        a=bridge_adapter();root=Path(__file__).resolve().parents[1];_,state,_,_=a._make_state(s,root)
        self.assertEqual(state.items[0].effect,'ITEM_UNMODELED')
        r=a.choose(s,root);self.assertNotEqual(r['bridge_action'].get('id'),s['state']['consumables'][0]['id'])
        self.assertEqual(r['consumable_coverage']['held_without_native_effect'],['The Fool'])

    def test_mouth_preserves_native_pair_and_improves_before_locking(self):
        a=bridge_adapter();root=Path(__file__).resolve().parents[1];s=fixture('mouth-first')
        _,state,hand,_=a._make_state(s,root)
        self.assertTrue(state.hand_type_commitment)
        state.hand_type_commitment=False
        old=d.decide(state);self.assertEqual(old['evaluation']['hand'],'High Card')
        result=a.choose(s,root)
        self.assertEqual(result['evaluation']['hand'],'Pair')
        self.assertEqual(result['bridge_action']['type'],'discard_cards')
        protected={r['id'] for r in hand if r['rank_id']==13}
        self.assertFalse(protected&set(result['bridge_action']['cards']))
        self.assertGreater(result['decision_context']['redraw_expected_capped_score_lower_bound'],19998)
        s['state']['blind']['disabled']=True
        self.assertFalse(a._make_state(s,root)[1].hand_type_commitment)

class LockedTypeRecoveryTests(unittest.TestCase):
    def test_exact_public_type_probability_matches_exhaustive_draws(self):
        from itertools import combinations
        from collections import Counter
        from tests.test_buyer import card
        hand=[card(r) for r in (2,2,3,4,5)]
        deck=[card(r) for r in (3,6,7,8)]
        forbidden=[name for name in d.available_hand_types(d.GameState(10000,hand+deck)) if name!='TWO_PAIR']
        # All enum types, including types absent from this particular pool.
        from Buyer.model import HANDS
        forbidden=sorted(set(HANDS.values())-{'TWO_PAIR'})
        state=d.GameState(10000,hand,deck=deck,hands=2,discard=2,forbidden_hands=forbidden,hand_type_commitment=True)
        q=d.decide_blind(state)
        self.assertEqual(q['action']['type'],'DISCARD_CARDS')
        ids={r['id'] for r in q['action']['targets']};kept=[c for c in hand if c.id not in ids]
        draws=list(combinations(deck,len(ids)))
        exact=sum(sum(n>=2 for n in Counter(c.level for c in kept+list(extra)).values())>=2 for extra in draws)/len(draws)
        self.assertAlmostEqual(q['decision_context']['type_recovery_probability'],exact)
        with self.assertRaises(d.Error):d.decide_blind(state,allow_discard=False)

    def test_all_rank_recovery_events_match_brute_force_with_stone_mass(self):
        from collections import Counter
        from itertools import combinations
        from tests.test_buyer import card
        from Buyer.model import HANDS
        predicates={
            'PAIR':lambda counts:sum(n>=2 for n in counts)>=1,
            'TWO_PAIR':lambda counts:sum(n>=2 for n in counts)>=2,
            'THREE_OF_A_KIND':lambda counts:max(counts,default=0)>=3,
            'FULL_HOUSE':lambda counts:sum(n>=2 for n in counts)>=2 and max(counts,default=0)>=3,
            'FOUR_OF_A_KIND':lambda counts:max(counts,default=0)>=4,
            'FIVE_OF_A_KIND':lambda counts:max(counts,default=0)>=5}
        hand=[card(r) for r in (2,3,4,5,6)]
        deck=[card(r) for r in (2,2,2,2,3,3,3)]+[card(0,enchant='ENCHANT_STONE')]
        for goal,predicate in predicates.items():
            with self.subTest(goal=goal):
                state=d.GameState(1000000,hand,deck=deck,hands=2,discard=2,hand_type_commitment=True,
                    forbidden_hands=sorted(set(HANDS.values())-{goal}))
                q=d.decide_blind(state);ids={r['id'] for r in q['action']['targets']}
                held=[c for c in hand if c.id not in ids];draws=list(combinations(deck,len(ids)))
                exact=sum(predicate(list(Counter(c.level for c in held+list(extra) if c.enchant!='ENCHANT_STONE').values())) for extra in draws)/len(draws)
                self.assertAlmostEqual(q['decision_context']['type_recovery_probability'],exact)

    def test_recorded_locked_two_pair_can_recover_without_illegal_high_card(self):
        q=fixture('mouth-first');q['state']['hands_played']=1
        q['state']['blind']['debuff_text']='Play only 1 hand type this round [Two Pair]'
        r=bridge_adapter().choose(q,Path(__file__).resolve().parents[1])
        self.assertEqual(r['bridge_action']['type'],'discard_cards')
        self.assertEqual(r['evaluation_scope'],'legal_type_recovery_probability')
        self.assertGreater(r['decision_context']['type_recovery_probability'],0)
        self.assertEqual(r['win_probability_scope'],'not_estimated_for_type_recovery')

if __name__=='__main__':unittest.main()
