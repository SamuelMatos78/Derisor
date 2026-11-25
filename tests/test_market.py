"""Manually calculable joint-offer controls; no game actions in these tests."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import re
import unittest
import zipfile
from unittest.mock import Mock

from Buyer.model import normalize, candidate
from Buyer.evaluate import Evaluator
from Buyer.market import (forecast, worlds, analyze_pack, best_observed,
                         generation, DATA, pack_spec, _mixture)
from Buyer.purchase import analyze_shop
from Buyer.pricing import price_table
from Buyer.shop_search import reroll_distribution
from pairplay.shopping import AutoBuyer
from pairplay.balatrobot import InvalidState
from tests import test_shopping as shopping


def state(*, money=80, slots=2):
    s=shopping.SurplusShoppingTests().shop(money=money,ante=1)
    s['state']['shop_analysis']['generation']={
        'weights':{'Planet':.1,'Spectral':.9},
        'eligible':{'Planet':['Pluto'],'Spectral':['Aura']},'slots_per_reroll':slots}
    s['state']['shop_analysis']['market_schema_version']=1
    s['state']['shop_analysis']['pricing']={'schema_version':1,'discount_percent':0,'inflation':0,'edition_rate':1}
    return s


def compute(s,offer=None):
    config=normalize(s);engine=Evaluator();baseline=engine.evaluate(config)
    return forecast(config,engine,baseline,offer=offer)


class JointRerollTests(unittest.TestCase):
    def test_weighted_pack_hand_strata_do_not_claim_iid_score_precision(self):
        a={'mean_round_score':16,'mean_score_per_played_hand':16,'discounted_clearance_utility':1,
           'terminal_cash':10,'terminal_liquidation_wealth':10,'cash_after_purchase':10,
           'next_interest':2,'clearance_margin':.5,'clear_probability_interval':[1,1],
           'model_clear_probability_interval':[1,1]}
        b={**a,'mean_round_score':52,'mean_score_per_played_hand':52}
        r=_mixture([(a,.9),(b,.1)],False,a,.05,iid=False)
        self.assertAlmostEqual(r['mean_score_per_played_hand'],19.6)
        self.assertIsNone(r['offer_score_standard_error'])
        self.assertAlmostEqual(r['offer_effective_sample_size'],1/.82)
        self.assertEqual(r['offer_probability_error'],1)

    def test_two_slots_value_shared_affordable_purchases_and_exact_probability(self):
        s=state();before=deepcopy(s);r=compute(s)
        self.assertTrue(r['prediction']['offer_distribution_exact'])
        self.assertAlmostEqual(r['probability_any_purchase'],.19)
        self.assertAlmostEqual(r['selected_items_expected_count']['Pluto'],.2)
        # 0/1/2 upgrades score 16/52/108; masses .81/.18/.01.
        self.assertAlmostEqual(r['prediction']['mean_score_per_played_hand'],23.4)
        self.assertAlmostEqual(r['expected_total_spend'],5+.2*3)
        self.assertEqual(s,before)

    def test_one_two_and_three_slots_are_distinct(self):
        predictions=[compute(state(slots=n)) for n in (1,2,3)]
        self.assertAlmostEqual(predictions[0]['probability_any_purchase'],.1)
        self.assertAlmostEqual(predictions[2]['probability_any_purchase'],1-.9**3)
        self.assertTrue(all(a['prediction']['mean_score_per_played_hand']<b['prediction']['mean_score_per_played_hand']
                            for a,b in zip(predictions,predictions[1:])))

    def test_no_compulsory_interest_balance_or_default_two_reroll_cap(self):
        s=state(money=20);s['buyer']={'rerolls_used':3,'reroll_spent':18}
        r=analyze_shop(s)
        self.assertEqual(r['recommended_action'],'reroll_shop')
        self.assertEqual(r['reroll']['mandatory_interest_reserve'],0)
        self.assertLess(r['reroll']['prediction']['next_interest'],r['baseline']['next_interest'])

    def test_joint_plan_cannot_pay_for_each_slot_from_the_same_money(self):
        s=state(money=8)
        s['state']['shop_analysis']['generation'].update(weights={'Planet':1})
        r=compute(s)
        self.assertEqual(r['selected_items_expected_count']['Pluto'],1)
        self.assertEqual(r['expected_total_spend'],8)
        self.assertEqual(r['prediction']['mean_score_per_played_hand'],52)

    def test_voucher_modified_rates_and_card_generation_are_used_once(self):
        s=state();g=s['state']['shop_analysis']['generation']
        g.update(weights={'Playing Card':4,'Tarot':32,'Planet':4},eligible={'Tarot':['Strength'],'Planet':['Pluto']})
        s['state']['vouchers']=[{'id':'v_magic_trick'},{'id':'v_tarot_tycoon'}]
        config=normalize(s)
        self.assertEqual(generation(config,reroll=True)['weights'],g['weights'])
        layouts,exact=worlds(config,slots=2)
        self.assertFalse(exact)
        names=[r['kind'] for rows,_ in layouts for r in rows]
        self.assertIn('Playing Card',names);self.assertIn('Tarot',names)
        s['state']['shop_analysis']['generation']['weights']['Playing Card']=0
        layouts,_=worlds(normalize(s),slots=2)
        self.assertNotIn('Playing Card',[r['kind'] for rows,_ in layouts for r in rows])

    def test_illusion_playing_card_prices_are_part_of_the_weighted_table(self):
        s=state();s['state']['vouchers']=[{'id':'v_illusion'}]
        s['state']['shop_analysis']['generation'].update(weights={'Playing Card':1})
        c=normalize(s);table=price_table(c,reroll_distribution(c))
        self.assertEqual(table['covered_slot_mass'],1)
        self.assertAlmostEqual(table['categories']['Playing Card']['conditional_mean_price'],1.56)

    def test_reroll_does_not_restore_or_generate_pack_and_voucher_offers(self):
        s=state();s['state']['offers']=[
            {'id':'upper','name':'Mercury','kind':'Planet','cost':3},
            {'id':'pack','name':'Mega Celestial Pack','kind':'Booster','cost':8},
            {'id':'voucher','name':'Seed Money','kind':'Voucher','cost':10}]
        g=generation(normalize(s),reroll=True)
        self.assertIn('Mercury',g['eligible']['Planet'])
        self.assertNotIn('Mega Celestial Pack',g['eligible']['Planet'])
        r=compute(s)
        self.assertEqual(r['renewed_areas'],['jokers'])
        self.assertIn('boosters',r['retained_areas'])

    def test_explicit_user_disable_and_missing_slots_are_reported(self):
        s=state();s['buyer']={'max_rerolls_per_shop':0}
        self.assertIn('explicit user',analyze_shop(s)['reroll']['reason'])
        s=state();del s['state']['shop_analysis']['generation']['slots_per_reroll']
        self.assertIn('slot',analyze_shop(s)['reroll']['reason'])

    def test_equal_observed_two_card_plan_is_bought_instead_of_rolling_again(self):
        s=state();s['state']['shop_analysis']['generation'].update(weights={'Planet':1})
        s['state']['offers']=[{'id':str(i),'name':'Pluto','kind':'Planet','cost':3} for i in range(2)]
        r=analyze_shop(s)
        self.assertFalse(r['reroll']['recommended'])
        self.assertEqual(len(r['buylist'][0]['items']),1)
        self.assertEqual(r['buylist'][0]['prediction']['mean_score_per_played_hand'],52)
        # A new observed state authorizes the second upgrade; no joint tree.
        s['state']['money']-=3;s['state']['poker_hand_levels']={'High Card':2}
        s['state']['offers']=s['state']['offers'][1:]
        again=analyze_shop(s)
        self.assertEqual(again['buylist'][0]['prediction']['mean_score_per_played_hand'],108)

    def test_two_target_tarots_use_the_native_policy_sequentially(self):
        s=state();s['state'].update(full_deck=[{'rank_id':14,'suit':'Hearts'}, {'rank_id':14,'suit':'Clubs'}],hand_limit=2)
        s['state']['shop_analysis']['next_blind']['score']=10000
        c=normalize(s)
        for i,name in enumerate(('The Empress','The Hierophant')):
            c=candidate(c,{'id':str(i),'name':name,'kind':'Tarot','cost':3})
        r=Evaluator().evaluate(c)
        # C puts Mult on both Aces, then Bonus on one: (10+22+30)*(2+4).
        self.assertEqual(r['mean_score_per_played_hand'],372)

    def test_supported_joker_purchase_can_make_search_worthwhile(self):
        s=state();s['state']['jokers']=[{'id':'bull','name':'Bull','visible_properties':{'extra':2}}]
        g=s['state']['shop_analysis']['generation'];g.update(weights={'Joker':1},eligible={'Joker':['Joker']})
        r=analyze_shop(s)
        self.assertTrue(r['reroll']['recommended'])
        self.assertGreater(r['reroll']['selected_items_expected_count'].get('Joker',0),0)

    def test_generated_growth_jokers_start_with_their_actual_fresh_values(self):
        s=state();g=s['state']['shop_analysis']['generation']
        g.update(weights={'Joker':1},eligible={'Joker':['Ice Cream']})
        s['state']['shop_analysis']['pricing']['edition_rate']=0
        r=compute(s)
        self.assertGreater(r['selected_items_expected_count'].get('Ice Cream',0),0)
        self.assertGreaterEqual(r['prediction']['mean_score_per_played_hand'],116)

    def test_duplicate_exclusion_changes_joint_mass_and_showman_restores_duplicates(self):
        s=state();g=s['state']['shop_analysis']['generation']
        g.update(weights={'Planet':1},eligible={'Planet':['Pluto','Mercury']})
        layouts,exact=worlds(normalize(s),slots=2)
        self.assertTrue(exact)
        self.assertEqual(len(layouts),2)
        self.assertTrue(all({r['name'] for r in rows}=={'Pluto','Mercury'} for rows,_ in layouts))
        s['state']['jokers']=[{'id':'showman','name':'Showman'}]
        layouts,_=worlds(normalize(s),slots=2)
        self.assertAlmostEqual(sum(p for rows,p in layouts if all(r['name']=='Pluto' for r in rows)),.25)


class PackValuationTests(unittest.TestCase):
    def pack_case(self,choose=1):
        s=state();s['state']['shop_analysis']['generation'].update(weights={'Planet':1},special_allowed={'The Soul':False,'Black Hole':False})
        offer={'id':'pack','name':'test pack','kind':'Booster','cost':4,
               'pack':{'kind':'Celestial','size':5,'choose':choose}}
        return s,offer

    def test_pack_cost_is_paid_once_and_only_allowed_choices_are_used(self):
        s,offer=self.pack_case(1);one=compute(s,offer)
        offer['pack']['choose']=2;two=compute(s,offer)
        self.assertEqual(one['expected_total_spend'],4)
        self.assertEqual(two['expected_total_spend'],4)
        self.assertEqual(one['selected_items_expected_count']['Pluto'],1)
        self.assertEqual(two['selected_items_expected_count']['Pluto'],2)
        self.assertEqual(one['prediction']['mean_score_per_played_hand'],16)
        self.assertEqual(two['prediction']['mean_score_per_played_hand'],16)
        self.assertAlmostEqual(two['graph_expected_gain'],2*one['graph_expected_gain'])
        self.assertEqual(two['simulated_layouts'],0)

    def test_public_booster_catalog_has_real_buffoon_and_mega_shapes(self):
        self.assertEqual(len(DATA['packs']),32)
        normal=pack_spec({'center_key':'p_buffoon_normal_1'})
        mega=pack_spec({'center_key':'p_celestial_mega_1'})
        self.assertEqual((normal['size'],normal['choose']),(2,1))
        self.assertEqual((mega['size'],mega['choose']),(5,2))

    def test_pack_plan_can_beat_an_observed_single_planet(self):
        s,offer=self.pack_case(2);s['state']['offers']=[offer,{'id':'p','name':'Pluto','kind':'Planet','cost':3}]
        s['buyer']={'max_rerolls_per_shop':0}
        r=analyze_shop(s)
        self.assertEqual(r['buylist'][0]['action'],'open_pack')
        self.assertEqual(r['buylist'][0]['net_cost'],4)

    def test_revealed_planet_bypasses_storage_capacity_and_second_charge(self):
        s,_=self.pack_case();s['state'].update(phase='PLANET_PACK',money=0,hand=[],consumable_limit=0,
            pack={'choices_left':2,'cards':[{'id':'a','name':'Pluto','set':'Planet'},{'id':'b','name':'Pluto','set':'Planet'}]})
        before=deepcopy(s);r=analyze_pack(s)
        self.assertEqual(r['action']['type'],'choose_pack_item')
        self.assertEqual(r['prediction']['mean_score_per_played_hand'],52) # One current choice, not both future upgrades.
        self.assertEqual(r['prediction']['cash_after_purchase'],0)
        self.assertEqual(s,before)

    def test_pack_tarot_targets_are_visible_cards_and_native_selected(self):
        s,_=self.pack_case();s['state'].update(phase='TAROT_PACK',consumable_limit=0,
            full_deck=[{'rank_id':14,'suit':'Hearts'},{'rank_id':2,'suit':'Clubs'}],
            hand=[{'id':'visible-ace','rank_id':14,'suit':'Hearts'},{'id':'visible-two','rank_id':2,'suit':'Clubs'}],
            pack={'choices_left':1,'cards':[{'id':'empress','name':'The Empress','set':'Tarot'}]})
        r=analyze_pack(s)
        self.assertEqual(r['action']['type'],'choose_pack_item')
        self.assertTrue(set(r['action']['cards'])<={'visible-ace','visible-two'})
        self.assertTrue(r['action']['cards'])

    def test_unknown_effect_is_a_skippable_choice_with_explicit_coverage(self):
        s,_=self.pack_case();s['state'].update(phase='SPECTRAL_PACK',hand=[],
            pack={'choices_left':1,'cards':[{'id':'aura','name':'Aura','set':'Spectral'}]})
        r=analyze_pack(s)
        self.assertEqual(r['action'],{'type':'skip_pack'})
        self.assertTrue(r['excluded_choices'])

    def test_spectral_black_hole_applies_one_level_without_inventory_space(self):
        s,_=self.pack_case();s['state'].update(phase='SPECTRAL_PACK',hand=[],consumable_limit=0,
            pack={'choices_left':1,'cards':[{'id':'hole','name':'Black Hole','set':'Spectral'}]})
        r=analyze_pack(s)
        self.assertEqual(r['action']['id'],'hole')
        self.assertEqual(r['prediction']['mean_score_per_played_hand'],52)

    def test_buffoon_and_standard_pack_generation_have_separate_models(self):
        s,_=self.pack_case();g=s['state']['shop_analysis']['generation']
        g.update(weights={'Joker':1},eligible={'Joker':['Joker']})
        s['state']['shop_analysis']['pricing']['edition_rate']=0
        buffoon={'id':'buf','cost':4,'pack':{'kind':'Buffoon','size':2,'choose':1}}
        r=compute(s,buffoon)
        self.assertEqual(r['prediction']['mean_score_per_played_hand'],16)
        self.assertEqual(r['conditional_reveal_estimate']['mean_score_per_played_hand'],80)
        self.assertEqual(sum(r['selected_items_expected_count'].values()),1)
        standard={'id':'std','cost':4,'pack':{'kind':'Standard','size':5,'choose':2}}
        s['buyer']={'offer_samples':4}
        r=compute(s,standard)
        self.assertEqual(r['expected_total_spend'],4)
        self.assertLessEqual(sum(r['selected_items_expected_count'].values()),2)

    def test_telescope_guarantees_only_first_slot_and_omen_requires_ownership(self):
        s=state();g=s['state']['shop_analysis']['generation']
        g.update(weights={'Planet':1},eligible={'Planet':['Pluto','Mercury']},telescope_hand='High Card',
                 special_allowed={'The Soul':False,'Black Hole':True})
        s['state']['vouchers']=[{'id':'v_telescope'}]
        layouts,_=worlds(normalize(s),slots=2,pack_kind='Celestial')
        self.assertTrue(all(rows[0]['name']=='Pluto' for rows,_ in layouts))
        self.assertAlmostEqual(sum(p for rows,p in layouts if rows[1]['name']=='Black Hole'),.003)
        g.update(eligible={'Tarot':['The Empress'],'Spectral':['Talisman']},special_allowed={'The Soul':False,'Black Hole':False})
        layouts,_=worlds(normalize(s),slots=1,pack_kind='Arcana')
        self.assertTrue(all(rows[0]['kind']=='Tarot' for rows,_ in layouts))
        s['state']['vouchers']=[{'id':'v_omen_globe'}]
        layouts,_=worlds(normalize(s),slots=1,pack_kind='Arcana')
        self.assertAlmostEqual(sum(p for rows,p in layouts if rows[0]['kind']=='Spectral'),.2)


GAME=Path.home()/'.local/share/Steam/steamapps/common/Balatro/Balatro.exe'


@unittest.skipUnless(GAME.is_file(),'installed vanilla game unavailable')
class InstalledPackCatalogTests(unittest.TestCase):
    def test_all_pack_shapes_and_base_costs_match_installed_game(self):
        with zipfile.ZipFile(GAME) as source:
            text=source.read('game.lua').decode()
        found={}
        for line in text.splitlines():
            key=re.match(r'\s*(p_\w+)\s*=',line)
            if not key:continue
            def q(field):
                value=re.search(field+r'''\s*=\s*(['"])(.*?)\1''',line)
                return value[2] if value else None
            def n(field):
                value=re.search(field+r'\s*=\s*(\d+)',line)
                return int(value[1]) if value else None
            if q('set')=='Booster':
                found[key[1]]={'name':q('name'),'kind':q('kind'),'size':n('extra'),'choose':n('choose'),'base_cost':n('cost'),'weight':float(re.search(r'weight\s*=\s*([0-9.]+)',line)[1])}
        self.assertEqual(DATA['packs'],found)


class MarketExecutionTests(unittest.TestCase):
    def test_pack_purchase_waits_for_revealed_contents_before_choice(self):
        s=state();s['state']['offers']=[{'id':'pack','name':'Celestial Pack','kind':'Booster','cost':4,
                                     'pack':{'kind':'Celestial','size':3,'choose':1}}]
        s['state']['shop_analysis']['generation'].update(weights={'Planet':1})
        s['buyer']={'max_rerolls_per_shop':0}
        s['actions_available']=[{'type':'buy_item','parameters':{'id':{'item_ids':['pack']}}}]
        bot=AutoBuyer();self.assertEqual(bot.next_action(s,Mock()),{'type':'buy_item','id':'pack'});bot.sent(s)
        self.assertIsNone(bot.next_action(s,Mock()))
        opened=deepcopy(s);opened['action_revision']=2;opened['state'].update(phase='PLANET_PACK',money=76,hand=[],
            pack={'choices_left':1,'cards':[{'id':'planet','name':'Pluto','set':'Planet'}]})
        opened['actions_available']=[{'type':'choose_pack_item','parameters':{'id':{'item_ids':[{'id':'planet'}]}}}]
        self.assertEqual(bot.next_action(opened,Mock()),{'type':'choose_pack_item','id':'planet'})

    def test_reroll_confirmation_checks_that_pack_ids_were_retained(self):
        s=state();s['state']['shop']={'jokers':[],'boosters':[{'id':'fixed-pack'}],'vouchers':[]}
        s['state']['offers']=[]
        bot=AutoBuyer();self.assertEqual(bot.next_action(s,Mock()),{'type':'reroll_shop'});bot.sent(s)
        after=deepcopy(s);after['action_revision']=2;after['state']['money']-=5
        after['state']['shop']['jokers']=[{'id':'new-row'}]
        after['state']['shop']['boosters']=[{'id':'unexpected-new-pack'}]
        with self.assertRaisesRegex(InvalidState,'retained'):bot.next_action(after,Mock())


if __name__=='__main__':unittest.main()
