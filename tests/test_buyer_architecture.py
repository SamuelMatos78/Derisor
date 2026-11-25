"""Independent counts, runtime configuration, deadlines and zero-layout paths."""
from copy import deepcopy
from itertools import combinations,product
from math import comb
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib,json,random,unittest

import derrisor as d
from Buyer.graph import pack_value,straight_probability
from Buyer.model import normalize,candidate,ROOT
from Buyer.policies import validate,load,item_rule
from Buyer.priorities import parameters,safe
from Buyer.purchase import analyze_shop,_key
from Buyer.market import forecast,analyze_pack
from Buyer.response import ResponseEvaluator
from Buyer.strategy import interests,growth_value,voucher_plan
from Buyer.skips import decide_skip
from tests.test_buyer import state,card,offer,owned
from tests.test_skips import menu


def oracle(groups,slots,q,showman=False,special=(0,0),forced=None):
    result=[0.,0.,0.]
    def visit(remaining,drawn,special_counts,p):
        if len(drawn)==slots:
            values=drawn+([] if forced is None else [forced]);positive=sorted((v for v in values if v>0),reverse=True)
            result[0]+=p*sum(positive[:q]);result[1]+=p*bool(positive);result[2]+=p*min(q,len(positive));return
        for g,group in enumerate(groups):
            soul=group.get('soul',0) if showman or not special_counts[0] else 0
            hole=group.get('hole',0) if showman or not special_counts[1] else 0
            if soul:
                visit(remaining,drawn+[special[0]],[special_counts[0]+1,special_counts[1]],p*group['weight']*soul*(1-hole))
            if hole:
                visit(remaining,drawn+[special[1]],[special_counts[0],special_counts[1]+1],p*group['weight']*hole)
            population=remaining[g]
            if not population:
                visit(remaining,drawn+[group.get('fallback',0)],special_counts,p*group['weight']*(1-soul)*(1-hole));continue
            for i,v in enumerate(population):
                nxt=list(remaining)
                if not showman:nxt[g]=population[:i]+population[i+1:]
                visit(nxt,drawn+[v],special_counts,p*group['weight']*(1-soul)*(1-hole)/len(population))
    visit([g['values'] for g in groups],[],[0,0],1.)
    return result


class NativePackMath(unittest.TestCase):
    def test_uniform_five_options_and_best_two_choices(self):
        values=[0,0,0,0,0,1,3,8];g=[dict(values=values,weight=1)]
        for q in (1,2,3):
            actual=pack_value(g,5,q)
            expected=sum(sum(sorted((values[i] for i in selected),reverse=True)[:q]) for selected in combinations(range(8),5))/comb(8,5)
            self.assertAlmostEqual(actual['expected_utility'],expected)
            self.assertAlmostEqual(actual['probability_interesting'],1-comb(5,5)/comb(8,5))
        self.assertGreater(pack_value(g,5,2)['expected_utility'],pack_value(g,5,1)['expected_utility'])

    def test_conditional_specials_omen_weights_fallback_and_showman(self):
        groups=[dict(values=[0,1],weight=.8,soul=.25,hole=0,fallback=1),dict(values=[2,5],weight=.2,soul=.25,hole=.5,fallback=0)]
        for replacement,q,forced in product((False,True),(1,2),(None,3)):
            actual=pack_value(groups,3,q,showman=replacement,special=(4,7),forced=forced)
            expected=oracle(groups,3,q,replacement,(4,7),forced)
            for key,value in zip(('expected_utility','probability_interesting','expected_choices_used'),expected):
                self.assertAlmostEqual(actual[key],value,places=11)

    def test_top_two_is_not_twice_the_probability_of_any_useful_item(self):
        g=[dict(values=[0,0,0,1,10],weight=1)]
        a=pack_value(g,3,1);b=pack_value(g,3,2)
        self.assertEqual(a['probability_interesting'],b['probability_interesting'])
        self.assertGreater(b['expected_utility'],a['expected_utility'])
        self.assertNotAlmostEqual(b['expected_utility'],2*a['expected_utility'])

    def test_empty_pool_and_repeated_fallback_are_explicit(self):
        a=pack_value([dict(values=[],weight=1,fallback=3)],3,2)
        self.assertEqual(a['expected_utility'],6)
        self.assertEqual(a['expected_choices_used'],2)
        with self.assertRaises(ValueError):pack_value([dict(values=[1],weight=.2)],3,1)
        with self.assertRaises(ValueError):pack_value([dict(values=[float('nan')],weight=1)],3,1)

    def test_modified_deck_straight_matches_native_exhaustion(self):
        ranks=[14,2,3,4,5,5,8,10]
        deck=[card(r,i%4) for i,r in enumerate(ranks)]
        for needed,shortcut in product((4,5),(False,True)):
            jokers=[]
            if needed==4:jokers.append(d.Jocker('four',effect='JOCKER_FOUR_FINGERS'))
            if shortcut:jokers.append(d.Jocker('short',effect='JOCKER_SHORTCUT'))
            count=0;trials=0
            for selected in combinations(deck,5):
                native=d.GameState(1,list(selected),jockers=jokers)
                types=d.available_hand_types(native);count+=any(h in types for h in ('STRAIGHT','STRAIGHT_FLUSH','ROYAL_FLUSH'));trials+=1
            counts=[sum(r==v for r in ranks) for v in range(2,15)]
            self.assertAlmostEqual(straight_probability(counts,len(deck),5,needed,shortcut),count/trials,places=10)


