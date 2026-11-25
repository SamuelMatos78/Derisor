"""Native scoring, policy boundaries, observation parsing and offline replay."""
import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
import derrisor as d
from pairplay.catalog import item, joker, state_from_dict
from pairplay.vision import card_tooltip, phase, sort_buttons
from pairplay.session import Executor

ROOT = Path(__file__).resolve().parent.parent


def card(rank=14, suit=0, **kw):
    chips = 0 if kw.get('enchant') == 'ENCHANT_STONE' else 11 if rank == 14 else min(rank,10)
    return d.Card(f'{rank}-{suit}', rank, chips, suit,
                  royal=rank in (11,12,13), **kw)


class NativeLiveTests(unittest.TestCase):
    def score(self, state, slots, **args):
        return d.evaluate(state, slots, **args)['evaluation']['expected_score']

    def test_deterministic_tarots_and_spectral(self):
        for name, expected in [('Justice',32),('The Empress',80),('The Hierophant',46),
                               ('Deja Vu',27),('Black Hole',52)]:
            state=d.GameState(100,[card()],items=[item(name,'consumable')])
            args=dict(item=0) if name=='Black Hole' else dict(item=0,lucky_first=0)
            self.assertEqual(self.score(state,[0],**args),expected,name)
        s=d.GameState(50,[card(2),card(14,1)],items=[item('Death','death')])
        self.assertEqual(self.score(s,[0,1],item=0,lucky_first=0,lucky_second=1),64)
        with self.assertRaises(d.Error):
            self.score(s,[0,1],item=0,lucky_first=1,lucky_second=0)
        result=d.decide_blind(d.GameState(27,[card()],items=[item('Deja Vu','red')]))
        self.assertEqual(result['action']['type'],'USE_CONSUMABLE')
        self.assertEqual([r['slot'] for r in result['action']['targets']],[0])

    def test_projection_changes_classification_and_stone_does_not_pair(self):
        cards=[card(2),card(3),card(4),card(5),card(6,3,enchant='ENCHANT_WILD')]
        self.assertEqual(self.score(d.GameState(0,cards),list(range(5))),960)
        s=d.GameState(0,[card(14,enchant='ENCHANT_STONE'),card(2,1)])
        self.assertEqual(self.score(s,[0,1]),57)
        debuff=replace(s,cards_in_hand=[replace(s.cards_in_hand[0],debuffed=True),s.cards_in_hand[1]])
        self.assertEqual(self.score(debuff,[0,1]),7)
        s=d.GameState(0,[card(9),card(9,1)],items=[item('Strength','strength')])
        self.assertEqual(self.score(s,[0,1],item=0,lucky_first=0,lucky_second=1),60)

    def test_polychrome_applies_after_mult_enhancement(self):
        s=d.GameState(0,[card(enchant='ENCHANT_MULT',edit='EDIT_POLYCHROME')])
        self.assertEqual(self.score(s,[0]),120)
        s=d.GameState(0,[card(enchant='ENCHANT_LUCKY'),card(2,1,enchant='ENCHANT_GLASS')])
        # Lucky followed by Glass uses the ordered finite score law.
        s.cards_in_hand[1]=card(14,1,enchant='ENCHANT_GLASS')
        self.assertAlmostEqual(self.score(s,[0,1]),.8*128+.2*1408)

    def test_gold_money_is_only_at_round_end_and_live_lucky_rate(self):
        s=d.GameState(16,[card(),card(2,1,enchant='ENCHANT_GOLD')])
        self.assertEqual(d.evaluate(s,[0])['evaluation']['expected_money'],3)
        self.assertEqual(d.evaluate(replace(s,target_score=17),[0])['evaluation']['expected_money'],0)
        s=d.GameState(0,[card(enchant='ENCHANT_LUCKY')],lucky_money_denominator=15)
        self.assertAlmostEqual(d.evaluate(s,[0])['evaluation']['expected_money'],20/15)
        self.assertEqual(d.evaluate(replace(s,lucky_money_denominator=20),[0])['evaluation']['expected_money'],1)

    def test_retriggers_and_ordered_held_effects(self):
        js=[joker('Baron','baron',count=2,money=0),joker('Mime','mime',count=2,money=0)]
        s=d.GameState(0,[card(),card(13,1,enchant='ENCHANT_STEEL',seal='SEAL_RED')],jockers=js)
        self.assertAlmostEqual(self.score(s,[0]),16*1.5**6)
        s=d.GameState(0,[card(2,seal='SEAL_RED')],jockers=[joker('Hack','hack',count=1,money=0)])
        self.assertEqual(self.score(s,[0]),11)
        s=d.GameState(0,[card(12)],hands=1,jockers=[joker('Dusk','dusk',count=1,money=0)])
        self.assertEqual(self.score(s,[0]),25)

    def test_common_jokers_apply_conditions_in_c(self):
        s=d.GameState(0,[card(),card(14,1)],jockers=[joker('Jolly Joker','jolly',count=1,money=0)])
        self.assertEqual(self.score(s,[0,1]),320)
        self.assertEqual(self.score(s,[0]),16)
        s=d.GameState(0,[card(4)],jockers=[joker('Even Steven','even',count=1,money=0)])
        self.assertEqual(self.score(s,[0]),45)
        s=d.GameState(0,[card(3)],jockers=[joker('Odd Todd','odd',count=1,money=0)])
        self.assertEqual(self.score(s,[0]),39)

    def test_description_adapters_cover_rank_bonus_and_hand_multipliers(self):
        self.assertEqual(self.score(d.GameState(0,[card()],jockers=[joker('Scholar','scholar',count=1,money=0)]),[0]),180)
        self.assertEqual(self.score(d.GameState(0,[card(10)],jockers=[joker('Walkie Talkie','walkie',count=1,money=0)]),[0]),125)
        self.assertEqual(self.score(d.GameState(0,[card(8)],jockers=[joker('Fibonacci','fib',count=1,money=0)]),[0]),117)
        self.assertEqual(self.score(d.GameState(0,[card(2),card(3,1),card(4,2),card(5,3),card(6)],
                                               jockers=[joker('Runner','runner',count=1,money=0)]),list(range(5))),260)
        pair=d.GameState(0,[card(),card(14,1)],jockers=[joker('The Duo','duo',count=1,money=0)])
        self.assertEqual(self.score(pair,[0,1]),128)
        family=d.GameState(0,[card(8),card(8,1),card(8,2),card(8,3),card(2)],
                           jockers=[joker('The Family','family',count=1,money=0)])
        self.assertEqual(self.score(family,list(range(5))),2576)

    def test_description_adapters_apply_global_and_held_conditions(self):
        last=d.GameState(0,[card()],hands=1,jockers=[joker('Acrobat','acrobat',count=1,money=0)])
        earlier=replace(last,hands=2)
        self.assertEqual(self.score(last,[0]),48)
        self.assertEqual(self.score(earlier,[0]),16)
        black=d.GameState(0,[card(),card(2,1)],jockers=[joker('Blackboard','black',count=1,money=0)])
        red=replace(black,cards_in_hand=[card(),card(2,0)])
        self.assertEqual(self.score(black,[0]),48)
        self.assertEqual(self.score(red,[0]),16)
        raised=d.GameState(0,[card(),card(2,1)],jockers=[joker('Raised Fist','raised',count=1,money=0)])
        self.assertEqual(self.score(raised,[0]),80)
        swash=d.GameState(0,[card()],jockers=[joker('Swashbuckler','swash',count=1,money=0),
                                              d.Jocker('other',sell_value=10)])
        self.assertEqual(self.score(swash,[0]),176)
        stencil=d.GameState(0,[card()],max_jokers=6,
                            jockers=[joker('Joker Stencil','stencil',count=1,money=0)])
        self.assertEqual(self.score(stencil,[0]),96)

    def test_description_adapters_change_scoring_and_gold_income(self):
        splash=d.GameState(0,[card(2),card(3,1),card(4,2),card(5,3),card(7)],
                           jockers=[joker('Splash','splash',count=1,money=0)])
        self.assertEqual(self.score(splash,list(range(5))),26)
        pareidolia=d.GameState(0,[card(2)],jockers=[joker('Pareidolia','pareidolia',count=1,money=0),
                                                    joker('Scary Face','scary',count=1,money=0)])
        self.assertEqual(self.score(pareidolia,[0]),37)
        seeing=d.GameState(0,[card(14,1),card(14,0)],
                           jockers=[joker('Seeing Double','seeing',count=1,money=0)])
        self.assertEqual(self.score(seeing,[0,1]),128)
        gold=d.GameState(0,[card(enchant='ENCHANT_GOLD')],
                         jockers=[joker('Golden Ticket','ticket',count=1,money=0)])
        self.assertEqual(d.evaluate(gold,[0])['evaluation']['expected_money'],4)
        triboulet=d.GameState(0,[card(13)],
                              jockers=[joker('Triboulet','triboulet',count=1,money=0)])
        self.assertEqual(self.score(triboulet,[0]),30)

    def test_spare_trousers_supports_two_pair_and_full_house_growth(self):
        from pairplay.catalog import JOKERS
        spec=JOKERS['Spare Trousers']['pairplay']['jocker']
        self.assertEqual((spec['effect'],spec['hand'],spec['amount']),
                         ('JOCKER_HAND_GROWTH','TWO_PAIR',2))
        trousers=joker('Spare Trousers','trousers',count=1,money=0)
        trousers.mult=6  # accumulated value observed from the live tooltip
        cases=[([card(2),card(2,1),card(3),card(3,1)],[0,1,2,3]),
               ([card(2),card(2,1),card(3),card(3,1),card(3,2)],[0,1,2,3,4])]
        for cards,slots in cases:
            base=d.evaluate(d.GameState(0,cards),slots)['evaluation']
            grown=d.evaluate(d.GameState(0,cards,jockers=[trousers]),slots)['evaluation']
            self.assertEqual(grown['permanent_mult'],2)
            self.assertEqual(grown['expected_score']-base['expected_score'],
                             grown['chips']*8)  # current +6, then +2 from this hand

    def test_spare_trousers_pauses_when_live_mult_is_unreadable(self):
        from pairplay.observer import Unreadable, _spare_trousers_mult
        self.assertEqual(_spare_trousers_mult('Spare Trousers\nCurrently +12 Mult'),12)
        self.assertEqual(_spare_trousers_mult('Currently +0 Mult'),0)
        self.assertEqual(_spare_trousers_mult(
            'Spare Trousers\nThis Joker gains +2 Mult\n(Currentiy +0 Mult}'),0)
        self.assertEqual(_spare_trousers_mult(
            'Spare Trousers\n(Currently +9 Ruit)\n(Currently +0 Mul'),0)
        with self.assertRaisesRegex(Unreadable,'current Mult unreadable'):
            _spare_trousers_mult('Spare Trousers\nGains +2 Mult if hand contains Two Pair')
        with self.assertRaisesRegex(Unreadable,'current Mult OCR conflicts'):
            _spare_trousers_mult('Currently +0 Mult\nCurrently +9 Mult')

    def test_description_adapters_model_retriggers_and_probability_changes(self):
        chad=d.GameState(0,[card()],jockers=[joker('Hanging Chad','chad',count=1,money=0)])
        self.assertEqual(self.score(chad,[0]),38)
        lucky=d.GameState(300,[card(enchant='ENCHANT_LUCKY')],
                          jockers=[joker('Oops! All 6s','oops',count=1,money=0)],
                          lucky_money_denominator=15)
        evaluation=d.evaluate(lucky,[0])['evaluation']
        self.assertAlmostEqual(evaluation['win_probability'],0.4)
        self.assertAlmostEqual(evaluation['expected_score'],144)
        self.assertAlmostEqual(evaluation['expected_money'],40/15)

    def test_description_adapters_change_hand_classification_rules(self):
        four_fingers = joker('Four Fingers', 'four-fingers', count=1, money=0)
        four = d.GameState(0, [card(2), card(3), card(4), card(5)],
                           jockers=[four_fingers])
        result = d.evaluate(four, [0, 1, 2, 3])['evaluation']
        self.assertEqual(result['hand'], 'Straight Flush')
        self.assertEqual(result['scored_processings'], 4)

        # Four Fingers can identify a four-card straight inside a required
        # five-card play while preserving all five selected card positions.
        cards = [card(2), card(3, 1), card(4, 2), card(5, 3), card(9, 1)]
        five = d.GameState(0, cards, required_play_count=5,
                           jockers=[four_fingers])
        result = d.evaluate(five, list(range(5)))['evaluation']
        self.assertEqual(result['hand'], 'Straight')
        self.assertEqual(result['scored_processings'], 4)

        ranks = [card(2), card(4, 1), card(6, 2), card(8, 3), card(10, 1)]
        shortcut = joker('Shortcut', 'shortcut', count=1, money=0)
        result = d.evaluate(d.GameState(0, ranks, jockers=[shortcut]),
                            list(range(5)))['evaluation']
        self.assertEqual(result['hand'], 'Straight')
        self.assertEqual(d.evaluate(d.GameState(0, ranks), list(range(5)))
                         ['evaluation']['hand'], 'High Card')

        smeared = joker('Smeared Joker', 'smeared', count=1, money=0)
        red_suits = [card(2, 0), card(4, 2), card(6, 0), card(8, 2), card(10, 0)]
        result = d.evaluate(d.GameState(0, red_suits, jockers=[smeared]),
                            list(range(5)))['evaluation']
        self.assertEqual(result['hand'], 'Flush')
        self.assertEqual(d.evaluate(d.GameState(0, red_suits), list(range(5)))
                         ['evaluation']['hand'], 'High Card')

        smeared_lusty = d.GameState(
            0, [card(14, 2)],
            jockers=[smeared, joker('Lusty Joker', 'lusty', count=1, money=0)])
        self.assertEqual(self.score(smeared_lusty, [0]), 64)

    def test_pair_policy_does_not_sell_and_discard_has_separate_semantics(self):
        cards=[card(11),card(11,1),card(2,2),card(2,3),card(14),card(13,3)]
        deck=[card(11,2),card(2,1),card(3),card(4)]
        s=d.GameState(300,cards,discard=1,deck=deck,jockers=[d.Jocker('valuable',sell_value=999)])
        result=d.decide_blind(s)
        self.assertEqual(result['action']['type'],'DISCARD_CARDS')
        self.assertEqual([r['slot'] for r in result['action']['targets']],[4,5])
        self.assertAlmostEqual(result['discard_rank_completion_probability'],5/6)
        self.assertEqual(result['evaluation_scope'],'best_current_play_before_discard')
        self.assertEqual(d.decide_blind(replace(s,discard=0))['action']['type'],'PLAY_CARDS')
        self.assertEqual(d.decide_blind(replace(s,target_score=1))['action']['type'],'PLAY_CARDS')
        self.assertIsNone(d.decide_blind(replace(s,deck=[]))['discard_rank_completion_probability'])
        self.assertEqual(d.decide_blind(s,allow_discard=False)['action']['type'],'PLAY_CARDS')

    def test_photograph_follows_scoring_order_and_retriggers_first_face(self):
        js=[joker('Smiley Face','smiley',count=2,money=0),joker('Photograph','photo',count=2,money=0)]
        # The King is played as a filler, not scored: the first Queen gets x2.
        s=d.GameState(600,[card(13),card(12),card(12,1),card(8,2),card(6,3)],
                      jockers=js,required_play_count=5)
        self.assertEqual(self.score(s,list(range(5))),570) # 30 * ((2+5)*2+5)
        self.assertEqual(self.score(replace(s,jockers=js[::-1]),list(range(5))),420)
        s.cards_in_hand[1].seal='SEAL_RED'
        self.assertEqual(self.score(s,list(range(5))),1720) # 40 * (((2+5)*2+5)*2+5)
        s.cards_in_hand[1].debuffed=True
        self.assertEqual(self.score(s,list(range(5))),140) # debuffed first face cannot trigger
        s.cards_in_hand[1]=card(12,enchant='ENCHANT_LUCKY')
        self.assertAlmostEqual(self.score(s,list(range(5))),.8*570+.2*1770)
        self.assertAlmostEqual(d.evaluate(s,list(range(5)))['evaluation']['win_probability'],.2)

    def test_psychic_requires_five_selected_not_five_scoring_cards(self):
        cards=[card(14),card(2,1),card(4,2),card(6,3),card(9,1)]
        s=d.GameState(100,cards,required_play_count=5,
                      jockers=[joker('Half Joker','half',count=1,money=0)])
        result=d.decide_blind(s,fewest_cards=True,allow_discard=False)
        self.assertEqual(len(result['action']['targets']),5)
        self.assertEqual(result['evaluation']['scored_processings'],1)
        self.assertEqual(result['evaluation']['expected_score'],16)
        with self.assertRaises(d.Error):d.evaluate(s,[0])
        with self.assertRaises(d.Error):d.decide_blind(replace(s,cards_in_hand=cards[:4]))
        with self.assertRaises(d.Error):d.decide_blind(replace(s,required_play_count=6))
        # The non-scoring fillers leave held-card effects active only on cards
        # genuinely left in hand, so they must be chosen before evaluation.
        s=replace(s,cards_in_hand=cards+[card(3,2,enchant='ENCHANT_STEEL')],jockers=[])
        result=d.decide_blind(s,fewest_cards=True,allow_discard=False)
        self.assertEqual([r['slot'] for r in result['action']['targets']],list(range(5)))
        self.assertEqual(result['evaluation']['expected_score'],24)
        # A small discard is still legal; only the eventual play requires five.
        cards=[card(11),card(11,1),card(2,2),card(2,3),card(14),card(13,3)]
        result=d.decide_blind(d.GameState(1000,cards,discard=1,required_play_count=5,deck=[card(11,2),card(2,1),card(3),card(4)]))
        self.assertEqual(result['action']['type'],'DISCARD_CARDS')
        self.assertEqual(len(result['action']['targets']),2)
        self.assertEqual(len(result['evaluation']['play_slots']),5)

    def test_unmapped_consumable_and_joker_are_explicit(self):
        self.assertIsNone(item('Immolate','random'))
        with self.assertRaises(ValueError): joker('Perkeo','unmodeled',count=1,money=0)
        from pairplay.catalog import missing_sale_values
        self.assertEqual(missing_sale_values(['Egg'],{}),['Egg'])
        self.assertEqual(missing_sale_values(['Egg'],{'Egg':{'sell_value':0}}),[])
        self.assertEqual(missing_sale_values(['Egg'],{'Egg':{'sell_value':5}}),[])

    def test_tooltip_cannot_guess_hidden_card(self):
        with self.assertRaises(ValueError): card_tooltip('Red Deck')
        facts=card_tooltip('Ace of Clubs\nLucky Card\nRed Seal\nPolychrome\n+11 chips')
        self.assertEqual((facts['level'],facts['nipe'],facts['enchant'],facts['seal'],facts['edit']),
                         (14,1,'ENCHANT_LUCKY','SEAL_RED','EDIT_POLYCHROME'))
        facts=card_tooltip('2 of Hearts\nGold Seal')
        self.assertEqual(facts['enchant'],'ENCHANT_NONE')
        self.assertEqual(facts['seal'],'SEAL_GOLD')

    def test_tooltip_chip_evidence_and_modified_card_total(self):
        normal=card_tooltip('3 of Diamonds\n+3 chips',require_chips=True)
        self.assertEqual((normal['chips'],normal['displayed_chips'],normal['total_chips']),(3,3,3))
        bonus=card_tooltip('3 of Diamonds\nBonus Card\n+30 chips',require_chips=True)
        self.assertEqual((bonus['chips'],bonus['displayed_chips'],bonus['total_chips'],bonus['enchant']),
                         (3,30,33,'ENCHANT_BONUS'))
        foil=card_tooltip('3 of Diamonds\nFoil\n+50 chips',require_chips=True)
        self.assertEqual((foil['chips'],foil['displayed_chips'],foil['total_chips'],foil['edit']),
                         (3,50,53,'EDIT_FOIL'))
        with self.assertRaisesRegex(ValueError,'does not expose'):
            card_tooltip('3 of Diamonds',require_chips=True)
        with self.assertRaisesRegex(ValueError,'conflicting chip amounts'):
            card_tooltip('3 of Diamonds\n+3 chips\n+30 chips',require_chips=True)
        lucky=card_tooltip('9 of Clubs\n+3 chips\n1 in 5 chance for +20 Mult\n'
                           '1 in 15 chance to win $20\n+8 chips')
        self.assertEqual((lucky['level'],lucky['nipe'],lucky['chip_candidates'],
                          lucky['displayed_chips'],lucky['total_chips'],lucky['enchant']),
                         (9,1,[3,8],None,9,'ENCHANT_LUCKY'))

    def test_tooltip_rejects_conflicting_card_headers(self):
        with self.assertRaisesRegex(ValueError,'conflicting card header identities'):
            card_tooltip('3 of Clubs\n9 of Clubs\n+9 chips')
        with self.assertRaisesRegex(ValueError,'conflicting card header identities'):
            card_tooltip('Queen of Clubs\n9 of Clubs\n+9 chips')
        facts=card_tooltip('Ace of Spades\nfice of Spades\n+11 chips',require_chips=True)
        self.assertEqual((facts['level'],facts['nipe']),(14,3))

    def test_tooltip_chips_do_not_consume_currency_or_the_next_line(self):
        facts=card_tooltip('9 of Diamonds\n+9 chips\nwin $20 chips\n'
                           'to win 520\nchips\n+20 Mult', require_chips=True)
        self.assertEqual((facts['displayed_chips'],facts['chip_candidates']),(9,[9]))

    def test_stone_effect_description_preserves_red_seal_without_a_rank(self):
        facts=card_tooltip('+50 Chips\nno rank or suit\nRed Seal\nRetrigger this card 1 time',
                           require_chips=True)
        self.assertEqual((facts['enchant'],facts['seal'],facts['nipe'],facts['total_chips']),
                         ('ENCHANT_STONE','SEAL_RED',255,50))

    def test_unknown_card_is_not_automatically_treated_as_face_down(self):
        import numpy as np
        from pairplay.observer import Observer, Unreadable
        observer=Observer.__new__(Observer)
        observer.record=Mock()
        observer.window=Mock()
        counters=dict(hands_left=4,discards_left=3,money=9,round=6,
                      hand_count={'current':1},joker_count={'current':0},
                      consumable_count={'current':0},deck_count={'current':45})
        reading=dict(phase='play',play_layout_confirmed=True,counters=counters,
                     cards=[dict(visibility='unknown',box=[400,443,514,626])])
        observer.hud=Mock(return_value=(np.zeros((768,1366,3),np.uint8),reading))
        observer.hover=Mock(return_value='unresolved')
        observer.card_facts=Mock(side_effect=ValueError('Rank and effects unreadable'))
        with patch('pairplay.observer.label',return_value='Big Blind'):
            with self.assertRaisesRegex(Unreadable,'Rank and effects unreadable'):
                observer.observe()
        self.assertNotIn('card_unresolved',[call.args[0] for call in observer.record.event.call_args_list])
        self.assertEqual(observer.hover.call_count,2)

    def test_disputed_rank_cannot_override_contradictory_chip_evidence(self):
        from pairplay.observer import Observer
        observer=Observer.__new__(Observer)
        observer.last_hover_image=object();observer.record=Mock()
        visible=dict(visibility='face_up',rank='9',suit='S',ambiguous_identity=False)
        with patch('pairplay.observer.tooltip_has_modifiers',return_value=False), \
             patch('pairplay.observer.tooltip_chip_text',return_value='+9 chips'), \
             patch('pairplay.observer.tooltip_header_rank',return_value=None), \
             patch('pairplay.observer.tooltip_text',return_value='8 of Spades\n+9 chips'):
            with self.assertRaisesRegex(ValueError,'refusing to infer chips from a disputed rank'):
                observer.card_facts('8 of Spades',visible,2)

    def test_clubs_header_survives_the_missing_l_ocr_error(self):
        facts=card_tooltip('7 of Cubs\n+7 chips',require_chips=True)
        self.assertEqual((facts['level'],facts['nipe']),(7,1))

    def test_repeated_hover_chip_reads_can_resolve_one_header_conflict(self):
        raw=('3 of Clubs\n9 of Clubs\n3 of Clubs\n+9 chips\n'
             'Lucky Card\n+9 chips\n1 in 5 chance for +20 Mult')
        facts=card_tooltip(raw,require_chips=True)
        self.assertEqual((facts['level'],facts['nipe'],facts['total_chips'],
                          facts['identity_resolution']),(9,1,9,'repeated_chip_consistency'))

    def test_focused_mouse_rank_resolves_noisy_headers_and_chip_candidates(self):
        raw=('3 of Clubs\n9 of Clubs\n+3 chips\n+9 chips\n'
             'Lucky Card\n1 in 5 chance for +20 Mult')
        facts=card_tooltip(raw,require_chips=True,rank_hint=9)
        self.assertEqual((facts['level'],facts['nipe'],facts['displayed_chips'],
                          facts['identity_resolution']),(9,1,9,'focused_mouse_header'))
        with self.assertRaisesRegex(ValueError,'Focused mouse rank 8 conflicts'):
            card_tooltip(raw,require_chips=True,rank_hint=8)

    def test_lucky_effect_survives_misread_probability_digit(self):
        facts=card_tooltip('9 of Clubs\n+9 chips\ni in 5 chance for +20 Mult\n'
                           '1 in 15 chance to win $20',require_chips=True)
        self.assertEqual(facts['enchant'],'ENCHANT_LUCKY')

    def test_card_facts_stops_when_fast_and_detailed_hover_reads_disagree(self):
        from pairplay.observer import Observer
        observer=Observer.__new__(Observer)
        observer.last_hover_image=object()
        observer.record=Mock()
        visible={'visibility':'face_up','rank':'9','suit':'C','ambiguous_identity':False}
        with patch('pairplay.observer.tooltip_has_modifiers',return_value=False), \
             patch('pairplay.observer.tooltip_chip_text',return_value=''), \
             patch('pairplay.observer.tooltip_text',return_value='3 of Clubs\n+3 chips\n+3 chips'), \
             patch('pairplay.observer.tooltip_header_rank',return_value=None):
            with self.assertRaisesRegex(ValueError,'Fast and detailed mouse OCR disagree'):
                observer.card_facts('| 9of Clubs |',visible,4)

    def test_card_chip_total_uses_confirmed_rank_when_ocr_mangles_number(self):
        from pairplay.observer import Observer
        observer=Observer.__new__(Observer)
        observer.last_hover_image=object()
        observer.record=Mock()
        visible={'visibility':'face_up','rank':'A','suit':'C','ambiguous_identity':False}
        with patch('pairplay.observer.tooltip_has_modifiers',return_value=False), \
             patch('pairplay.observer.tooltip_chip_text',return_value=''):
            with patch('pairplay.observer.tooltip_text',return_value='Ace of Clubs\n*1i chips'):
                with patch('pairplay.observer.tooltip_header_rank',return_value=None):
                    _,facts=observer.card_facts('| Ace of Clubs |',visible,2)
        self.assertEqual((facts['level'],facts['total_chips'],facts['displayed_chips'],
                          facts['chip_source']),(14,11,None,
                          'rank_and_modifier_rules_after_ocr_conflict'))

    def test_hovered_identity_resolves_a_visual_conflict(self):
        visible={'visibility':'face_up','ambiguous_identity':False,'rank':'K','suit':'C'}
        facts=card_tooltip('Ring of Clubs\n+10 chips', visible)
        self.assertEqual((facts['level'],facts['nipe']),(13,1))
        facts=card_tooltip('Queen of Clubs\n+10 chips', visible)
        self.assertEqual((facts['level'],facts['nipe']),(12,1))
        with self.assertRaises(ValueError):
            card_tooltip('Ring of Clubs\n+10 chips',dict(visible,ambiguous_identity=True))
        facts=card_tooltip('_3 of Diamonds\n+3 chips',
                           dict(visible,rank='3',suit='D',ambiguous_identity=True))
        self.assertEqual((facts['level'],facts['nipe']),(3,2))

    def test_observed_resource_jokers_do_not_inject_unmodeled_income(self):
        from pairplay.catalog import OBSERVED_JOKERS, JOKERS
        self.assertTrue(set(OBSERVED_JOKERS) <= set(JOKERS))
        cards=[card(12,2),card(11,1),card(8,3),card(8),card(8,1)]
        # Test one resource Joker at a time so every state remains within the
        # game's five-Joker capacity. Ice Cream is deliberately covered by its
        # own test because its tooltip value is modeled as scoring Chips.
        neutral = {name for name in OBSERVED_JOKERS
                   if JOKERS[name]['pairplay']['jocker'].get('effect', 'JOCKER_NONE') == 'JOCKER_NONE'
                   and 'api_fields' not in JOKERS[name]['pairplay']}
        for name in sorted(neutral):
            with self.subTest(joker=name):
                js=[joker(name,name,count=2,money=0),
                    joker('Smiley Face','smiley',count=2,money=0)]
                s=d.GameState(450,cards,jockers=js,discard=5)
                self.assertEqual(self.score(s,[2,3,4]),162)
                self.assertEqual(self.score(s,[0]),90)  # (5+10) * (1+5)

    def test_ice_cream_uses_observed_chips_and_holographic_edition(self):
        from pairplay.observer import _ice_cream_chips, _joker_edition
        from pairplay.catalog import joker
        from PIL import Image
        import numpy as np
        from pairplay.vision import tooltip_chip_text
        image=np.zeros((768,1366,3),np.uint8)
        band=np.asarray(Image.open(ROOT/'view/tests/fixtures/hover_ice_cream.png').convert('RGB'))
        image[180:447]=band
        current=_ice_cream_chips(tooltip_chip_text(image)+'\n-5 Chips for every hand played\nHolographic\n+10 Mult')
        from pairplay.vision import tooltip_text
        edition=_joker_edition(tooltip_text(image)+ '\n'+tooltip_text(image,thorough=True))
        ice=joker('Ice Cream','ice-cream',count=1,money=0)
        ice.amount=current
        ice.edit=edition
        self.assertEqual(ice.amount,100)
        self.assertEqual(ice.edit,'EDIT_HOLOGRAPHIC')
        self.assertEqual(self.score(d.GameState(0,[card(7)],jockers=[ice]),[0]),1232)

    def test_executor_refuses_buy_sell_before_any_input(self):
        window=Mock(); executor=Executor(window,Mock(),Mock())
        for kind in ('SELL_JOKER','SELL_ITEM','BUY_CARD','REORDER_JOKERS'):
            with self.assertRaises(ValueError): executor.execute({},None,{'action':{'type':kind}})
        self.assertFalse(window.mock_calls)




