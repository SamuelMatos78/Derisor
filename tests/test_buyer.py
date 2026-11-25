"""Exact numeric controls are separate from purchase-policy scenarios."""
from copy import deepcopy
from dataclasses import replace
from itertools import count
from math import comb, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import derrisor as d
from Buyer.model import (JOKERS, CONSUMABLES, RULES, Unsupported, normalize, candidate, transform, joker, evolve)
from Buyer.evaluate import Evaluator, simulate, horizon, interest
from Buyer.probability import hypergeometric, encounter_probability, formation_probabilities, item_distribution, waiting_cost
from Buyer.history import PerformanceHistory, HistoryObserver, scoring_version
from Buyer.purchase import analyze_shop, make_buylist, compare_deck_transform, synergy_relations

IDS=count()
def card(rank=14,suit=0,**kw):
    return d.Card(f"card-{next(IDS)}",rank,11 if rank==14 else min(rank,10),suit,**kw)

def owned(name="custom",**engine):
    return {"id":f"joker-{next(IDS)}","name":name,"engine":engine,"sell_value":0}

def offer(name="custom",price=2,**engine):
    return {"id":f"offer-{next(IDS)}","name":name,"kind":"Joker","cost":price,"engine":engine,"sell_value":0}

def state(deck=None,**changes):
    s={"money":25,"full_deck":deck if deck is not None else [card()],"hands_left":1,
       "discards_left":0,"hand_limit":1,"target_score":10000,"jokers":[],"offers":[],
       "buyer":{"samples":4,"formation_samples":8,"max_rounds":1,"max_pairs":0}}
    s.update(changes);return s

def plan(report,identity):return next(p for p in report["buylist"] if p["plan_id"]==identity)


class BuyerExactMathTests(unittest.TestCase):
    def test_marginal_chips_mult_and_xmult_match_manual_products(self):
        c=d.Card("ninetyfive",2,95,0)
        chips=offer(price=5,effect="JOCKER_FLAT_CHIPS",amount=100)
        mult=offer(price=5,mult=5)
        s=state([c],jokers=[owned(mult=19),owned(xmult=3)],offers=[chips,mult],target_score=15000)
        result=analyze_shop(s)
        self.assertEqual(result["baseline"]["mean_round_score"],6000)
        self.assertEqual(plan(result,chips["id"])["prediction"]["mean_round_score"],12000)
        self.assertEqual(plan(result,mult["id"])["prediction"]["mean_round_score"],7500)
        self.assertEqual(result["recommended"],chips["id"])

    def test_plus_mult_can_outperform_xmult_and_reverse_with_large_mult(self):
        add=offer(price=2,mult=20);times=offer(price=2,xmult=3)
        small=analyze_shop(state(jokers=[owned(mult=1)],offers=[add,times]))
        self.assertGreater(plan(small,add["id"])["delta_score"],plan(small,times["id"])["delta_score"])
        large=analyze_shop(state(jokers=[owned(mult=99)],offers=[add,times]))
        self.assertGreater(plan(large,times["id"])["delta_score"],plan(large,add["id"])["delta_score"])

    def test_order_optimization_blueprint_and_multiplication_are_native(self):
        j={"id":"flat","name":"Joker","sell_value":1}
        bp={"id":"copy","name":"Blueprint","kind":"Joker","cost":2,"sell_value":1}
        result=analyze_shop(state(jokers=[j],offers=[bp]))
        self.assertEqual(plan(result,"copy")["prediction"]["mean_round_score"],144)
        self.assertEqual(plan(result,"copy")["prediction"]["representative_joker_order"],["copy","flat"])

    def test_money_joker_loses_chips_when_the_purchase_spends_cash(self):
        times=offer(price=8,xmult=3)
        s=state(money=10,jokers=[owned(effect="JOCKER_MONEY_CHIPS",amount=2)],offers=[times])
        result=analyze_shop(s)
        self.assertEqual(result["baseline"]["mean_round_score"],36)
        self.assertEqual(plan(result,times["id"])["prediction"]["mean_round_score"],60)

    def test_correlated_four_kind_jokers_are_not_independent_activation_means(self):
        deck=[card(14,i%4) for i in range(4)]+[card(2)]
        s=state(deck,hand_limit=4,jokers=[owned(effect="JOCKER_CONTAINS_XMULT",hand="FOUR_OF_A_KIND",xmult=4),
                                       owned(effect="JOCKER_CONTAINS_XMULT",hand="FOUR_OF_A_KIND",xmult=4)])
        result=analyze_shop(s)
        self.assertEqual(result["status"],"evaluated")
        self.assertAlmostEqual(result["baseline"]["mean_round_score"],(11648+4*189)/5)
        self.assertAlmostEqual(result["baseline"]["hand_formation"]["probabilities"]["FOUR_OF_A_KIND"],1/5)

    def test_planet_gain_uses_native_hand_level_and_all_multipliers(self):
        s=state(offers=[{"id":"pluto","name":"Pluto","kind":"Planet","cost":3}],jokers=[owned(xmult=3)])
        r=analyze_shop(s)
        self.assertEqual(r["baseline"]["mean_round_score"],48)
        self.assertEqual(plan(r,"pluto")["prediction"]["mean_round_score"],156)
        self.assertEqual(plan(r,"pluto")["delta_score"],108)

    def test_purchase_deck_card_drivers_license_and_steel_count(self):
        steel=[card(2,i%4,enchant="ENCHANT_STEEL") for i in range(16)]
        s=state(steel,hand_limit=1,jokers=[{"id":"license","name":"Driver's License","sell_value":2}])
        self.assertEqual(analyze_shop(s)["baseline"]["mean_round_score"],21)
        s["jokers"]=[{"id":"steel","name":"Steel Joker","sell_value":2}]
        self.assertAlmostEqual(analyze_shop(s)["baseline"]["mean_round_score"],29)