class DirectPaths(unittest.TestCase):
    def pack_state(self):
        s=state([card(r,i%4) for i,r in enumerate((2,2,3,3,4,5,6,7))],hand_limit=6,hands_left=4)
        s['generation']={'weights':{'Planet':1},'eligible':{'Planet':['Uranus','Earth','Jupiter','Saturn']},
            'special_allowed':{'The Soul':False,'Black Hole':False},'fallbacks':{'Planet':'Pluto'}}
        return s

    def test_unopened_pack_has_no_layout_or_hypothetical_score_calls(self):
        c=normalize(self.pack_state());e=ResponseEvaluator();b=e.evaluate(c);calls=e.budget[0]
        pack=dict(id='pack',name='Mega',kind='Booster',cost=4,pack=dict(kind='Celestial',size=5,choose=2))
        with patch('Buyer.market.worlds',side_effect=AssertionError('layout expansion')),patch('Buyer.market.best_observed',side_effect=AssertionError('future choice tree')):
            q=forecast(c,e,b,offer=pack)
        self.assertEqual(q['simulated_layouts'],0);self.assertEqual(q['native_calls'],0);self.assertEqual(e.budget[0],calls)
        self.assertEqual(q['prediction']['mean_score_per_played_hand'],b['mean_score_per_played_hand'])
        self.assertGreater(q['graph_expected_gain'],0)

    def test_skip_prioritizes_a_resource_reward_that_avoids_current_model_loss(self):
        s=menu('tag_juggle',money=0);g=s['state']
        g['jokers']=[];g['full_deck']=[card(14,i) for i in range(4)]
        g['shop_analysis']['next_blind'].update(score=40,hands=1)
        g['skip_context']['blinds'][0]['score']=40;g['skip_context']['blinds'][1]['score']=80
        q=decide_skip(s)
        self.assertEqual(q['action']['type'],'skip_blind')
        self.assertTrue(q['alternatives'][0]['rescue'])

    def test_skip_never_expands_shop_or_pack_layouts(self):
        for tag in ('tag_economy','tag_investment','tag_meteor'):
            with patch('Buyer.market.worlds',side_effect=AssertionError('layout')),patch('Buyer.market.best_observed',side_effect=AssertionError('tree')):
                q=decide_skip(menu(tag))
            self.assertEqual(len(q['alternatives']),1)
            self.assertEqual(q['alternatives'][0]['status'],'evaluated')
            self.assertEqual(q['alternatives'][0]['simulated_trajectories'],0)

    def test_revealed_planets_choose_once_and_reobserve(self):
        s=self.pack_state();s.update(phase='PLANET_PACK',hand=[],consumable_limit=0,
            pack=dict(choices_left=2,cards=[dict(id='u',name='Uranus',set='Planet'),dict(id='e',name='Earth',set='Planet')]))
        with patch('Buyer.market.best_observed',side_effect=AssertionError('successor tree')):q=analyze_pack(s)
        self.assertEqual(q['action']['type'],'choose_pack_item')
        self.assertEqual(q['choices_left'],2)
        self.assertIn('reobserve',q['scope'])

    def test_graph_conditions_also_apply_to_revealed_choices(self):
        s=self.pack_state();s.update(phase='PLANET_PACK',hand=[],pack=dict(choices_left=1,cards=[dict(id='u',name='Uranus',set='Planet')]))
        s['buyer']['strategy']={'rules':[dict(id='skip',item='Uranus',decision='reject',priority=500,
            conditions=[dict(field='graph_strength',op='>=',value=0)])]}
        self.assertEqual(analyze_pack(s)['action']['type'],'skip_pack')

    def test_owned_special_is_excluded_unless_showman_is_active(self):
        s=self.pack_state();s['generation']['special_allowed']['Black Hole']=True
        s['consumables']=[dict(id='bh',name='Black Hole',set='Spectral')]
        pack=dict(id='p',name='Celestial',kind='Booster',cost=0,pack=dict(kind='Celestial',size=3,choose=2))
        c=normalize(s);e=ResponseEvaluator();b=e.evaluate(c)
        q=forecast(c,e,b,offer=pack)
        self.assertEqual(q['selected_items_expected_count'].get('Black Hole',0),0)
        c['jokers'].append(dict(id='show',name='Showman',kind='Joker',sell_value=0))
        q=forecast(c,e,b,offer=pack)
        self.assertGreater(q['selected_items_expected_count'].get('Black Hole',0),0)

    def test_growth_requires_real_activations_and_available_time(self):
        row=dict(id='runner',name='Runner',kind='Joker',cost=4)
        a=normalize(state([card(r,i%4) for i,r in enumerate((2,3,4,5,6))],hand_limit=5))
        b=normalize(state([card(2),card(2,1),card(11),card(11,1)],hand_limit=4))
        ea=ResponseEvaluator().evaluate(a);eb=ResponseEvaluator().evaluate(b)
        self.assertGreater(growth_value(row,a,ea)['value'],0)
        self.assertEqual(growth_value(row,b,eb)['value'],0)
        self.assertGreater(interests(a,ea)['availability']['STRAIGHT'],interests(b,eb)['availability']['STRAIGHT'])

    def test_money_sensitive_pack_cost_still_gets_native_safety(self):
        s=self.pack_state();s['jokers']=[owned(effect='JOCKER_MONEY_CHIPS',amount=50)]
        c=normalize(s);e=ResponseEvaluator();b=e.evaluate(c)
        q=forecast(c,e,b,offer=dict(id='p',name='Celestial',kind='Booster',cost=20,pack=dict(kind='Celestial',size=3,choose=1)))
        self.assertGreater(q['native_calls'],0)
        self.assertLess(q['prediction']['mean_score_per_played_hand'],b['mean_score_per_played_hand'])

    def test_revealed_choices_compare_survival_before_preferred_hand(self):
        s=json.loads((ROOT/'docs/validation/buyer-architecture/inputs/D0000001-pack.json').read_text())
        q=analyze_pack(s)
        self.assertEqual(q['action']['id'],'pack:9327') # Pluto clears all conditional score outcomes; Uranus does not.
        self.assertEqual(q['prediction']['model_clear_probability_interval'][0],1)

    def test_unseen_standard_pack_does_not_claim_immediate_survival(self):
        s=json.loads((ROOT/'docs/validation/buyer-architecture/inputs/D0000004-shop.json').read_text())
        q=analyze_shop(s)
        self.assertEqual(q['buylist'][0]['items'][0]['name'],'Walkie Talkie')
        standard=next(r for r in q['packs'] if r.get('model')=='conditional-native-estimate')
        self.assertEqual(standard['prediction']['model_clear_probability_interval'],q['baseline']['model_clear_probability_interval'])
        self.assertIn('conditional_reveal_estimate',standard)

    def test_unused_interest_ceiling_does_not_spend_survival_funds(self):
        s=json.loads((ROOT/'docs/validation/buyer-architecture/inputs/D0000001-shop.json').read_text())
        q=analyze_shop(s)
        self.assertEqual(q['buylist'][0]['items'][0]['name'],'Buffoon Pack')
        seed_money=next(p for p in q['buylist'] if any(r['name']=='Seed Money' for r in p['items']))
        self.assertEqual(seed_money['policy_priority'],0)
        self.assertTrue(seed_money['dominated'])


