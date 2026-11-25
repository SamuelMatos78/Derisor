"""Graph probabilities, native precautions and executable purchase contracts."""
from copy import deepcopy
from itertools import permutations,product,combinations
from math import expm1
from pathlib import Path
from unittest.mock import patch,Mock
import json
import unittest

import derrisor as d
from Buyer.fast import Graph,forecast,native_config,single_expectation,measure_owned,DATA
from Buyer.response import ResponseEvaluator
from Buyer.model import normalize,candidate,HANDS
from Buyer.purchase import analyze_shop,_key
from Buyer.market import analyze_pack
from Buyer.debug import DebugState
from tests.test_buyer import state,card,owned,offer
from tests.test_shopping import snapshot


def fast_state(**changes):
    s=state(**changes);s['buyer']={**s.get('buyer',{}),'model':'graph-fast'}
    return s


class AggregateMarketTests(unittest.TestCase):
    def fake(self,replace=False):
        class Public:
            showman=replace
            def estimate(self,row):return {'gain':row['gain'],'supported':True,'sell':None}
        return Public()

    def test_maximum_integral_matches_independent_name_draws(self):
        rows=[({'name':str(i),'kind':'Tarot','cost':0,'gain':g},1/3) for i,g in enumerate((0,2,5))]
        q,_=single_expectation(self.fake(),rows,2)
        expected=sum(max(a[0]['gain'],b[0]['gain']) for a,b in permutations(rows,2))/6
        self.assertAlmostEqual(q['expected_gain'],expected);self.assertAlmostEqual(expected,4)
        q,_=single_expectation(self.fake(True),rows,2)
        expected=sum(max(a[0]['gain'],b[0]['gain']) for a,b in product(rows,repeat=2))/9
        self.assertAlmostEqual(q['expected_gain'],expected)

    def test_edition_variants_share_name_exclusion(self):
        rows=[({'name':'A','kind':'Tarot','cost':0,'gain':0},.1),({'name':'A','kind':'Tarot','cost':0,'gain':4},.4),
              ({'name':'B','kind':'Tarot','cost':0,'gain':2},.5)]
        q,_=single_expectation(self.fake(),rows,2)
        self.assertAlmostEqual(q['expected_gain'],3.6)
        self.assertAlmostEqual(q['probability'],1)

    def test_cash_slots_and_consumables_are_shared(self):
        s=fast_state(money=8,hand_limit=1,offers=[]);c=normalize(s);e=ResponseEvaluator();b=e.evaluate(native_config(c))
        rows=[offer(name='custom-'+str(i),price=4,mult=4) for i in range(3)]
        for row in rows:row['kind']='Joker'
        g=Graph(c,b);gain,cash,items=g.choose(rows)
        self.assertEqual(len(items),2);self.assertEqual(cash,-8)
        c['money']=12;g=Graph(c,b);self.assertEqual(len(g.choose(rows)[2]),3)
        c['raw']['consumable_limit']=1;c['money']=20
        tarots=[{'id':str(i),'name':'The Empress','kind':'Tarot','cost':3} for i in range(2)]
        self.assertEqual(len(Graph(c,b).choose(tarots)[2]),1);e.close()

    def test_first_purchase_can_fund_or_discount_the_second(self):
        c=normalize(fast_state(money=4));e=ResponseEvaluator();b=e.evaluate(native_config(c));g=Graph(c,b)
        rows=[{'id':'cash','name':'The Hermit','kind':'Tarot','cost':0},offer(name='extra',price=6,mult=20)]
        result=g.choose(rows)
        self.assertEqual([r['row']['id'] for r in result[2]],['cash',rows[1]['id']]);self.assertEqual(result[1],-2)
        c=normalize(fast_state(money=1));b=e.evaluate(native_config(c));g=Graph(c,b)
        rows=[{'id':'astro','name':'Astronomer','kind':'Joker','cost':1,'sell_value':4},
              {'id':'pluto','name':'Pluto','kind':'Planet','cost':3}]
        result=g.choose(rows)
        self.assertEqual(len(result[2]),2);self.assertEqual(result[1],-1)
        self.assertEqual(result[2][1]['cost'],0);e.close()

    def test_closed_pack_uses_no_native_target_preparation(self):
        from tests.test_market import state as shop
        s=shop();s['buyer']={**s.get('buyer',{}),'model':'graph-fast'};c=normalize(s)
        e=ResponseEvaluator();b=e.evaluate(native_config(c));offer={'id':'pack','name':'Arcana Pack','kind':'Booster','cost':4}
        with patch('Buyer.market._targeted_offer',side_effect=AssertionError('unseen targets must not reach C')):
            q=forecast(c,e,b,offer=offer)
        self.assertEqual(q['model'],'graph-fast');self.assertGreater(e.suppressed['hypothetical_native_forecasts_avoided'],0)
        self.assertEqual(q['expected_total_spend'],4);self.assertGreaterEqual(q['graph_expected_gain'],0);e.close()