class BuyerProbabilityTests(unittest.TestCase):
    def test_hypergeometric_and_encounter_formula(self):
        self.assertAlmostEqual(hypergeometric(52,4,5,2),comb(4,2)*comb(48,3)/comb(52,5))
        self.assertAlmostEqual(encounter_probability(.1,3),1-.9**3)
        self.assertEqual(waiting_cost(.1,3,5)["reroll_cost"],18)
        self.assertAlmostEqual(waiting_cost(.1,3,5,slots_per_reroll=2)['encounter_probability'],1-.9**6)

    def test_four_eight_duplicate_ranks_and_missing_rank(self):
        deck=[card(14,i%4) for i in range(4)]+[card(2)]
        p=formation_probabilities(deck,4)
        self.assertTrue(p["exact"])
        self.assertEqual(p["probabilities"]["FOUR_OF_A_KIND"],.2)
        eight=[card(14,i%4) for i in range(8)]
        p=formation_probabilities(eight,8)
        self.assertEqual(p["probabilities"]["FIVE_OF_A_KIND"],1)
        self.assertNotIn("STRAIGHT",p["probabilities"])

    def test_full_house_is_selectable_from_eight_cards_and_wild_suits_work(self):
        deck=[card(14,0),card(14,1),card(14,2),card(2,0),card(2,1),card(5,1),card(8,2),card(10,3)]
        p=formation_probabilities(deck,8)
        self.assertEqual(p["probabilities"]["FULL_HOUSE"],1)
        self.assertEqual(p["probabilities"]["PAIR"],1)
        deck=[card(2,0),card(4,0),card(6,0),card(8,0),card(11,2,enchant="ENCHANT_WILD")]
        self.assertEqual(formation_probabilities(deck,5)["probabilities"]["FLUSH"],1)

    def test_four_fingers_shortcut_and_stone_use_native_rules(self):
        deck=[card(2,0),card(4,0),card(6,0),card(8,0)]
        j=[d.Jocker("four",effect="JOCKER_FOUR_FINGERS"),d.Jocker("short",effect="JOCKER_SHORTCUT")]
        self.assertIn("STRAIGHT_FLUSH",formation_probabilities(deck,4,jokers=j)["probabilities"])
        stone=[card(14,0,enchant="ENCHANT_STONE"),card(14,1),card(14,2)]
        self.assertNotIn("THREE_OF_A_KIND",formation_probabilities(stone,3)["probabilities"])

    def test_tarot_copy_can_improve_pair_and_damage_straight_probability(self):
        deck=[d.Card(str(i),r,r,i%4) for i,r in enumerate((2,3,4,5,6,2))]
        before=formation_probabilities(deck,5)["probabilities"]
        changed=transform(deck,{"op":"copy","count":2},["0","4"])
        after=formation_probabilities(changed,5)["probabilities"]
        self.assertGreater(after["PAIR"],before["PAIR"])
        self.assertGreater(before.get("STRAIGHT",0),after.get("STRAIGHT",0))
        self.assertEqual(deck[4].level,6)

    def test_available_pool_is_distinct_from_held_cards(self):
        held=[card(14)]
        pool=[card(14,1)]+[card(2,i%4) for i in range(3)]
        p=formation_probabilities(pool,2,held=held,draws=1)
        self.assertEqual(p["probabilities"]["PAIR"],.25)

    def test_real_catalog_rarity_counts_specific_joker_and_modifiers(self):
        catalog={**JOKERS,**CONSUMABLES}
        generation={"weights":{"Joker":20,"Tarot":4,"Planet":4},
            "eligible":{"Joker":list(JOKERS),"Tarot":[n for n,r in CONSUMABLES.items() if r['category']=='tarot'],
                        "Planet":[n for n,r in CONSUMABLES.items() if r['category']=='planet']}}
        out=item_distribution(catalog,generation)
        self.assertEqual(out["pool_sizes"]["common"],61)
        self.assertAlmostEqual(out["joker_rarity"]["common"],.5)
        self.assertAlmostEqual(out["individual"]["Joker"],.5/61)
        self.assertEqual(out["individual"]["Canio"],0)
        generation["weights"]["Tarot"]=9.6
        changed=item_distribution(catalog,generation)
        self.assertGreater(changed["category"]["Tarot"],out["category"]["Tarot"])
        generation["weights"]["Playing Card"]=4
        self.assertAlmostEqual(item_distribution(catalog,generation)["playing_cards"]["probability_per_slot"],4/37.6)

    def test_showman_and_secret_planets_observe_eligibility(self):
        catalog={**JOKERS,**CONSUMABLES}
        for name,hand in (("Planet X","FIVE_OF_A_KIND"),("Ceres","FLUSH_HOUSE"),("Eris","FLUSH_FIVE")):
            catalog[name]=dict(catalog[name],secret_hand=hand)
        g={"weights":{"Planet":1},"eligible":{"Planet":[n for n,r in CONSUMABLES.items() if r['category']=='planet']}}
        self.assertEqual(item_distribution(catalog,g)["pool_sizes"]["Planet"],9)
        self.assertEqual(item_distribution(catalog,g,played_hands=["FIVE_OF_A_KIND"])["pool_sizes"]["Planet"],10)
        g={"weights":{"Joker":1},"eligible":{"Joker":["Joker","Jolly Joker"]}}
        a=item_distribution(catalog,g,owned=["Joker"])
        b=item_distribution(catalog,g,owned=["Joker"],showman=True)
        self.assertNotIn("Joker",a["individual"])
        self.assertIn("Joker",b["individual"])

    def test_no_pool_or_unobserved_modifier_is_not_fabricated(self):
        self.assertEqual(item_distribution(JOKERS,{})["status"],"missing_shop_weights")
        out=item_distribution(JOKERS,{"weights":{"Joker":20}})
        self.assertEqual(out["status"],"individual_pool_unknown")
        self.assertEqual(out["individual"],{})