class RuntimePolicies(unittest.TestCase):
    def test_json_reload_changes_decision_without_rebuilding_native_library(self):
        path=ROOT/'.build/libbuyergraph.so';old_hash=hashlib.sha256(path.read_bytes()).hexdigest()
        s=state(offers=[offer(name='selected',mult=20)])
        with TemporaryDirectory() as directory:
            file=Path(directory)/'policies.json';data=deepcopy(load()['data']);file.write_text(json.dumps(data))
            with patch('Buyer.policies.PATH',file):
                before=analyze_shop(s);self.assertNotEqual(before['recommended'],'save')
                data['rules']=[dict(id='reject',item='selected',conditions=[dict(field='money',op='>=',value=0)],decision='reject',priority=500)]
                file.write_text(json.dumps(data));after=analyze_shop(s)
                self.assertEqual(after['recommended'],'save');self.assertNotEqual(before['policy_version'],after['policy_version'])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),old_hash)

    def test_configured_priority_cannot_bypass_survival(self):
        s=state(jokers=[dict(id='s',name='Joker Stencil',sell_value=0,visible_properties={'x_mult':5})],offers=[offer(name='bad',mult=0)])
        s['buyer']['strategy']={'item_priorities':{'bad':900}}
        q=analyze_shop(s);self.assertEqual(q['recommended'],'save');self.assertTrue(q['excluded'])

    def test_hand_weights_adapt_to_real_deck_and_can_be_edited(self):
        s=DirectPaths().pack_state();c=normalize(s);b=ResponseEvaluator().evaluate(c)
        i=interests(c,b);self.assertEqual(i['preferred_hands'],['TWO_PAIR','FULL_HOUSE'])
        s['buyer']['strategy']={'hand_weights':{'STRAIGHT':100}}
        edited=normalize(s);new=interests(edited,b)
        self.assertGreater(new['demand']['STRAIGHT'],i['demand']['STRAIGHT'])
        edited['deck']=[card(2),card(2,1),card(3),card(3,1)]
        self.assertEqual(interests(edited,b)['availability']['STRAIGHT'],0)

    def test_invalid_conditions_and_nonfinite_policy_are_rejected(self):
        for condition in (dict(field='__import__',op='>',value=0),dict(field='money',op='exec',value=0),dict(field='money',op='>',value=float('nan'))):
            data=deepcopy(load()['data']);data['rules']=[dict(id='x',item='x',decision='buy',conditions=[condition])]
            with self.assertRaises(ValueError):validate(data)

    def test_snapshot_policy_is_consistent_during_file_changes(self):
        with TemporaryDirectory() as directory:
            file=Path(directory)/'policies.json';data=deepcopy(load()['data']);file.write_text(json.dumps(data))
            with patch('Buyer.policies.PATH',file):
                c=normalize(state());data['rules']=[dict(id='x',item='x',decision='reject',priority=100,conditions=[])]
                file.write_text(json.dumps(data))
                row=dict(id='x',name='x',kind='Joker',cost=1)
                self.assertIsNone(item_rule(row,c));self.assertFalse(item_rule(row,normalize(state()))['buy'])

    def test_rule_value_resolves_equal_priority_without_changing_native_scores(self):
        a=offer(name='selected',mult=20);b=offer(name='other',mult=20)
        s=state(offers=[a,b]);s['buyer']['strategy']={'rules':[
            dict(id='value',item='selected',decision='buy',priority=0,value=2,conditions=[])]}
        q=analyze_shop(s)
        self.assertEqual(q['recommended'],a['id'])
        chosen=next(p for p in q['buylist'] if p['plan_id']==a['id'])
        other=next(p for p in q['buylist'] if p['plan_id']==b['id'])
        self.assertAlmostEqual(chosen['strategic_utility']-other['strategic_utility'],2)
        self.assertEqual(chosen['prediction']['mean_score_per_played_hand'],other['prediction']['mean_score_per_played_hand'])