class NativeAndGraphTests(unittest.TestCase):
    def recorded(self):
        s=json.loads((Path(__file__).parent/'fixtures/buyer-fortune-ante2.json').read_text())
        s['buyer']={'model':'graph-fast','live_execution':True};return s

    def test_recorded_shop_keeps_native_state_and_avoids_future_native_plans(self):
        source=self.recorded();before=deepcopy(source);events=[]
        q=analyze_shop(source,on_progress=events.append)
        self.assertEqual(source,before);self.assertEqual(q['status'],'evaluated')
        self.assertEqual(q['coverage']['hypothetical_native_checks'],0)
        self.assertLess(q['native_budget']['used'],50000)
        self.assertEqual(q['recommended_action'],'buy')
        chosen=next(p for p in q['buylist'] if p['plan_id']==q['recommended'])
        self.assertTrue(chosen['native_eligible'])
        celestial=next(p for p in q['buylist'] if p['items'] and p['items'][0]['name']=='Jumbo Celestial Pack')
        self.assertGreaterEqual(_key(chosen),_key(celestial))
        self.assertEqual({r['name'] for r in chosen['items']},{'Fortune Teller','Pluto'})
        raised=next(v for v in q['owned_item_ablations'].values() if v['name']=='Raised Fist')
        self.assertGreater(raised['loss'],1)
        self.assertGreater(q['reroll']['favorable_encounter']['classified_mass'],0)
        self.assertIn('policy',[e['stage'] for e in events])
        store=DebugState();store.publish({'kind':'buyer_evaluation'})
        for event in events:store.publish({'kind':'buyer_progress',**event})
        store.publish({'kind':'buyer_decision','report':q})
        self.assertEqual(store.snapshot()['selection_order'],DATA['selection_order'])
        self.assertEqual(store.snapshot()['candidates'][0]['rank'],list(_key(chosen)))
        self.assertIn('graph_value',store.snapshot()['candidates'][0])

    def test_public_rarity_lifetime_and_cash_weight_future_partner(self):
        s=fast_state(deck=[card(r,i%4) for i,r in enumerate((2,3,5,8,14,2,3,5))],hand_limit=5,
            money=30,ante=1,next_blind={'kind':'Small','score':10,'hands':2,'discards':1},
            jokers=[{'id':'f','name':'Fibonacci','sell_value':2}],
            generation={'weights':{'Joker':1},'eligible':{'Joker':['Hack','Joker','Blueprint']},'slots_per_reroll':1,
                        'rarity_probabilities':{'common':.7,'uncommon':.25,'rare':.05,'legendary':0}})
        s['buyer']['max_rounds']=24
        c=normalize(s);e=ResponseEvaluator();b=e.evaluate(native_config(c));g=Graph(c,b)
        _,options=g.future(c['jokers']);hack=next(r for r in options if r['name']=='Hack')
        self.assertAlmostEqual(hack['probability_per_slot'],.25)
        c['raw']['generation']['rarity_probabilities'].update(common=.9,uncommon=.05)
        weak=next(r for r in Graph(c,b).future(c['jokers'])[1] if r['name']=='Hack')
        self.assertLess(weak['value'],hack['value'])
        c['ante']=8;c['next_kind']='Boss';self.assertEqual(Graph(c,b).future(c['jokers']),(0,[]));e.close()

    def test_progression_is_not_imputed_after_final_blind_or_expiration(self):
        c=normalize(self.recorded());e=ResponseEvaluator();b=e.evaluate(native_config(c))
        row={'id':'fortune','name':'Fortune Teller','kind':'Joker'}
        early=Graph(c,b).progression(row)['strength']
        c['ante']=8;c['next_kind']='Boss';self.assertEqual(Graph(c,b).progression(row)['strength'],0)
        c['ante']=1;c['next_kind']='Small';g=Graph(c,b)
        permanent=g.progression(row)['strength'];perishable=g.progression({**row,'perishable':True,'perish_tally':2})['strength']
        self.assertGreater(permanent,perishable);self.assertGreater(early,0);e.close()

    def test_native_plan_safety_and_actual_api_execution(self):
        from pairplay.shopping import AutoBuyer
        s=snapshot();bot=AutoBuyer(options={'model':'graph-fast'});before=deepcopy(s)
        self.assertEqual(bot.next_action(s,Mock()),{'type':'buy_item','id':'offer'});self.assertEqual(s,before)
        c=normalize(fast_state(money=25,target_score=100,offers=[offer(price=2,mult=20)]))
        q=analyze_shop({**fast_state(money=25,target_score=100,offers=c['offers'])})
        chosen=q['buylist'][0];self.assertTrue(chosen['native_eligible']);self.assertGreater(chosen['prediction']['mean_score_per_played_hand'],q['baseline']['mean_score_per_played_hand'])

    def test_hidden_fields_do_not_change_decisions(self):
        s=fast_state(offers=[offer(price=2,mult=20)]);a=analyze_shop(s)
        s.update(seed='secret',rng_state=[1,2],future_cards=['secret']);b=analyze_shop(s)
        self.assertEqual(a,b)

    def test_compiled_planet_deltas_agree_with_native_levels(self):
        from Buyer.graph import load_graph
        g=load_graph();self.assertEqual(g['planet_responses']['HIGH_CARD'],{'chips':10,'mult':1})
        self.assertEqual(g['planet_responses']['PAIR'],{'chips':15,'mult':1})
        self.assertIn('fast_policy',g)

    def test_effect_moments_and_owned_cache_invalidation(self):
        c=normalize(fast_state(deck=[card(r) for r in (2,3,5,14)],hand_limit=4))
        e=ResponseEvaluator();b=e.evaluate(native_config(c));g=Graph(c,b)
        g.ctx['scored_cards']=2
        expected=sum(min(11 if r==14 else min(r,10) for r in pair) for pair in combinations((2,3,5,14),2))/6
        refs={'chips':1,'mult':1,'xmult':1}
        self.assertAlmostEqual(expm1(g.standalone({'name':'Raised Fist','kind':'Joker'},refs)),2*expected)
        self.assertAlmostEqual(expm1(g.standalone({'name':'Misprint','kind':'Joker'},refs)),23/2)
        g.estimate_cache['old']='stale';measure_owned(g,e)
        self.assertEqual(g.estimate_cache,{});e.close()


class FastSkipTests(unittest.TestCase):
    def test_investment_uses_actual_payment_timing_and_boss_remains_legal(self):
        from tests.test_skips import menu
        from Buyer.skips import decide_skip
        options={'model':'graph-fast'}
        q=decide_skip(menu('tag_investment',current='Big',money=10),options=options)
        self.assertEqual(q['action'],{'type':'skip_blind','blind':'Big'})
        self.assertGreaterEqual(q['alternatives'][0]['skip_prediction']['terminal_cash'],40)
        self.assertIn('shop_graph_continuation',q['alternatives'][0])
        self.assertEqual(decide_skip(menu(current='Boss'),options=options)['action']['type'],'select_blind')
        s=menu();del s['state']['skip_context']
        self.assertIn('reopen',decide_skip(s,options=options)['reason'])

if __name__=='__main__':unittest.main()
