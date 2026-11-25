"""Public-data controls from the series ending 03; no live game commands."""
from copy import deepcopy
from dataclasses import replace
import unittest

import derrisor as d
from Buyer.evaluate import _deferred_tarot
from Buyer.market import _attach_hand, _targeted_offer, apply_shop_tags, forecast
from Buyer.model import normalize, candidate, transform
from Buyer.response import ResponseEvaluator
from Buyer.skips import _tag, decide_skip
from tests.test_skips import menu
from tests.test_market import state


class Series03Tests(unittest.TestCase):
    def test_stone_ignores_rank_and_roundtrip_restores_it_once(self):
        for rank in (2,10,13,14):
            nominal=11 if rank==14 else min(rank,10)
            original=d.Card('card',rank,nominal+7,1)
            stone=transform([original],{'op':'enhance','value':'ENCHANT_STONE'},['card'])[0]
            game=d.GameState(cards_in_hand=[stone],hands=1,target_score=1000)
            self.assertEqual(d.evaluate(game,[0])['evaluation']['minimum_score'],62)
            game.items=[d.Item('bonus',effect='ITEM_BONUS_TWO')]
            projected=d.evaluate(game,[0],item=0,lucky_first=0)['evaluation']['minimum_score']
            restored=transform([stone],{'op':'enhance','value':'ENCHANT_BONUS'},['card'])[0]
            self.assertEqual(restored.chips,nominal+7)
            self.assertEqual(projected,d.evaluate(replace(game,cards_in_hand=[restored],items=[]),[0])['evaluation']['minimum_score'])

    def test_native_pack_targets_do_not_force_the_live_player_to_use_a_neutral_item(self):
        game=d.GameState(cards_in_hand=[d.Card('ace',14,11,1)],hands=1,target_score=1000,
                         items=[d.Item('sun',effect='ITEM_HEARTS')])
        before=deepcopy(game)
        self.assertEqual(d.decide_blind(game,allow_discard=False)['action']['type'],'PLAY_CARDS')
        preparation=d.item_targets(game)
        self.assertEqual(preparation['action']['type'],'USE_CONSUMABLE')
        self.assertEqual(preparation['action']['targets'],[{'slot':0,'id':'ace'}])
        self.assertEqual(game,before)
        with self.assertRaises(ValueError):d.item_targets(game,1)

    def test_pack_suit_tarot_without_immediate_gain_still_gets_a_native_target(self):
        snap=state();config=normalize(snap)
        # A single public card suffices to isolate the old immediate-use gate.
        config['deck']=[d.Card('ace',14,11,1)];config['hand_size']=1
        config['raw']['editable_hand_cards']=config['deck']
        config['raw']['editable_card_ids']=['ace']
        engine=ResponseEvaluator();engine.evaluate(config,formation=False)
        row=_targeted_offer(config,{'id':'sun','name':'The Sun','kind':'Tarot','cost':0,'_pack_use':True},engine)
        self.assertEqual(row['targets'],['ace'])
        self.assertEqual(candidate(config,row)['deck'][0].nipe,0)

    def test_death_native_destination_is_translated_to_python_source_destination(self):
        snap=state();config=normalize(snap)
        config['deck']=[d.Card('left',2,2,1),d.Card('right',14,11,0)]
        config['hand_size']=2;config['raw']['editable_hand_cards']=config['deck']
        config['raw']['editable_card_ids']=['left','right']
        engine=ResponseEvaluator();engine.evaluate(config,formation=False)
        row=_targeted_offer(config,{'id':'death','name':'Death','kind':'Tarot','cost':0,'_pack_use':True},engine)
        self.assertEqual(row['targets'],['right','left'])
        changed=candidate(config,row)
        self.assertEqual([c.level for c in changed['deck']],[14,14])
        game=d.GameState(cards_in_hand=config['deck'],items=[d.Item('death',effect='ITEM_DEATH')],hands=1,target_score=1000)
        expected=d.evaluate(game,[0,1],item=0,lucky_first=0,lucky_second=1)['evaluation']['minimum_score']
        self.assertEqual(d.evaluate(replace(game,cards_in_hand=changed['deck'],items=[]),[0,1])['evaluation']['minimum_score'],expected)
        # The stored-Tarot synthetic path must apply the same direction.
        config['transform']={'name':'Death','operation':{'op':'copy','count':2}}
        held,_,_=_deferred_tarot(config,list(config['deck']),[],[0,200000])
        self.assertEqual([c.level for c in held],[14,14])

    def test_negative_is_deferred_and_fits_a_full_joker_inventory(self):
        snap=menu('tag_negative');config=normalize(snap);before=deepcopy(config)
        pending,packs=_tag(config,{'key':'tag_negative'},snap['state']['skip_context'])
        self.assertEqual(config,before);self.assertEqual(packs,[])
        self.assertEqual(pending,[{'when':'Shop','tag':'tag_negative'}])
        offers=[{'id':'free','name':'Joker','kind':'Joker','cost':2,'sell_value':1}]
        rows,applied,left=apply_shop_tags(config,offers,['tag_negative'])
        self.assertEqual(applied,['tag_negative']);self.assertEqual(left,[])
        self.assertEqual(offers[0]['cost'],2)
        self.assertEqual(rows[0]['cost'],0)
        self.assertEqual(rows[0]['edition_key'],'e_negative')
        config['joker_limit']=len(config['jokers'])
        added=candidate(config,rows[0])
        self.assertEqual(len(added['jokers']),len(config['jokers'])+1)
        self.assertEqual(added['joker_limit'],config['joker_limit']+1)

    def test_shop_tags_respect_natural_editions_and_trigger_once_each(self):
        c=normalize(state())
        rows=[{'id':'t','name':'Strength','kind':'Tarot','cost':3},
              {'id':'h','name':'Joker','kind':'Joker','cost':4,'edition_key':'e_holo'},
              {'id':'b','name':'Ice Cream','kind':'Joker','cost':5}]
        result,applied,pending=apply_shop_tags(c,rows,['tag_negative','tag_foil'])
        self.assertEqual(applied,['tag_negative']);self.assertEqual(pending,['tag_foil'])
        self.assertEqual(result[1]['edition_key'],'e_holo')
        self.assertEqual(result[2]['edition_key'],'e_negative')
        coupon,_,_=apply_shop_tags(c,[{'id':'j','name':'Joker','kind':'Joker','cost':4,'sell_value':2}],['tag_coupon'])
        self.assertEqual((coupon[0]['cost'],coupon[0]['sell_value']),(0,2))

    def test_tagged_next_shop_is_free_and_does_not_change_ordinary_reroll(self):
        snap=state(money=10,slots=1)
        snap['state']['shop_analysis']['generation'].update(weights={'Joker':1},eligible={'Joker':['Joker']})
        snap['state']['shop_analysis']['pricing']['edition_rate']=0
        config=normalize(snap);engine=ResponseEvaluator();baseline=engine.evaluate(config,formation=False)
        before=deepcopy(config)
        tagged=forecast(config,engine,baseline,shop_tags=['tag_negative'])
        ordinary=forecast(config,engine,baseline)
        self.assertEqual(tagged['reveal_kind'],'next_shop');self.assertEqual(tagged['cost'],0)
        applied=tagged['reward_tags_applied_expected_count']['tag_negative']
        pending=tagged['reward_tags_pending_expected_count'].get('tag_negative',0)
        self.assertAlmostEqual(applied+pending,1)
        self.assertGreater(applied,.99)
        self.assertLess(tagged['expected_total_spend'],ordinary['expected_total_spend'])
        self.assertEqual(ordinary['reveal_kind'],'reroll')
        self.assertEqual(ordinary['cost'],config['analysis']['reroll_cost'])
        self.assertEqual(config,before)

    def test_investment_small_skip_prices_visible_boss_instead_of_dropping_reward(self):
        report=decide_skip(menu('tag_investment',current='Small',money=10))
        alternative=report['alternatives'][0]
        self.assertEqual(alternative['status'],'evaluated')
        self.assertEqual(alternative['deferred_reward_values'][0]['expected_dollars'],25)
        self.assertEqual(alternative['investment_boss_projection']['name'],'The Wall')
        self.assertNotIn('deferred_uncredited',alternative)


if __name__=='__main__':unittest.main()