class StrategicRiskBudget(unittest.TestCase):
    @staticmethod
    def prediction(clear,model=None,mean=100):
        model=clear if model is None else model
        return {'clear_probability_interval':[clear,1.0],
            'model_clear_probability_interval':[model,1.0],
            'mean_score_per_played_hand':mean,'discounted_clearance_utility':0.0,
            'surplus_reinvestment_gain':0.0,'terminal_liquidation_wealth':20,
            'terminal_cash':20,'expected_hands_used_next_blind':2}

    @staticmethod
    def ranked_plan(identity,prediction,*,net_value,net_cost=0):
        return {'plan_id':identity,'items':[{'name':identity}],
            'net_cost':net_cost,'prediction':prediction,
            'safety_policy':{'ranking_mode':'net_graph'},
            'strategic_utility':net_value,'economic_utility':0,
            'policy_base_value':0,'graph_strength':0}

    def test_defaults_are_experimental_and_runtime_overridable(self):
        config=normalize(state())
        self.assertEqual(parameters(config)['minimum_clear_probability'],.95)
        self.assertEqual(parameters(config)['maximum_clearance_loss'],.03)
        changed=state(buyer={'strategy':{'safety':{
            'minimum_clear_probability':.92,'maximum_clearance_loss':.015}}})
        calibrated=normalize(changed)
        self.assertEqual(parameters(calibrated)['minimum_clear_probability'],.92)
        self.assertEqual(parameters(calibrated)['maximum_clearance_loss'],.015)

    def test_guard_spends_three_points_only_above_floor_and_checks_both_intervals(self):
        config=normalize(state());baseline=self.prediction(.99)
        self.assertEqual(safe(config,config,self.prediction(.96),baseline),(True,None))
        allowed,reason=safe(config,config,self.prediction(.97,.949),baseline)
        self.assertFalse(allowed);self.assertEqual(reason,'absolute survival floor')
        risky=self.prediction(.93,.92)
        below_floor=self.prediction(.94,.93)
        self.assertEqual(safe(config,config,below_floor,risky),(True,None))
        allowed,reason=safe(config,config,self.prediction(.94,.91),risky)
        self.assertFalse(allowed);self.assertEqual(reason,'survival loss while below absolute floor')

    def test_aggressive_profile_uses_model_floor_and_allows_per_ante_overrides(self):
        config=normalize(state(buyer={'risk_profile':'aggressive'}))
        base=self.prediction(0, .90)
        from Buyer.policies import current
        self.assertEqual(config['options']['max_pairs'],8)
        self.assertEqual(current(config)['valuation']['synergy_weight'],8)
        self.assertEqual(current(config)['growth'],{'weight':5,'horizon_blinds':8})
        self.assertEqual(parameters(config)['maximum_clearance_loss'],.5)
        self.assertEqual(safe(config,config,self.prediction(0,.70,mean=50),base),(True,None))
        self.assertEqual(safe(config,config,self.prediction(0,.699),base),(False,'absolute survival floor'))
        self.assertEqual(safe(config,config,self.prediction(0,.699),self.prediction(0,.65)),(False,'absolute survival floor'))
        settings={'safety':{'minimum_clear_probability_per_ante':-.02,
                            'maximum_clearance_loss':.10,'maximum_clearance_loss_per_ante':.05}}
        config=normalize(state(ante=3,buyer={'risk_profile':'aggressive','strategy':settings}))
        self.assertAlmostEqual(parameters(config)['minimum_clear_probability'],.66)
        self.assertAlmostEqual(parameters(config)['maximum_clearance_loss'],.20)
        self.assertEqual(safe(config,config,self.prediction(0,.68),base),(False,'survival risk budget exceeded'))
        self.assertEqual(safe(config,config,self.prediction(0,.70),base),(True,None))
        explicit=normalize(state(buyer={'risk_profile':'aggressive','max_pairs':3}))
        self.assertEqual(explicit['options']['max_pairs'],3)

    def test_aggressive_shop_buys_the_synergy_at_70_percent_and_blocks_below_it(self):
        bull={'id':'bull','name':'Bull','engine':{'effect':'JOCKER_MONEY_CHIPS','amount':1}}
        splash={'id':'splash','name':'Splash','kind':'Joker','cost':2}
        costly={**splash,'id':'costly','cost':3}
        snapshot=state([card(rank) for rank in range(2,12)],money=10,target_score=18,
                       jokers=[bull],offers=[splash,costly])
        def with_synergy(value):
            config=normalize(value)
            config['_graph_edits']={'edges':[{'source':'Bull','target':'Splash','polarity':'attract',
                                            'formula':{'base':.4}}]}
            return config
        with patch('Buyer.purchase.normalize',side_effect=with_synergy):
            self.assertEqual(analyze_shop(snapshot)['recommended'],'save')
            snapshot['buyer']['risk_profile']='aggressive'
            report=analyze_shop(snapshot)
        self.assertAlmostEqual(report['baseline']['model_clear_probability_interval'][0],.90)
        self.assertEqual(report['recommended'],'splash')
        self.assertAlmostEqual(report['buylist'][0]['prediction']['model_clear_probability_interval'][0],.70)
        self.assertAlmostEqual(report['buylist'][0]['net_synergy_value'],3.2)
        self.assertIn({'id':'costly','name':'Splash','reasons':['absolute survival floor']},report['excluded'])

    def test_auto_buyer_applies_profile_to_revealed_items(self):
        from pairplay.shopping import AutoBuyer
        from unittest.mock import Mock
        snapshot=state(phase='PLANET_PACK',target_score=1,hand=[],
            pack={'choices_left':1,'cards':[{'id':name,'name':name,'set':'Planet'} for name in ('Pluto','Earth')]})
        snapshot={'state':snapshot,'action_revision':1,'actions_available':[
            {'type':'choose_pack_item','parameters':{'id':{'item_ids':['Pluto','Earth']}}}]}
        def with_values(value, **kwargs):
            config=normalize(value, **kwargs)
            config['_graph_edits']={'edges':[],'item_values':{'Earth':{'base':2,'per_ante':0}}}
            return config
        with patch('Buyer.market.normalize',side_effect=with_values):
            bot=AutoBuyer(options={'risk_profile':'aggressive'})
            self.assertEqual(bot.next_action(snapshot,Mock()),{'type':'choose_pack_item','id':'Earth'})

    def test_aggressive_reroll_checks_cash_sensitive_build_before_paying(self):
        bull={'id':'bull','name':'Bull','engine':{'effect':'JOCKER_MONEY_CHIPS','amount':1}}
        snapshot=state([card(rank) for rank in range(2,12)],money=10,target_score=18,
                       jokers=[bull],shop_analysis={'reroll_cost':3},buyer={'risk_profile':'aggressive'})
        report=analyze_shop(snapshot)
        self.assertEqual(report['recommended_action'],'save')
        self.assertEqual(report['reroll']['reason'],'absolute survival floor')

    def test_growth_purchase_beats_unneeded_defense_inside_safe_risk_budget(self):
        config=normalize(state());baseline=self.prediction(.99)
        # Lower average points as well as a 2 pp survival decrease; the
        # explicit positive net graph value wins once both guards pass.
        growth=self.ranked_plan('growth_purchase',self.prediction(.97,mean=89),net_value=2.4,net_cost=4)
        defense=self.ranked_plan('defensive_purchase',self.prediction(.99),net_value=.2,net_cost=3)
        self.assertTrue(safe(config,config,growth['prediction'],baseline)[0])
        self.assertTrue(safe(config,config,defense['prediction'],baseline)[0])
        ordered=sorted([defense,growth],key=_key,reverse=True)
        self.assertEqual(ordered[0]['plan_id'],'growth_purchase')

    def test_survival_keeps_priority_while_save_is_below_floor(self):
        better_survival=self.ranked_plan('safer',self.prediction(.90),net_value=.1)
        growth=self.ranked_plan('growth',self.prediction(.89),net_value=10)
        better_survival['safety_policy']['ranking_mode']='survival'
        growth['safety_policy']['ranking_mode']='survival'
        self.assertGreater(_key(better_survival),_key(growth))


