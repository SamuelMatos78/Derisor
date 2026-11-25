"""Annotated regression images, plus rejection/geometry checks. No filename logic."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image
from view.reader import ScreenReader
from view.screen import read_screen

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT/'view/scenes/img'


class ScreenReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = ScreenReader()
        if not cls.reader.ocr.executable:
            raise RuntimeError('Regression OCR tests require tesseract with eng data')
        cls.normal = cls.reader.read(IMAGES/'game.png')
        cls.active = cls.reader.read(IMAGES/'in_game.png')

    def test_normal_score_resources(self):
        r = self.normal
        self.assertTrue(r['play_layout_confirmed'])
        self.assertEqual(r['chips_missing'], 300)
        for field, value in [('target_chips',300), ('round_score',0), ('hands_left',4), ('discards_left',4), ('money',4), ('ante',1), ('round',1)]:
            self.assertEqual(r['counters'][field], value, field)
        self.assertEqual(r['counters']['deck_count'], {'current':44,'capacity':52})
        self.assertEqual(r['jokers'], [])

    def test_normal_cards_order_and_suits(self):
        cards = self.normal['cards']
        self.assertEqual([c['rank']+c['suit'] for c in cards], ['KS','QH','JS','9H','9C','7D','5H','2D'])
        self.assertTrue(all(c['visibility']=='face_up' for c in cards))

    def test_active_score_resources(self):
        r = self.active
        self.assertTrue(r['play_layout_confirmed'])
        self.assertEqual(r['chips_missing'], 17758)
        for field, value in [('target_chips',22000), ('round_score',4242), ('hands_left',3), ('discards_left',3), ('money',3), ('ante',5), ('round',12)]:
            self.assertEqual(r['counters'][field], value, field)
        self.assertEqual(r['counters']['deck_count'], {'current':26,'capacity':52})

    def test_hidden_cards_never_guess_rank(self):
        cards = self.active['cards']
        self.assertEqual(len(cards), 9)
        self.assertEqual([c['position'] for c in cards if c['visibility']=='face_up'], [1,4])
        self.assertEqual([(c['rank'],c['suit']) for c in cards if c['visibility']=='face_up'], [('A','S'),('3','S')])
        hidden = [c for c in cards if c['visibility']=='face_down']
        self.assertEqual(len(hidden), 7)
        self.assertTrue(all(c['rank'] is None and c['suit'] is None for c in hidden))

    def test_joker_identity_and_negative_not_just_blue(self):
        jokers = self.active['jokers']
        self.assertEqual([j['name'] for j in jokers], ['Joker','Blue Joker','Castle','Dusk','Hologram','Rocket'])
        self.assertEqual([j['edition'] for j in jokers], ['normal','negative','normal','normal','normal','normal'])
        self.assertGreater(jokers[1]['score'], .7)
        # Near-identical source art is surfaced instead of claiming certainty.
        self.assertEqual(jokers[0]['status'], 'ambiguous')
        self.assertIn('Glass Joker', [v['name'] for v in jokers[0]['alternatives']])

    def test_no_filename_dependency_and_coordinate_mapping(self):
        with Image.open(IMAGES/'in_game.png') as image:
            rgb = np.asarray(image.convert('RGB'))
        # Integer upscale, bordered screenshot, explicit viewport. Compare matcher
        # at normalized pixels while checking returned coordinates in the source.
        scaled = np.repeat(np.repeat(rgb, 2, axis=0), 2, axis=1)
        framed = np.pad(scaled, ((20,20),(30,30),(0,0)))
        r = read_screen(framed, reader=self.reader, viewport=(30,20,2732,1536))
        self.assertEqual(r['chips_missing'], self.active['chips_missing'])
        self.assertEqual([j['name'] for j in r['jokers']], [j['name'] for j in self.active['jokers']])
        expected = [30+2*365,20+2*20,30+2*980,20+2*200]
        self.assertEqual(r['regions']['jokers'], expected)
        self.assertEqual(r['cards'][0]['box'], [30+2*self.active['cards'][0]['box'][0],20+2*443,30+2*self.active['cards'][0]['box'][2],20+2*626])

    def test_bad_viewport_rejected(self):
        with self.assertRaises(ValueError):
            self.reader.read(np.zeros((500,500,3),np.uint8))
        with self.assertRaises(ValueError):
            self.reader.read(np.zeros((768,1366,3),np.uint8), (-1,0,1366,768))

    def test_blank_has_no_cards_jokers_or_score(self):
        r = self.reader.read(np.zeros((768,1366,3),np.uint8))
        self.assertFalse(r['play_layout_confirmed'])
        self.assertIsNone(r['chips_missing'])
        self.assertEqual(r['cards'], [])
        self.assertEqual(r['jokers'], [])

    def test_missing_ocr_reports_unknown(self):
        with patch.object(self.reader.ocr, 'executable', None):
            r = self.reader.read(IMAGES/'game.png')
        self.assertIsNone(r['chips_missing'])
        self.assertIsNone(r['counters']['hand_count'])
        self.assertFalse(r['play_layout_confirmed'])
        self.assertTrue(any('OCR unavailable' in w for w in r['warnings']))

    def test_unmatched_jokers_not_fabricated(self):
        with Image.open(IMAGES/'in_game.png') as image:
            rgb = np.array(image.convert('RGB'))
        rgb[20:200,365:980] = 0
        matches = self.reader.jokers.read(rgb, self.reader.layout['regions']['jokers'])
        self.assertEqual(matches, [])

    def test_structured_output_is_json_serializable(self):
        json.dumps(self.active, allow_nan=False)
        for item in self.active['cards']+self.active['jokers']:
            x,y,x2,y2 = item['box']
            self.assertTrue(0 <= x < x2 <= 1366 and 0 <= y < y2 <= 768)


if __name__ == '__main__':
    unittest.main()