class ExecutionRegressionTests(unittest.TestCase):
    def test_pre_action_raster_suit_flip_requires_matching_mouse_facts(self):
        import numpy as np
        from pairplay.observer import Unreadable
        facts=dict(level=7,nipe=1,enchant='ENCHANT_NONE',edit='EDIT_NONE',seal='SEAL_RED')
        counters=dict(target_chips=4000,round_score=0,hands_left=5,discards_left=4,money=5,
                      hand_count={'current':1},joker_count={'current':5},
                      consumable_count={'current':1},deck_count={'current':45},round=7)
        before=dict(counters=counters,cards=[dict(rank='7',suit='S',visibility='face_up',facts=facts)])
        current=dict(phase='play',play_layout_confirmed=True,counters=counters,
                     cards=[dict(rank='7',suit='C',visibility='face_up',box=[400,443,514,626])])
        for nipe in (1,3):
            window=Mock();observer=Mock();record=Mock()
            baseline=np.zeros((768,1366,3),np.uint8)
            observer.hud.return_value=(baseline,current)
            observer.card_facts.return_value=('7 of Clubs',dict(facts,nipe=nipe))
            executor=Executor(window,observer,record)
            if nipe == 1:
                self.assertIs(executor.assert_current(before),baseline)
            else:
                with self.assertRaisesRegex(Unreadable,'facts changed before execution'):
                    executor.assert_current(before)
            window.click.assert_not_called()
            observer.hover.assert_called_once()

    def test_selected_empress_use_button_is_distinguished_from_sell(self):
        import numpy as np
        from PIL import Image
        from pairplay.session import find_button
        strip=np.array(Image.open(ROOT/'view/tests/fixtures/hook_use_button.png'))
        im=np.zeros((768,1366,3),np.uint8);im[:200,980:1260]=strip
        point=find_button(im,('use','usar'),region=(1090,20,1210,220))
        self.assertIsNotNone(point)
        self.assertTrue(1100 < point[0] < 1165 and 105 < point[1] < 165)
        im[105:165,1098:1166]=0
        self.assertIsNone(find_button(im,('use','usar'),region=(1090,20,1210,220)))

    def test_hook_forced_discards_do_not_consume_a_discard_action(self):
        from pairplay.observer import blind_play_rules, _validate_hook_scoring, Unreadable
        rules=blind_play_rules('the hook')
        self.assertEqual((rules['forced_discard_count'],rules['forced_discard_uses_charge'],
                          rules['forced_discard_timing']),(2,False,'before_scoring'))
        _validate_hook_scoring([card(),card(2),card(3)],[])
        with self.assertRaisesRegex(Unreadable,'held-card effects'):
            _validate_hook_scoring([card(enchant='ENCHANT_STEEL')],[])
        with self.assertRaisesRegex(Unreadable,'held-card effects'):
            _validate_hook_scoring([card(13)], [joker('Baron','baron',count=1,money=0)])
        window=Mock();observer=Mock();record=Mock()
        observer.hud.return_value=(None,dict(phase='play',counters=dict(hands_left=4,discards_left=3)))
        executor=Executor(window,observer,record)
        executor.assert_current=Mock();executor.select=Mock()
        state=d.GameState(4000,[card(),card(2),card(3)],hands=5,discard=3)
        action=dict(action=dict(type='PLAY_CARDS',targets=[dict(slot=0,id=state.cards_in_hand[0].id)]))
        observed=dict(rules,counters=dict(hands_left=5,discards_left=3),
                      regions=dict(play_button=[400,600,500,650]))
        with patch('pairplay.session.time.sleep'):
            executor.execute(observed,state,action)
        result=record.outcome.call_args.args[0]
        self.assertTrue(result['verified'])
        self.assertEqual(result['forced_discard_rule']['observed_discard_charge_delta'],0)
        self.assertEqual(result['forced_discard_rule']['expected_cards'],2)
        window.click.assert_called_once_with(450,625,settle=.8)

    def test_terminal_labels_use_confirmed_identity_and_stone_modifiers(self):
        from pairplay.session import _card_label
        self.assertEqual(_card_label(dict(rank='7',suit='S',facts=dict(level=3,nipe=3))), '3S')
        self.assertEqual(_card_label(dict(rank=None,suit=None,
            facts=dict(level=2,nipe=255,enchant='ENCHANT_STONE',seal='SEAL_RED'))),
            'Stone (Red Seal)')

    def test_rank_suit_sort_controls_confirm_the_live_play_layout(self):
        import numpy as np
        from PIL import Image
        fixture=ROOT/'view/tests/fixtures/live_hud.png'
        image=np.asarray(Image.open(fixture).convert('RGB'))
        controls=sort_buttons(image)
        self.assertTrue(controls['rank'])
        self.assertTrue(controls['suit'])
        self.assertEqual(phase(image)[0],'play')

    def test_selection_excludes_the_raised_neighbour_edge(self):
        import numpy as np
        from PIL import Image
        fixture=ROOT/'view/tests/fixtures'
        row=json.loads((fixture/'live_selection.json').read_text())
        baseline=np.array(Image.open(fixture/'live_hud.png'))
        selected=np.array(Image.open(fixture/'live_selection.png'))
        window=Mock();window.size=(1366,768);window.point.side_effect=lambda x,y:(x,y)
        observer=Mock();observer.shot.return_value=selected
        executor=Executor(window,observer,Mock())
        executor.select({'cards':row['cards']},row['slots'],baseline)
        self.assertEqual(window.click.call_count,5)  # clear + four selected cards

    def test_scoring_animation_is_observed_without_repeating_the_play(self):
        window=Mock();window.point.side_effect=lambda x,y:(x,y)
        observer=Mock()
        observer.hud.side_effect=[(None,{'phase':'unknown'}),
                                  (None,{'phase':'round_end','counters':{'round_score':700}})]
        record=Mock();executor=Executor(window,observer,record)
        executor.assert_current=Mock();executor.select=Mock()
        state=d.GameState(300,[card(11)])
        action={'action':{'type':'PLAY_CARDS','targets':[{'slot':0,'id':state.cards_in_hand[0].id}]}}
        observation={'counters':{'hands_left':4},'regions':{'play_button':[400,600,500,650]}}
        with patch('pairplay.session.time.sleep'):
            result=executor.execute(observation,state,action)
        self.assertEqual(result['phase'],'round_end')
        self.assertEqual(observer.hud.call_count,2)
        window.click.assert_called_once_with(450,625,settle=.8)
        self.assertTrue(record.outcome.call_args.args[0]['verified'])

    def test_missed_action_click_retries_only_when_state_and_selection_are_unchanged(self):
        import numpy as np
        from PIL import Image
        fixture=ROOT/'view/tests/fixtures'
        selection=json.loads((fixture/'live_selection.json').read_text())
        baseline=np.array(Image.open(fixture/'live_hud.png').convert('RGB'))
        selected=np.array(Image.open(fixture/'live_selection.png').convert('RGB'))
        state=d.GameState(100,[card(14),card(13,3),card(3),card(4),
                               card(2),card(2,2),card(7),card(8)],hands=5)
        slots=selection['slots']
        counters=dict(target_chips=100,round_score=0,hands_left=5,discards_left=4,money=5,
                      hand_count={'current':8,'capacity':8},joker_count={'current':5,'capacity':5},
                      consumable_count={'current':0,'capacity':2},deck_count={'current':40,'capacity':54},round=1)
        after_same=dict(phase='play',counters=counters)
        after_play=dict(phase='play',counters=dict(counters,hands_left=4))
        window=Mock();window.size=(1366,768);window.point.side_effect=lambda x,y:(x,y)
        observer=Mock();observer.hud.side_effect=[*((selected,after_same) for _ in range(8)),
                                                   (selected,after_play)]
        record=Mock();executor=Executor(window,observer,record)
        executor.assert_current=Mock(return_value=baseline)
        executor.select=Mock(return_value=selected)
        observation=dict(counters=counters,cards=selection['cards'],regions={'play_button':[400,600,500,650]})
        action={'action':{'type':'PLAY_CARDS','targets':[
            {'slot':slot,'id':state.cards_in_hand[slot].id} for slot in slots]}}
        with patch('pairplay.session.time.sleep'),patch('pairplay.session.time.monotonic',return_value=0):
            result=executor.execute(observation,state,action)
        self.assertTrue(record.outcome.call_args.args[0]['verified'])
        self.assertEqual(window.click.call_count,2)
        self.assertIn('action_retry_no_state_change',
                      [call.args[0] for call in record.event.call_args_list])

    def test_consumable_uses_visible_slot_and_requires_a_use_button(self):
        from pairplay.observer import Unreadable
        state=d.GameState(27,[card()],items=[item('Deja Vu','red')])
        action={'action':{'type':'USE_CONSUMABLE','slot':0,'id':'red',
                         'targets':[{'slot':0,'id':state.cards_in_hand[0].id}]}}
        observation={'counters':{'consumable_count':{'current':2,'capacity':2}},
                     'item_slots':[1], 'consumables':[{'box':[10,20,30,40]}, {'box':[50,20,70,40]}]}
        for use_button in (None,(90,80)):
            window=Mock();observer=Mock();observer.levels={'HIGH_CARD':1}
            window.point.side_effect=lambda x,y:(x,y)
            observer.hud.return_value=(None,{'phase':'play','counters':{'consumable_count':{'current':1,'capacity':2}}})
            executor=Executor(window,observer,Mock())
            executor.assert_current=Mock();executor.select=Mock()
            with patch('pairplay.session.find_button',side_effect=[None,use_button]), patch('pairplay.session.time.sleep'):
                if use_button is None:
                    with self.assertRaises(Unreadable):executor.execute(observation,state,action)
                    self.assertEqual(window.click.call_count,2)  # select item, then cancel selection
                    observer.hud.assert_not_called()
                else:
                    executor.execute(observation,state,action)
                    self.assertEqual(window.click.call_count,2)
                    self.assertIsNone(observer.levels)
            self.assertEqual(window.click.call_args_list[0].args,(60,30))

    def test_already_selected_consumable_is_not_toggled_off(self):
        state=d.GameState(27,[card()],items=[item('Deja Vu','red')])
        action=dict(action=dict(type='USE_CONSUMABLE',slot=0,id='red',
                                targets=[dict(slot=0,id=state.cards_in_hand[0].id)]))
        observation=dict(counters=dict(consumable_count={'current':2}),item_slots=[0],
                         consumables=[dict(box=[50,20,70,40])])
        window=Mock();observer=Mock();record=Mock()
        observer.hud.return_value=(None,dict(phase='play',counters=dict(consumable_count={'current':1})))
        executor=Executor(window,observer,record)
        executor.assert_current=Mock();executor.select=Mock()
        with patch('pairplay.session.find_button',return_value=(90,80)),patch('pairplay.session.time.sleep'):
            executor.execute(observation,state,action)
        window.click.assert_called_once_with(90,80,settle=1)
        self.assertTrue(record.outcome.call_args.args[0]['verified'])

    def test_live_joker_tooltip_titles_and_ambiguous_names(self):
        import numpy as np
        from PIL import Image
        from pairplay.vision import tooltip_text, joker_title
        from pairplay.catalog import JOKERS
        root=ROOT/'view/tests/fixtures'
        for i,name in enumerate(('Riff-raff','Smiley Face','Drunkard','Egg'),1):
            raw=tooltip_text(np.array(Image.open(root/f'live_joker_tooltip_{i}.png')))
            self.assertEqual(joker_title(raw,JOKERS),name)
        with self.assertRaises(ValueError):joker_title('Egg\nDrunkard',JOKERS)
        with self.assertRaises(ValueError):joker_title('Some unknown Joker',JOKERS)

    def test_psychic_rejects_short_play_before_any_input(self):
        state=d.GameState(600,[card()],required_play_count=5)
        window=Mock();observer=Mock()
        decision={'action':{'type':'PLAY_CARDS','targets':[{'slot':0,'id':state.cards_in_hand[0].id}]}}
        with self.assertRaisesRegex(ValueError,'exactly 5'):
            Executor(window,observer,Mock()).execute({},state,decision)
        self.assertFalse(window.mock_calls)
        self.assertFalse(observer.mock_calls)
        # An observed rule cannot be dropped by a stale/manual native snapshot.
        with self.assertRaisesRegex(ValueError,'exactly 5'):
            Executor(window,observer,Mock()).execute({'required_play_count':5},replace(state,required_play_count=0),decision)
        self.assertFalse(window.mock_calls)

    def test_stale_hand_counter_prevents_clicking(self):
        from pairplay.observer import Unreadable
        observation={'counters':dict(target_chips=300,round_score=0,hands_left=4)}
        current={'phase':'play','play_layout_confirmed':True,
                 'counters':dict(target_chips=300,round_score=0,hands_left=3)}
        window=Mock();observer=Mock();observer.hud.return_value=(None,current)
        with self.assertRaises(Unreadable):
            Executor(window,observer,Mock()).assert_current(observation)
        window.click.assert_not_called()


if __name__=='__main__': unittest.main()
