"""Skip opportunity costs, payout timing and revision-guarded execution."""
from copy import deepcopy
from unittest.mock import Mock,patch
import unittest

from Buyer.skips import decide_skip,_tag,_config
from Buyer.model import normalize
from Buyer.evaluate import _native
from tests.test_buyer import state as simple_state,card,owned
from pairplay.shopping import AutoBuyer
from tests.test_market import state


def menu(tag='tag_economy',*,money=25,current='Small'):
    s=state(money=money,slots=1);g=s['state']
    g.update(phase='BLIND_SELECT',hands_left=1,hand_limit=1,jokers=[{'id':'strong','name':'Strong','engine':{'mult':99},'sell_value':0}],
             blind={'on_deck':current},offers=[])
    g['shop_analysis']['next_blind']={'kind':current,'score':300,'hands':1,'discards':0}
    g['shop_analysis']['generation'].update(weights={'Planet':1},eligible={'Planet':['Pluto']})
    g['shop_analysis']['economy']={'reward_by_kind':{'Small':3,'Big':4,'Boss':5},'dollars_per_unused_hand':1}
    g['skip_context']={'schema_version':1,'skips':0,'hands_played':0,'unused_discards':0,'owned_tags':[],
       'blinds':[{'kind':kind,'name':name,'score':score,'reward':reward,'current':kind==current,
                 'tag':{'key':tag if kind==current else 'tag_economy','config':{'max':40}} if kind!='Boss' else None}
                 for kind,name,score,reward in [('Small','Small Blind',300,3),('Big','Big Blind',450,4),('Boss','The Wall',600,5)]]}
    s['actions_available']=[{'type':name,'parameters':{'blind':current}} for name in ('select_blind','skip_blind')]
    return s


class SkipTests(unittest.TestCase):
    def test_profitable_immediate_reward_beats_blind_and_shop_but_empty_reward_does_not(self):
        s=menu();before=deepcopy(s);r=decide_skip(s)
        self.assertEqual(r['action'],{'type':'skip_blind','blind':'Small'})
        self.assertEqual(s,before)
        r=decide_skip(menu(money=0))
        self.assertEqual(r['action']['type'],'select_blind')
        self.assertEqual(r['alternatives'][0]['shops_forgone'],1)
        self.assertEqual(len(r['alternatives']),1) # One advertised decision, then reobserve.

    def test_investment_is_paid_only_after_a_boss_victory(self):
        s=menu('tag_investment',current='Big',money=10);r=decide_skip(s)
        self.assertEqual(r['action'],{'type':'skip_blind','blind':'Big'})
        a=r['alternatives'][0]
        self.assertGreaterEqual(a['skip_prediction']['terminal_cash'],40)
        c=_config(s,s['state']['skip_context']['blinds'][-1],{})
        before=c['money'];pending,packs=_tag(c,{'key':'tag_investment','config':{'dollars':25}},s['state']['skip_context'])
        self.assertEqual(c['money'],before);self.assertEqual(pending,[{'when':'Boss','dollars':25}])

    def test_native_legality_missing_metadata_unknown_tags_and_boss_are_respected(self):
        s=menu();s['actions_available']=s['actions_available'][:1]
        self.assertEqual(decide_skip(s)['action']['type'],'select_blind')
        s=menu();del s['state']['skip_context']
        self.assertIn('reopen',decide_skip(s)['reason'])
        s=menu('tag_future_unknown');s['state']['skip_context']['blinds'][1]['tag']=None
        r=decide_skip(s);self.assertEqual(r['action']['type'],'select_blind')
        self.assertEqual(r['alternatives'][0]['status'],'unavailable')
        self.assertEqual(decide_skip(menu(current='Boss'))['action']['type'],'select_blind')
        self.assertEqual(decide_skip(menu(),options={'skip_policy':'disabled'})['action']['type'],'select_blind')

    def test_visible_boss_constraints_are_marshalled_to_existing_c(self):
        s=menu();b=s['state']['skip_context']['blinds'][-1]
        b['name']='The Club';c=_config(s,b,{})
        self.assertEqual(c['visible_blind_rule'],{'suit':1})
        b['name']='The Psychic';self.assertEqual(_config(s,b,{})['visible_blind_rule']['required_play_count'],5)
        b['name']='The House'
        with self.assertRaisesRegex(ValueError,'does not represent'):_config(s,b,{})

    def test_boss_masks_respect_wild_stone_smeared_and_pareidolia(self):
        cards=[card(2,0,enchant='ENCHANT_WILD'),card(13,1,enchant='ENCHANT_STONE'),card(4,3)]
        c=normalize(simple_state(cards,hand_limit=3));c['visible_blind_rule']={'suit':1}
        native=_native(c,c['deck'],[],1,0,100)
        flags={x.id:x.debuffed for x in native.cards_in_hand}
        self.assertTrue(flags[cards[0].id]);self.assertFalse(flags[cards[1].id]);self.assertFalse(flags[cards[2].id])
        c['jokers']=[owned(effect='JOCKER_SMEARED')]
        self.assertTrue(next(x for x in _native(c,c['deck'],[],1,0,100).cards_in_hand if x.id==cards[2].id).debuffed)
        c['visible_blind_rule']={}
        self.assertFalse(any(x.debuffed for x in _native(c,c['deck'],[],1,0,100).cards_in_hand))
        c['visible_blind_rule']={'faces':True};c['jokers']=[owned(effect='JOCKER_PAREIDOLIA')]
        self.assertTrue(all(x.debuffed for x in _native(c,c['deck'],[],1,0,100).cards_in_hand))

    def test_skip_confirmation_requires_next_blind_or_reward_pack_not_merely_revision(self):
        s=menu();bot=AutoBuyer();log=Mock()
        self.assertEqual(bot.next_action(s,log)['type'],'skip_blind');bot.sent(s)
        a=deepcopy(s);a['action_revision']+=1
        self.assertIsNone(bot.next_action(a,log))
        a['state']['blind']={}
        self.assertIsNone(bot.next_action(a,log))
        a['state']['blind']['on_deck']='Big'
        a['actions_available']=[{'type':'select_blind','parameters':{'blind':'Big'}}]
        self.assertEqual(bot.next_action(a,log),{'type':'select_blind','blind':'Big'})
        self.assertIsNone(bot.pending)


if __name__=='__main__':unittest.main()
