"""Real hover regressions from the 2026-10-20 live debug run; no game input."""
from pathlib import Path
import unittest
from unittest.mock import Mock
import numpy as np
from PIL import Image
from pairplay.vision import (tooltip_text, tooltip_header_rank, tooltip_mult_text,
                            tooltip_has_modifiers, tooltip_has_side_panel, tooltip_chip_text)
from pairplay.observer import Observer, _spare_trousers_mult, _ice_cream_chips, _joker_edition

FIXTURES = Path(__file__).with_name('fixtures')


def frame(name):
    # Fixtures preserve the original 180:447 tooltip band at its screen origin.
    im = np.zeros((768, 1366, 3), np.uint8)
    im[180:447] = np.asarray(Image.open(FIXTURES/name).convert('RGB'))
    return im


class HoverReadingTests(unittest.TestCase):
    def test_blue_chip_glyphs_recover_an_unreadable_plain_stat_line(self):
        im = frame('hover_nine_spades.png')
        self.assertEqual(tooltip_chip_text(im), '+9 chips')
        observer = Observer.__new__(Observer)
        observer.last_hover_image, observer.record = im, Mock()
        _, facts = observer.card_facts('9 of Spades\nEs',
            dict(rank='9', suit='S', visibility='face_up', ambiguous_identity=False), 2)
        self.assertEqual((facts['level'], facts['nipe'], facts['displayed_chips']), (9, 3, 9))

    def test_red_seal_is_read_even_when_rank_and_chips_are_clear(self):
        im = frame('hover_red_seal.png')
        self.assertTrue(tooltip_has_modifiers(im))
        observer = Observer.__new__(Observer)
        observer.last_hover_image, observer.record = im, Mock()
        _, facts = observer.card_facts('5 of Hearts\n+5 chips',
            dict(rank='5', suit='H', visibility='face_up', ambiguous_identity=False), 4)
        self.assertEqual((facts['level'], facts['nipe'], facts['seal']),
                         (5, 0, 'SEAL_RED'))

    def test_lucky_badge_and_chips_survive_the_ocr_fallback(self):
        im = frame('hover_lucky.png')
        observer = Observer.__new__(Observer)
        observer.last_hover_image, observer.record = im, Mock()
        _, facts = observer.card_facts(tooltip_text(im),
            dict(rank='9', suit='D', visibility='face_up', ambiguous_identity=False), 3)
        self.assertEqual((facts['level'], facts['nipe'], facts['total_chips'], facts['enchant']),
                         (9, 2, 9, 'ENCHANT_LUCKY'))

    def test_current_mult_has_its_own_complete_line(self):
        raw = tooltip_mult_text(frame('hover_spare_trousers.png'), current=True)
        self.assertEqual(_spare_trousers_mult(raw), 0)

    def test_ice_cream_current_chips_ignore_decay_text_and_holographic_mult(self):
        im = frame('hover_ice_cream.png')
        focused = tooltip_chip_text(im)
        self.assertEqual(focused, '+100 chips')
        self.assertEqual(_ice_cream_chips(
            focused+'\n-5 Chips for every hand played\nHolographic\n+10 Mult'), 100)
        self.assertTrue(tooltip_has_side_panel(im))
        self.assertFalse(tooltip_has_side_panel(frame('hover_spare_trousers.png')))
        self.assertEqual(_joker_edition(tooltip_text(im, thorough=True)), 'EDIT_HOLOGRAPHIC')

    def test_stone_with_red_seal_does_not_need_a_rank_title(self):
        im = frame('hover_stone_red_seal.png')
        observer = Observer.__new__(Observer)
        observer.last_hover_image, observer.record = im, Mock()
        _, facts = observer.card_facts(tooltip_text(im),
            dict(rank=None, suit=None, visibility='unknown'), 4)
        self.assertEqual((facts['enchant'], facts['seal'], facts['total_chips']),
                         ('ENCHANT_STONE', 'SEAL_RED', 50))

    def test_focused_header_resolves_three_seven_confusion(self):
        im = frame('hover_three_spades.png')
        self.assertFalse(tooltip_has_modifiers(im))
        rank = tooltip_header_rank(im)
        self.assertEqual(rank, 3)
        from pairplay.vision import card_tooltip
        facts = card_tooltip('3 of Spades\n7 of Spades\n+3 chips',
                             require_chips=True, rank_hint=rank)
        self.assertEqual((facts['level'], facts['nipe']), (3, 3))