class BuyerPolicyTests(unittest.TestCase):
    def test_no_money_zero_slots_eternal_replacement_and_negative_slots(self):
        item=offer(mult=10)
        r=analyze_shop(state(money=0,offers=[item]))
        self.assertEqual(r["recommended"],"save")
        old=owned(mult=4);old['sell_value']=2
        item=offer(price=3,effect="JOCKER_FLAT_CHIPS",amount=50)
        s=state([card(2)],money=2,jokers_capacity=1,jokers=[old],offers=[item])
        r=analyze_shop(s)
        p=next(p for p in r['buylist'] if p['action']=='buy')
        self.assertEqual(p['sell_ids'],[old['id']])
        old['eternal']=True
        self.assertEqual(analyze_shop(s)['recommended'],'save')
        old['eternal']=False;old['edition_key']='negative'
        self.assertEqual(analyze_shop(s)['recommended'],'save')

    def test_interest_is_projected_without_mandatory_savings(self):
        self.assertEqual(interest(24,{}),4)
        self.assertEqual(interest(100,{}),5)
        self.assertEqual(interest(100,{'no_interest':True}),0)
        r=analyze_shop(state(target_score=10,offers=[offer(price=5,mult=20)]))
        best=r['buylist'][0]
        self.assertEqual(best['action'],'buy')
        self.assertGreater(best['interest_lost_next_round'],0)
        self.assertGreater(best['prediction']['surplus_reinvestment_gain'],0)

    def test_progression_degradation_and_early_late_horizons(self):
        deck=[card(r,i%4) for i,r in enumerate((2,3,4,5,6))]
        runner={'id':'runner','name':'Runner','cost':4,'kind':'Joker','sell_value':1}
        flat=offer(price=4,effect='JOCKER_FLAT_CHIPS',amount=20)
        s=state(deck,hand_limit=5,offers=[runner,flat],target_score=200,
                buyer={'samples':1,'formation_samples':1,'max_pairs':0,'max_rounds':4,
                       'future_targets':[200,300,350,400]})
        self.assertEqual(analyze_shop(s)['recommended'],'runner')
        late=deepcopy(s);late['buyer'].update(max_rounds=1,future_targets=[300])
        self.assertEqual(analyze_shop(late)['recommended'],flat['id'])
        pop=normalize(state(jokers=[{'id':'pop','name':'Popcorn','visible_properties':{'mult':20}}]))
        rounds=simulate(pop,0,[100,100,100])['rounds']
        self.assertEqual([r['expected_total'] for r in rounds],[336,272,208])
        pop['ante']=8;pop['next_kind']='Boss';pop['options']['max_rounds']=4
        self.assertEqual(len(horizon(pop)[0]),1)
        pop['ante']=1;pop['next_kind']='Small'
        self.assertEqual(len(horizon(pop)[0]),4)

    def test_pair_synergy_and_ordered_astronomer_price_effect(self):
        chips=offer(price=2,effect='JOCKER_FLAT_CHIPS',amount=100);x=offer(price=2,xmult=3)
        s=state(offers=[chips,x],buyer={'samples':1,'max_rounds':1,'max_pairs':2})
        result=analyze_shop(s)
        pair=next(p for p in result['buylist'] if len(p['items'])==2)
        self.assertEqual(pair['interaction_delta_score'],200)
        astro={'id':'astro','name':'Astronomer','kind':'Joker','cost':2,'sell_value':1}
        planet={'id':'pluto','name':'Pluto','kind':'Planet','cost':3}
        result=analyze_shop(state(offers=[astro,planet],buyer={'samples':1,'max_rounds':1,'max_pairs':2}))
        plan=next(p for p in result['buylist'] if p['plan_id']=='pair:astro:pluto')
        self.assertEqual([r['cost'] for r in plan['items']],[2,0])

    def test_unknowns_invalid_data_and_zero_after_destruction(self):
        unknown={'id':'u','name':'Unknown Joker','kind':'Joker','cost':5}
        result=analyze_shop(state(offers=[unknown]))
        self.assertTrue(result['excluded'])
        self.assertNotIn('u',[p['plan_id'] for p in result['buylist']])
        self.assertEqual(analyze_shop({'money':5,'jokers':[]})['status'],'insufficient_state')
        c=card();s=state([c],editable_card_ids=[c.id])
        result=compare_deck_transform(s,{'op':'destroy','count':1},[c.id])
        self.assertEqual(result['after']['mean_round_score'],0)

    def test_input_immutability_repeatability_and_cache_invalidation(self):
        s=state(offers=[offer(mult=20)]);before=deepcopy(s)
        first=analyze_shop(s);second=analyze_shop(s)
        self.assertEqual(s,before)
        self.assertEqual(first,second)
        injected=deepcopy(s)
        injected.update(seed="hidden-game-seed",rng_state=[1,2,3],future_cards=["secret"],future_boss="secret")
        self.assertEqual(first,analyze_shop(injected))
        cfg=normalize(s);ev=Evaluator();a=ev.evaluate(cfg);ev.evaluate(cfg)
        self.assertEqual(ev.hits,1)
        cfg['levels']['HIGH_CARD']=2
        self.assertNotEqual(a['mean_round_score'],ev.evaluate(cfg)['mean_round_score'])

    def test_partial_sampling_declares_uncertainty_and_no_future_item_is_free(self):
        deck=[card(r,i%4) for i,r in enumerate(range(2,15))]
        result=analyze_shop(state(deck,hand_limit=8,buyer={'samples':4,'formation_samples':4,'exact_limit':1,'max_rounds':1,'max_pairs':0}))
        self.assertFalse(result['baseline']['exact'])
        self.assertGreater(result['baseline']['sampling_cdf_error'],0)
        self.assertFalse(result['skip_interface']['implemented_decision'])
        self.assertTrue(synergy_relations(source='The Family',target='Death'))


