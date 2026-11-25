"""Signed, Ante-dependent graph values reach actual Buyer choices and previews."""
from copy import deepcopy
import importlib.util
from pathlib import Path
from unittest.mock import patch
import unittest

from Buyer.graph import base_value,validate_editor_data
from Buyer.connections import PriorityCache
from Buyer.model import normalize
from Buyer import purchase,market
from tests.test_buyer import state,card

ROOT=Path(__file__).resolve().parents[1]


def rules(base=0,step=0,items=None):
    return dict(schema_version=1,edges=[],global_value=dict(base=base,per_ante=step),item_values=items or {})


class BaseValueTests(unittest.TestCase):
    def test_global_and_item_values_can_increase_decrease_and_cross_zero(self):
        edits=rules(1,-.25,{'Splash':dict(base=-.5,per_ante=.1)})
        for ante in (1,2,5,8):
            actual=base_value({'name':'Splash'},dict(ante=ante,_graph_edits=edits))
            self.assertAlmostEqual(actual['value'],1-.25*(ante-1)-.5+.1*(ante-1))
        self.assertLess(base_value({'name':'Joker'},dict(ante=8,_graph_edits=edits))['value'],0)
        self.assertEqual(base_value({'name':'Splash'},{'_graph_edits':{'edges':[]}})['value'],0)

    def test_invalid_formulas_are_rejected_instead_of_ignored(self):
        for value in (True,float('nan'),float('inf'),'2',10001):
            for key in ('base','per_ante'):
                edits=rules();edits['global_value'][key]=value
                with self.assertRaises(ValueError):validate_editor_data(edits)
        for item in ({'base':1},{'base':1,'per_ante':0,'typo':2},False):
            with self.assertRaises(ValueError):validate_editor_data(rules(items={'Splash':item}))

    def test_priority_cache_changes_when_formula_or_ante_changes(self):
        config=normalize(state());config['_graph_edits']=rules();row=dict(name='Splash',kind='Joker',cost=1)
        cache=PriorityCache();old=cache.priority(row,config)[0][0]
        config['_graph_edits']=rules(2,.5)
        self.assertAlmostEqual(cache.priority(row,config)[0][0]-old,2)
        config['ante']=3
        self.assertAlmostEqual(cache.priority(row,config)[0][0]-old,3)
        self.assertEqual(cache.misses,3)

    def shop(self,edits,**changes):
        snapshot=state(**{'target_score':1,'offers':[dict(id='splash',name='Splash',kind='Joker',cost=3)],**changes})
        original=purchase.normalize
        def configured(raw):
            result=original(raw);result['_graph_edits']=deepcopy(edits);return result
        with patch.object(purchase,'normalize',side_effect=configured):return purchase.analyze_shop(snapshot)

    def test_common_value_changes_buy_vs_save_and_declines_by_ante(self):
        edits=rules(1,-.25)
        early=self.shop(edits,ante=1);late=self.shop(edits,ante=5)
        self.assertEqual(early['buylist'][0]['items'][0]['name'],'Splash')
        self.assertEqual(early['buylist'][0]['policy_base_value'],1)
        self.assertEqual(late['buylist'][0]['plan_id'],'save')
        self.assertEqual(self.shop(rules())['buylist'][0]['plan_id'],'save')

    def test_item_override_can_penalize_a_purchase_and_never_funds_an_impossible_one(self):
        self.assertEqual(self.shop(rules(1,items={'Splash':dict(base=-2,per_ante=0)}))['buylist'][0]['plan_id'],'save')
        report=self.shop(rules(100),money=1)
        self.assertFalse(report['buylist'][0]['items'])

    def test_base_value_does_not_override_immediate_survival(self):
        snapshot=state([card()],target_score=70,offers=[dict(id='joker',name='Joker',kind='Joker',cost=1)])
        original=purchase.normalize
        def configured(raw):
            result=original(raw);result['_graph_edits']=rules(-100);return result
        with patch.object(purchase,'normalize',side_effect=configured):report=purchase.analyze_shop(snapshot)
        self.assertEqual(report['buylist'][0]['items'][0]['name'],'Joker')
        self.assertEqual(report['buylist'][0]['prediction']['model_clear_probability_interval'][0],1)

    def test_negative_owned_value_encourages_replacement_even_with_a_free_slot(self):
        owned=[dict(id='old',name='Joker',kind='Joker',sell_value=2,
                    engine=dict(effect='JOCKER_FLAT_CHIPS',amount=1))]
        edits=rules(items={'Joker':dict(base=1,per_ante=-.5),'Splash':dict(base=.3,per_ante=0)})
        early=self.shop(edits,ante=1,jokers=owned)
        late=self.shop(edits,ante=5,jokers=owned)
        self.assertEqual(early['buylist'][0]['sell_ids'],[])
        winner=late['buylist'][0]
        self.assertEqual(winner['sell_ids'],['old'])
        self.assertAlmostEqual(winner['policy_base_value'],1.3)
        self.assertEqual(winner['policy_base_trace']['removed_total'],-1)
        self.assertAlmostEqual(winner['policy_base_trace']['acquired_total'],.3)

    def test_retirement_pressure_cannot_remove_the_joker_that_keeps_the_build_alive(self):
        report=self.shop(rules(items={'Joker':dict(base=-100,per_ante=0),
                                     'Splash':dict(base=1,per_ante=0)}),
            target_score=70,jokers=[dict(id='essential',name='Joker',sell_value=2)])
        self.assertEqual(report['buylist'][0]['sell_ids'],[])

    def test_revealed_pack_applies_the_item_value_once(self):
        snapshot=state(target_score=1,phase='PLANET_PACK',hand=[],
            pack=dict(choices_left=1,cards=[dict(id=n,name=n,set='Planet') for n in ('Pluto','Earth')]))
        original=market.normalize
        def configured(raw):
            result=original(raw);result['_graph_edits']=rules(items={'Earth':dict(base=2,per_ante=0)});return result
        with patch.object(market,'normalize',side_effect=configured):report=market.analyze_pack(snapshot)
        self.assertEqual(report['action']['id'],'Earth')

    def test_editor_preview_uses_the_same_formula_without_growth_weight_scaling_it(self):
        spec=importlib.util.spec_from_file_location('graph_base_editor',ROOT/'human_data/buyer/graph_editor_server.py')
        editor=importlib.util.module_from_spec(spec);spec.loader.exec_module(editor)
        body=dict(selected=['Joker'],ante=3,money=20,policies={'growth':{'weight':4}})
        plain=editor.build_preview(dict(body,graph_edits=rules()))
        changed=editor.build_preview(dict(body,graph_edits=rules(.5,.1,{'Hologram':dict(base=2,per_ante=-.2)})))
        old=next(r for r in plain['ranking'] if r['name']=='Hologram')
        new=next(r for r in changed['ranking'] if r['name']=='Hologram')
        self.assertAlmostEqual(new['intrinsic']['base_value']['value'],2.3)
        self.assertAlmostEqual(new['strength']-old['strength'],2.3)
        self.assertEqual(new['intrinsic']['growth_strength'],old['intrinsic']['growth_strength'])
        with self.assertRaises(ValueError):editor.validate_edits(rules(items={'missing':dict(base=1,per_ante=0)}),{'items':{}})
