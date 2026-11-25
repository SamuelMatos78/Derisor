"""Buyer execution contracts: real valuation, mocked API, no game mutations."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import json

from pairplay.balatrobot import InvalidState
from pairplay.shopping import AutoBuyer
from pairplay.__main__ import _run_bridge


def snapshot():
    return {'session_id':'session','action_revision':1,'actions_available':[
        {'type':'buy_item','parameters':{'id':{'item_ids':['offer']}}},
        {'type':'cash_out'}], 'state':{'phase':'SHOP','busy':False,'money':10,'ante':1,
        'blind':{'name':'Small Blind','score':0,'target_score':300},
        'hands_left':1,'discards_left':0,'hand_limit':1,'jokers':[],'consumables':[],
        'full_deck':[{'rank_id':14,'suit':'Hearts'}],
        'offers':[{'id':'offer','name':'Joker','kind':'Joker','cost':2,'sell_value':1}],
        'buyer':{'samples':1,'formation_samples':1,'max_rounds':1,'max_pairs':0}}}


def buy_done(snap):
    result=deepcopy(snap);result['action_revision']+=1;result['state']['offers']=[]
    result['state']['money']-=2
    result['state']['jokers']=[{'id':'new-owned','name':'Joker','sell_value':1}]
    result['actions_available']=[{'type':'cash_out'}]
    return result


class ShoppingExecutionTests(unittest.TestCase):
    def test_recorded_first_seed_throwback_waits_for_its_six_dollar_debit(self):
        fixture=json.loads((Path(__file__).parent/'fixtures/purchase-delayed-debit.json').read_text())
        bot=AutoBuyer();bot.proposed=fixture['buy'];bot.sent(fixture['before'])
        self.assertFalse(bot._confirmed(fixture['attached']))
        self.assertTrue(bot._confirmed(fixture['settled']))

    def test_removed_joker_does_not_confirm_before_the_sale_credit(self):
        s=snapshot();s['state'].update(money=0,jokers_capacity=1,
            jokers=[{'id':'old','name':'Joker','sell_value':2}])
        s['state']['offers'][0].update(name='Ice Cream',cost=2)
        s['actions_available']=[{'type':'sell_item','parameters':{'id':{'item_ids':['old']}}}]
        bot=AutoBuyer();bot.next_action(s,Mock());bot.sent(s)
        pending=deepcopy(s);pending['action_revision']=2;pending['state']['jokers']=[]
        self.assertIsNone(bot.next_action(pending,Mock()))

    def test_attached_joker_does_not_confirm_before_the_queued_cash_debit(self):
        s=snapshot();bot=AutoBuyer();log=Mock()
        bot.next_action(s,log);bot.sent(s)
        attached=buy_done(s);attached['state']['money']=s['state']['money']
        self.assertIsNone(bot.next_action(attached,log))
        self.assertIsNotNone(bot.pending)
        self.assertEqual(bot.next_action(buy_done(s),log),{'type':'cash_out'})

    def test_real_buyer_purchase_then_save_and_no_duplicate_on_same_revision(self):
        s=snapshot();bot=AutoBuyer();log=Mock();before=deepcopy(s)
        self.assertEqual(bot.next_action(s,log),{'type':'buy_item','id':'offer'})
        bot.sent(s)
        self.assertIsNone(bot.next_action(s,log))
        incomplete=buy_done(s);incomplete['state']['jokers']=[]
        self.assertIsNone(bot.next_action(incomplete,log))
        self.assertEqual(bot.next_action(buy_done(s),log),{'type':'cash_out'})
        self.assertEqual(s,before)

    def test_planet_is_used_with_its_new_observed_id_before_next_purchase(self):
        s=snapshot();s['state']['offers'][0].update(name='Pluto',kind='Planet',cost=3)
        bot=AutoBuyer();self.assertEqual(bot.next_action(s,Mock())['type'],'buy_item');bot.sent(s)
        after=deepcopy(s);after['action_revision']=2;after['state']['offers']=[]
        after['state']['money']=7;after['state']['consumables']=[{'id':'owned-planet','name':'Pluto'}]
        after['actions_available']=[{'type':'use_consumable','parameters':{'id':{'item_ids':[{'id':'owned-planet'}]}}},{'type':'cash_out'}]
        self.assertEqual(bot.next_action(after,Mock()),{'type':'use_consumable','id':'owned-planet'})
        bot.sent(after);self.assertIsNone(bot.next_action(after,Mock()))
        after=deepcopy(after);after['action_revision']=3;after['state']['consumables']=[]
        after['state']['poker_hand_levels']={'High Card':2}
        self.assertEqual(bot.next_action(after,Mock()),{'type':'cash_out'})

    def test_replacement_sale_is_confirmed_before_purchase_and_price_is_rechecked(self):
        s=snapshot();s['state'].update(money=0,jokers_capacity=1,
            jokers=[{'id':'old','name':'Joker','sell_value':2}])
        s['state']['offers'][0].update(name='Ice Cream',cost=2)
        s['actions_available']=[{'type':'sell_item','parameters':{'id':{'item_ids':['old']}}}]
        bot=AutoBuyer();self.assertEqual(bot.next_action(s,Mock()),{'type':'sell_item','id':'old'});bot.sent(s)
        after=deepcopy(s);after['action_revision']=2;after['state'].update(jokers=[],money=2)
        after['actions_available']=[{'type':'buy_item','parameters':{'id':{'item_ids':['offer']}}}]
        self.assertEqual(bot.next_action(after,Mock()),{'type':'buy_item','id':'offer'})
        after['state']['offers'][0]['cost']=3
        with self.assertRaisesRegex(InvalidState,'price changed'):bot.next_action(after,Mock())

    def test_unadvertised_id_or_session_change_never_executes_an_alternative(self):
        s=snapshot();s['actions_available'][0]['parameters']['id']['item_ids']=['wrong']
        bot=AutoBuyer()
        with self.assertRaisesRegex(InvalidState,'not advertised'):bot.next_action(s,Mock())
        s=snapshot();bot=AutoBuyer();bot.next_action(s,Mock());bot.sent(s)
        later=buy_done(s);later['session_id']='different'
        with self.assertRaisesRegex(InvalidState,'session changed'):bot.next_action(later,Mock())

    def test_missing_mutation_times_out_without_repeating_the_action(self):
        s=snapshot();bot=AutoBuyer(timeout=1);bot.next_action(s,Mock());bot.sent(s)
        bot.pending['started']-=2
        with self.assertRaisesRegex(InvalidState,'not observed'):bot.next_action(s,Mock())

    def test_offline_only_hanged_man_is_not_bought_for_live_blind_adapter(self):
        s=snapshot();s['state']['offers'][0].update(name='The Hanged Man',kind='Tarot')
        log=Mock();action=AutoBuyer().next_action(s,log)
        self.assertEqual(action,{'type':'cash_out'})
        self.assertEqual(log.event.call_args.kwargs['execution_excluded_ids'],['offer'])

    def test_unknown_baseline_stops_instead_of_spending_or_leaving(self):
        s=snapshot();s['state']['jokers']=[{'id':'blood','name':'Bloodstone'}]
        with self.assertRaisesRegex(InvalidState,'cannot evaluate'):AutoBuyer().next_action(s,Mock())

    def test_transition_actions_follow_actual_api_parameters(self):
        bot=AutoBuyer();s=snapshot();s['state']['phase']='ROUND_EVAL'
        self.assertEqual(bot.next_action(s,Mock()),{'type':'cash_out'});bot.sent(s)
        later=deepcopy(s);later['action_revision']=2;later['state']['phase']='BLIND_SELECT'
        later['actions_available']=[{'type':'select_blind','parameters':{'blind':'Big'}}]
        self.assertEqual(bot.next_action(later,Mock()),{'type':'select_blind','blind':'Big'})


class SurplusShoppingTests(unittest.TestCase):
    def shop(self, **changes):
        s=snapshot();s['state'].update(money=80,ante=7,offers=[],
            shop_analysis={'reroll_cost':5,'next_blind':{'kind':'Small','score':10,'hands':1,'discards':0},
                           'generation':{'weights':{'Planet':1},'eligible':{'Planet':['Pluto']},'slots_per_reroll':2}})
        s['state'].update(changes)
        s['actions_available']=[{'type':'reroll_shop'},{'type':'cash_out'}]
        return s

    def test_reinvestment_does_not_reward_extra_hands_and_overkill(self):
        from tests.test_buyer import state,card,offer,owned
        from Buyer.purchase import analyze_shop
        weak=offer(name='weak',price=2,mult=1);strong=offer(name='strong',price=2,mult=3)
        s=state([card(),card(),card()],money=80,hands_left=3,hand_limit=1,
            jokers=[owned(mult=3)],offers=[weak,strong],
            next_blind={'kind':'Small','score':110,'hands':3,'discards':0})
        report=analyze_shop(s)
        self.assertEqual(report['recommended'],strong['id'])
        self.assertEqual(report['baseline']['mean_round_score'],128)
        self.assertEqual(report['baseline']['mean_score_per_played_hand'],64)
        best=report['buylist'][0]
        self.assertEqual(best['prediction']['mean_round_score'],112)
        self.assertEqual(best['prediction']['mean_score_per_played_hand'],112)
        self.assertEqual(best['delta_score'],-16)
        self.assertEqual(best['prediction']['surplus_reinvestment_gain'],48)

    def test_real_81_dollar_shop_includes_observed_packs_and_both_reroll_slots(self):
        import json
        from Buyer.purchase import analyze_shop
        s=json.loads((Path(__file__).parent/'fixtures/surplus-shop-api.json').read_text())
        # Small deterministic offer sample for this contract regression;
        # full-default timing/quality is recorded separately in market results.
        s['buyer']={**s.get('buyer',{}),'offer_samples':4}
        before=deepcopy(s);report=analyze_shop(s)
        self.assertEqual(report['reroll']['slots'],2)
        self.assertEqual(report['reroll']['cost'],5)
        self.assertEqual(report['reroll']['mandatory_interest_reserve'],0)
        self.assertEqual({p['offer_id'] for p in report['packs']},
                         {p['id'] for p in s['state']['shop']['boosters']})
        self.assertTrue(all(p['expected_total_spend']==p['cost'] for p in report['packs']))
        self.assertEqual(s,before)

    def test_surplus_buys_and_uses_a_useful_planet_even_when_short_horizon_clears(self):
        s=self.shop(offers=[{'id':'p','name':'Pluto','kind':'Planet','cost':3}])
        s['buyer']={'max_rerolls_per_shop':0}
        s['actions_available'].append({'type':'buy_item','parameters':{'id':{'item_ids':['p']}}})
        bot=AutoBuyer();log=Mock()
        self.assertEqual(bot.next_action(s,log),{'type':'buy_item','id':'p'})
        report=log.event.call_args.kwargs['report']
        self.assertGreater(report['buylist'][0]['prediction']['surplus_reinvestment_gain'],0)
        self.assertEqual(report['shop_policy']['mandatory_interest_reserve'],0)
        s['state']['money']=25
        self.assertEqual(AutoBuyer().next_action(s,Mock()),{'type':'buy_item','id':'p'})

    def test_reroll_is_confirmed_once_then_new_offer_is_reassessed(self):
        s=self.shop();bot=AutoBuyer();log=Mock();before=deepcopy(s)
        self.assertEqual(bot.next_action(s,log),{'type':'reroll_shop'})
        self.assertEqual(log.event.call_args.kwargs['report']['reroll']['probability_any_purchase'],1)
        bot.sent(s);self.assertIsNone(bot.next_action(s,log))
        after=deepcopy(s);after['action_revision']=2;after['state']['money']=75
        after['state']['shop_analysis']['reroll_cost']=6
        after['state']['offers']=[{'id':'p','name':'Pluto','kind':'Planet','cost':3}]
        after['actions_available'].append({'type':'buy_item','parameters':{'id':{'item_ids':['p']}}})
        after['buyer']={'max_rerolls_per_shop':1}
        self.assertEqual(bot.next_action(after,log),{'type':'buy_item','id':'p'})
        self.assertEqual((bot.rerolls_used,bot.reroll_spent),(1,5))
        self.assertEqual(s,before)

    def test_reroll_charge_mismatch_stops(self):
        s=self.shop();bot=AutoBuyer();bot.next_action(s,Mock());bot.sent(s)
        after=deepcopy(s);after['action_revision']=2
        after['state']['offers']=[{'id':'new','name':'Mercury','kind':'Planet','cost':3}]
        with self.assertRaisesRegex(InvalidState,'charge differs'):bot.next_action(after,Mock())

    def test_no_reroll_without_legality_but_no_automatic_interest_floor(self):
        s=self.shop();s['actions_available']=[{'type':'cash_out'}]
        self.assertEqual(AutoBuyer().next_action(s,Mock()),{'type':'cash_out'})
        s=self.shop(money=30)
        self.assertEqual(AutoBuyer().next_action(s,Mock()),{'type':'reroll_shop'})

    def test_budget_limit_and_missing_pool_are_explicit(self):
        from Buyer.purchase import analyze_shop
        s=self.shop();s['buyer']={'rerolls_used':2,'max_rerolls_per_shop':2}
        self.assertIn('limit',analyze_shop(s)['reroll']['reason'])
        s=self.shop();del s['state']['shop_analysis']['generation']['eligible']
        self.assertIn('pool',analyze_shop(s)['reroll']['reason'])

    def test_terminal_boss_has_no_surplus_overkill_purchase(self):
        s=self.shop(ante=8,offers=[{'id':'p','name':'Pluto','kind':'Planet','cost':3}])
        s['state']['shop_analysis']['next_blind']['kind']='Boss'
        # No future investment benefit after the declared last round.
        s['buyer']={'max_rerolls_per_shop':0}
        self.assertEqual(AutoBuyer().next_action(s,Mock()),{'type':'cash_out'})

    def test_money_sensitive_reroll_is_not_valued_as_free(self):
        from Buyer.purchase import analyze_shop
        s=self.shop(jokers=[{'id':'bull','name':'Bull','visible_properties':{'extra':2}}])
        g=s['state']['shop_analysis']['generation'];g['weights']={'Planet':1,'Spectral':999}
        g['eligible']['Spectral']=['Aura']
        report=analyze_shop(s)
        self.assertFalse(report['reroll']['recommended'])
        self.assertLess(report['reroll']['projected_shop_score_per_hand'],report['baseline']['mean_score_per_played_hand'])


class ShoppingOrchestratorTests(unittest.TestCase):
    def test_one_process_buys_leaves_selects_blind_and_plays(self):
        initial=snapshot();bought=buy_done(initial);selected=deepcopy(bought)
        selected['action_revision']=3;selected['state']['phase']='BLIND_SELECT'
        selected['actions_available']=[{'type':'select_blind','parameters':{'blind':'Small'}}]
        hand=deepcopy(selected);hand['action_revision']=4;hand['state']['phase']='SELECTING_HAND'
        client=Mock();client.health.return_value={'server':{'status':'running'},
            'balatro':{'connection':'connected','session_match':True}}
        client.state.side_effect=[initial,initial,bought,bought,selected,selected,hand]
        client.decision.return_value={'action_revision':4,'decision':{'evaluation':{'hand':'High Card'},
            'bridge_action':{'type':'play_cards','cards':['ace']}}}
        client.dispatch.return_value={'message':'accepted'}
        with TemporaryDirectory() as directory:
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(directory)/'eye.json',
                auto_buy=True,shop_advice=False,stop_at_shop=False,observe=False,
                performance_history=None,poll_interval=.001,max_actions=0,max_plays=1)
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):
                _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},Mock())
        self.assertEqual([c.args[0]['type'] for c in client.dispatch.call_args_list],
                         ['buy_item','cash_out','select_blind','play_cards'])
        self.assertEqual([c.args[1] for c in client.dispatch.call_args_list],[1,2,3,4])
        client.decision.assert_called_once()

    def test_price_change_during_evaluation_stops_before_any_dispatch(self):
        initial=snapshot();changed=deepcopy(initial);changed['action_revision']=2
        changed['state']['offers'][0]['cost']=3
        client=Mock();client.health.return_value={'server':{'status':'running'},
            'balatro':{'connection':'connected','session_match':True}}
        client.state.side_effect=[initial,changed,changed]
        with TemporaryDirectory() as directory:
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(directory)/'eye.json',
                auto_buy=True,shop_advice=False,stop_at_shop=False,observe=False,
                performance_history=None,poll_interval=.001,max_actions=0,max_plays=0)
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):
                with self.assertRaisesRegex(InvalidState,'price changed'):
                    _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},Mock())
        client.dispatch.assert_not_called()

    def test_observe_mode_proposes_buy_without_dispatch(self):
        client=Mock();client.health.return_value={'server':{'status':'running'},
            'balatro':{'connection':'connected','session_match':True}}
        client.state.return_value=snapshot()
        with TemporaryDirectory() as directory:
            args=SimpleNamespace(endpoint='http://127.0.0.1:8765',hand_history=Path(directory)/'eye.json',
                auto_buy=True,shop_advice=False,stop_at_shop=False,observe=True,
                performance_history=None,poll_interval=.001,max_actions=0,max_plays=0)
            with patch('pairplay.__main__.DerisorBridgeClient',return_value=client):
                _run_bridge(args,{}, {'fewest_cards':False,'allow_discard':True},Mock())
        client.dispatch.assert_not_called();client.decision.assert_not_called()


if __name__=='__main__':unittest.main()