class BuyerBoundaryTests(unittest.TestCase):
    def test_budget_exhaustion_and_bad_options_are_explicit(self):
        s=state([card(2),card(3),card(4)],hand_limit=1,
                buyer={'max_native_calls':1,'samples':4,'exact_limit':0,'max_rounds':1})
        self.assertEqual(analyze_shop(s)['status'],'unsupported_baseline')
        for options in ({'samples':False},{'max_pairs':-1},{'gamma':2},{'confidence_alpha':0}):
            self.assertEqual(analyze_shop(state(buyer=options))['status'],'insufficient_state')
        duplicate=offer(mult=4)
        self.assertEqual(analyze_shop(state(offers=[duplicate,duplicate]))['status'],'insufficient_state')

    def test_ramen_uses_discarded_cards_and_egg_uses_rounds(self):
        cfg=normalize(state(jokers=[{'id':'ramen','name':'Ramen','visible_properties':{'x_mult':1.5}},
                                    {'id':'egg','name':'Egg','sell_value':2}]))
        evolve(cfg,'discarded_cards',3)
        self.assertAlmostEqual(joker(cfg['jokers'][0],cfg['deck'],cfg['raw']).xmult,1.47)
        evolve(cfg,'rounds',2)
        self.assertEqual(joker(cfg['jokers'][1],cfg['deck'],cfg['raw']).sell_value,8)
        cfg['jokers'][0]['debuffed']=True
        evolve(cfg,'discarded_cards',100)
        self.assertFalse(cfg['jokers'][0].get('_expired',False))

    def test_madness_nonboss_eternal_protection_and_campfire_reset(self):
        mad={'id':'mad','name':'Madness','visible_properties':{'x_mult':1}}
        cfg=normalize(state(jokers=[mad],next_blind={'kind':'Small','score':10000}))
        self.assertEqual(simulate(cfg,0,[10000])['rounds'][0]['expected_total'],24)
        cfg['next_kind']='Boss'
        self.assertEqual(simulate(cfg,0,[10000])['rounds'][0]['expected_total'],16)
        camp={'id':'fire','name':'Campfire','visible_properties':{'x_mult':2}}
        cfg=normalize(state(jokers=[camp],next_blind={'kind':'Boss','score':10000}))
        self.assertEqual([r['expected_total'] for r in simulate(cfg,0,[1,1])['rounds']],[32,16])

    def test_interest_is_before_reward_and_rental_and_green_deck_are_dollars(self):
        cfg=normalize(state(money=24,target_score=1,economy={'round_reward':3}))
        self.assertEqual(simulate(cfg,0,[1])['terminal_cash'],31) # 24 + floor(24/5) + 3
        cfg['jokers']=[{**owned(), 'rental':True}]
        self.assertEqual(simulate(cfg,0,[1])['terminal_cash'],28) # 24-3 + 4 + 3
        cfg=normalize(state(money=10,target_score=1,hands_left=3,discards_left=2,
            economy={'no_interest':True,'round_reward':3,'dollars_per_unused_hand':2,'dollars_per_unused_discard':1}))
        self.assertEqual(simulate(cfg,0,[1])['terminal_cash'],19)

    def test_next_resources_replace_previous_leftovers_and_credit_card_is_legal(self):
        cfg=normalize(state(hands_left=1,discards_left=0,
                            next_blind={'score':300,'kind':'Big','hands':4,'discards':3}))
        self.assertEqual((cfg['hands'],cfg['discards']),(4,3))
        s=state(money=0,jokers=[{'id':'credit','name':'Credit Card','sell_value':1}],offers=[offer(price=5,mult=20)])
        report=analyze_shop(s)
        self.assertTrue(any(p['action']=='buy' and not p['sell_ids'] for p in report['buylist']))
        self.assertFalse(any(p['sell_ids'] for p in report['buylist']))

    def test_sale_removes_hand_size_and_astronomer_discount_before_purchase(self):
        planet={'id':'pluto','name':'Pluto','kind':'Planet','cost':3}
        cfg=normalize(state(money=0,hand_limit=9,jokers=[{'id':'juggler','name':'Juggler','sell_value':5}]))
        self.assertEqual(candidate(cfg,planet,sell='juggler')['hand_size'],8)
        cfg=normalize(state(money=0,hand_limit=8,jokers=[{'id':'stunt','name':'Stuntman','debuffed':True,'sell_value':5}]))
        self.assertEqual(candidate(cfg,planet,sell='stunt')['hand_size'],8)
        cfg=normalize(state(money=0,jokers=[{'id':'astro','name':'Astronomer','sell_value':5}]))
        self.assertEqual(candidate(cfg,planet)['money'],0)
        self.assertEqual(candidate(cfg,planet,sell='astro')['money'],2)
        throw={'id':'throw','name':'Throwback','kind':'Joker','cost':2}
        self.assertTrue(analyze_shop(state(offers=[throw]))['excluded'])
        cfg=normalize(state(jokers=[{'id':'glass','name':'Glass Joker','visible_properties':{'x_mult':1}}],
            full_deck=[d.Card('g',2,2,0,enchant='ENCHANT_GLASS'),card()],editable_card_ids=['g']))
        hanged={'id':'h','name':'The Hanged Man','kind':'Tarot','cost':2,'targets':['g']}
        changed=candidate(cfg,hanged)
        self.assertEqual(joker(changed['jokers'][0],changed['deck'],changed['raw']).xmult,1.75)

    def test_native_metadata_identifies_only_scored_glass_cards(self):
        held=[card(14),card(2,enchant='ENCHANT_GLASS')]
        gs=d.GameState(10000,held)
        result=d.evaluate(gs,[0,1])
        self.assertEqual(result['evaluation']['scored_card_slots'],[0])
        self.assertEqual(result['evaluation']['scored_rank_processings'],{'14':1})

    def test_pack_effect_sources_fallback_and_telescope_are_distinct(self):
        catalog={**JOKERS,**CONSUMABLES}
        g={'eligible':{'Tarot':['Strength'],'Planet':['Pluto'],'Spectral':['Incantation']},
           'special_allowed':{'The Soul':True,'Black Hole':True},'telescope_hand':'Pair',
           'fallbacks':{'Planet':'Pluto'}}
        tarot=item_distribution(catalog,g,mechanism='tarot_pack')
        self.assertEqual(tarot['special_replacements']['The Soul'],.003)
        self.assertAlmostEqual(sum(tarot['unconditional_individual'].values()),1)
        spectral=item_distribution(catalog,g,mechanism='spectral_pack')
        self.assertAlmostEqual(spectral['special_replacements']['The Soul'],.003*.997)
        effect=item_distribution(catalog,g,mechanism='tarot_effect')
        self.assertNotIn('special_replacements',effect)
        planet=item_distribution(catalog,g,mechanism='planet_pack')
        self.assertEqual(planet['guaranteed_first_hand'],'Pair')
        g['eligible']['Planet']=[]
        self.assertEqual(item_distribution(catalog,g,mechanism='planet_effect')['individual']['Pluto'],1)