class VoucherTiming(unittest.TestCase):
    def setup_state(self,natural=True,next_kind='Small'):
        voucher=dict(id='grab',name='Grabber',kind='Voucher',cost=10,shop_voucher=natural)
        return state(money=25,target_score=1,hands_left=4,offers=[voucher],next_blind=dict(kind=next_kind,score=1,hands=4,discards=0))

    def test_confirmed_natural_voucher_can_wait_for_last_shop(self):
        s=self.setup_state();q=analyze_shop(s)
        self.assertEqual(q['recommended'],'save');self.assertTrue(q['voucher_budget']['vouchers'][0]['can_defer'])
        self.assertEqual(q['voucher_budget']['reserve'],10)
        last=analyze_shop(self.setup_state(next_kind='Boss'))
        self.assertEqual(last['recommended'],'grab')

    def test_missing_persistence_is_not_assumed_indefinite(self):
        q=analyze_shop(self.setup_state(natural=False))
        self.assertFalse(q['voucher_budget']['vouchers'][0]['can_defer'])
        self.assertEqual(q['recommended'],'grab')

    def test_expiring_offer_can_be_bought_while_preserving_voucher_funding(self):
        s=self.setup_state();s['offers'].append(offer(name='temporary',price=3,mult=10))
        q=analyze_shop(s)
        self.assertNotEqual(q['recommended'],'grab');self.assertNotEqual(q['recommended'],'save')
        self.assertGreaterEqual(q['buylist'][0]['prediction']['cash_after_purchase'],10)