class BuyerOrchestratorTests(unittest.TestCase):
    def test_ready_shop_logs_advice_without_dispatch(self):
        from pairplay.__main__ import _run_bridge
        snap={'schema_version':1,'action_revision':1,'state':state(phase='SHOP',busy=False)}
        client=Mock();client.health.return_value={'server':{'status':'running'},
            'balatro':{'connection':'connected','session_match':True}}
        client.state.return_value=snap
        with TemporaryDirectory() as folder:
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(folder)/'eye.json',
                performance_history=Path(folder)/'performance.json',shop_advice=True,stop_at_shop=True,
                observe=False,poll_interval=.01,max_plays=0,max_actions=0)
            log=Mock()
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):
                _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},log)
            advice=next(c.kwargs['report'] for c in log.event.call_args_list if c.args==('shop_advice',))
            self.assertEqual(advice['status'],'evaluated')
            client.dispatch.assert_not_called();client.decision.assert_not_called()

    def test_real_score_history_survives_bounded_live_exit(self):
        from pairplay.__main__ import _run_bridge
        snap={'session_id':'test','action_revision':1,'state':{'phase':'SELECTING_HAND','busy':False,
            'hands_played':0,'ante':1,'jokers':[],'blind':{'name':'Small Blind','score':0,'target_score':100}}}
        client=Mock();client.health.return_value={'server':{'status':'running'},
            'balatro':{'connection':'connected','session_match':True}}
        client.state.return_value=snap
        client.decision.return_value={'action_revision':1,'decision':{'evaluation':{'hand':'High Card'},
            'bridge_action':{'type':'play_cards','cards':['ace']}}}
        client.dispatch.return_value={'message':'accepted'}
        with TemporaryDirectory() as folder:
            path=Path(folder)/'performance.json'
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(folder)/'eye.json',
                performance_history=path,shop_advice=False,stop_at_shop=True,observe=False,
                poll_interval=.01,max_plays=1,max_actions=0)
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):
                _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},Mock())
            self.assertTrue(json.loads(path.read_text())['pending']['acknowledged'])
            later=deepcopy(snap);later['state'].update(phase='ROUND_EVAL',busy=True,hands_played=1)
            later['state']['blind']['score']=48;client.state.return_value=later
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):
                _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},Mock())
            hands=[e for e in json.loads(path.read_text())['events'] if e['kind']=='hand']
            self.assertEqual([e['score'] for e in hands],[48])
            self.assertEqual(client.dispatch.call_count,1)


class BuyerHistoryTests(unittest.TestCase):
    def test_median_mad_and_upgrade_do_not_erase_global_history(self):
        h=PerformanceHistory();h.upgrade('a',reason='initial')
        for score in (100,1000,110):h.record_hand(score,'Pair','a')
        self.assertEqual(h.metrics('a')['median_hand_score'],110)
        self.assertEqual(h.metrics('a')['recent_score_dispersion'],10)
        h.upgrade('b',reason='Planet');h.record_hand(200,'Pair','b')
        self.assertEqual(h.metrics('b')['samples'],1)
        self.assertEqual(h.metrics('b')['status'],'insufficient_history')
        self.assertEqual(len(h.events),6)

    def test_observer_confirms_real_score_delta_after_restart_and_rejects_aggregate(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'history.json';obs=HistoryObserver(path)
            raw={'session_id':'session','action_revision':3,'state':{'phase':'SELECTING_HAND','busy':False,
                'ante':1,'hands_played':0,'blind':{'name':'Small Blind','score':0},'jokers':[]}}
            obs.observe(raw);obs.prepare(raw,{'evaluation':{'hand':'Pair'}});obs.acknowledge()
            later=deepcopy(raw);later['state']['hands_played']=1;later['state']['blind']['score']=120
            resumed=HistoryObserver(path);resumed.observe(later)
            hands=[e for e in resumed.history.events if e['kind']=='hand']
            self.assertEqual([e['score'] for e in hands],[120])
            resumed.prepare(later,{'evaluation':{'hand':'Pair'}});resumed.acknowledge()
            later['state']['hands_played']=3;later['state']['blind']['score']=500
            resumed.observe(later)
            self.assertEqual(len([e for e in resumed.history.events if e['kind']=='hand']),1)
            self.assertEqual(resumed.history.events[-1]['kind'],'gap')


if __name__=='__main__':unittest.main()