class EditorAndConditionalRules(unittest.TestCase):
    def module(self):
        import importlib.util
        p=ROOT/'human_data/buyer/graph_editor_server.py'
        spec=importlib.util.spec_from_file_location('buyer_policy_editor',p)
        m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

    def test_editor_saves_policies_and_edges_without_a_build(self):
        import io
        from unittest.mock import Mock
        m=self.module();data=deepcopy(load()['data']);data['item_priorities']['Runner']=120
        original=json.loads((ROOT/'human_data/buyer/graph_edits.json').read_text())
        skips=json.loads((ROOT/'human_data/buyer/skips.json').read_text())
        original['item_values']={**original.get('item_values',{}),'Runner':dict(base=.4,per_ante=.2)}
        body=dict(graph_edits=original,skips=skips,policies=data)
        library_hash=hashlib.sha256((ROOT/'.build/libbuyergraph.so').read_bytes()).hexdigest()
        with TemporaryDirectory() as directory:
            directory=Path(directory)
            for name,value in [('graph_edits.json',original),('skips.json',skips),('policies.json',load()['data'])]:
                (directory/name).write_text(json.dumps(value))
            readable={**m.READABLE,**{name:directory/name for name in ('graph_edits.json','skips.json','policies.json')}}
            handler=object.__new__(m.Handler);handler.path='/api/save';handler.send_json=Mock()
            raw=json.dumps(body).encode();handler.rfile=io.BytesIO(raw);handler.headers={'Content-Length':str(len(raw))}
            with patch.object(m,'DATA',directory),patch.object(m,'READABLE',readable),patch.object(m,'compile_graph',side_effect=AssertionError('core must not be rebuilt')):
                handler.do_POST()
            self.assertEqual(handler.send_json.call_args.args[0],200)
            from Buyer.profiles import snapshot as profile_snapshot
            profile=profile_snapshot(data=directory)
            self.assertEqual(profile['policies']['item_priorities']['Runner'],120)
            self.assertEqual(profile['graph_edits']['item_values']['Runner'],dict(base=.4,per_ante=.2))
        self.assertEqual(hashlib.sha256((ROOT/'.build/libbuyergraph.so').read_bytes()).hexdigest(),library_hash)

    def test_preview_applies_native_conditions_and_item_priorities(self):
        data=deepcopy(load()['data'])
        data['rules']=[dict(id='preview',item='Joker',priority=999,decision='buy',conditions=[dict(field='money',op='>=',value=10)])]
        report=self.module().build_preview(dict(selected=[],money=25,ante=1,policies=data))
        self.assertEqual(report['ranking'][0]['name'],'Joker')
        self.assertEqual(report['ranking'][0]['policy_rule']['rule'],'preview')

    def test_graph_relations_can_turn_off_conditionally(self):
        from Buyer.connections import interaction
        c=normalize(state())
        c['_graph_edits']={'edges':[dict(source='Joker',target='Bull',polarity='attract',formula=dict(base=2),
            conditions=[dict(field='ante',op='>=',value=3)])]}
        a=dict(name='Joker',kind='Joker');b=dict(name='Bull',kind='Joker')
        self.assertEqual(interaction(a,b,c)[0],0)
        c['ante']=3;self.assertEqual(interaction(a,b,c)[0],2)

    def test_rule_can_depend_on_the_derived_synergy_graph(self):
        s=state(jokers=[owned(mult=10)],offers=[offer(name='blocked',effect='JOCKER_FLAT_CHIPS',amount=100)])
        s['buyer']['strategy']={'rules':[dict(id='conditional',item='blocked',decision='reject',priority=500,
            conditions=[dict(field='graph_strength',op='>',value=0)])]}
        q=analyze_shop(s)
        self.assertEqual(q['recommended'],'save')
        self.assertEqual(q['policies'][s['offers'][0]['id']]['rule'],'conditional')

    def test_unaffordable_unknown_voucher_does_not_freeze_the_wallet(self):
        s=VoucherTiming().setup_state(natural=False);s['money']=5
        s['offers'].append(offer(price=3,mult=20))
        q=analyze_shop(s)
        self.assertEqual(q['voucher_budget']['reserve'],0)
        self.assertNotEqual(q['recommended'],'save')
