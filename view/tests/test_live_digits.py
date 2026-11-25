"""Regression against real CRT-enabled captures which generic OCR misread."""
import json
from pathlib import Path
import unittest
from PIL import Image
import numpy as np
from view.reader import NumericOCR
from view.digits import glyph_number

HERE=Path(__file__).resolve().parent


class LiveDigitTests(unittest.TestCase):
    def test_round_score_keeps_the_middle_digit_beside_the_chip_icon(self):
        im=np.array(Image.open(HERE/'fixtures/hook_score_462.png'))
        result=NumericOCR().read(im,'round_score')
        self.assertEqual(result['value'],462)
        self.assertEqual(result['method'],'font_shapes')

    def test_red_boss_frame_cannot_turn_four_discards_into_seven(self):
        im=np.array(Image.open(HERE/'fixtures/hook_discards_four.png'))
        result=NumericOCR().read(im,'discards_left')
        self.assertEqual(result['value'],4)
        self.assertEqual(result['method'],'font_shapes')

    def test_one_unconfirmed_counter_read_stays_unknown(self):
        from unittest.mock import patch, Mock
        outputs=[Mock(stdout=value) for value in (b'7',b'',b'',b'')]
        with patch('view.reader.subprocess.run',side_effect=outputs):
            result=NumericOCR().read(np.zeros((43,46,3),np.uint8),'discards_left')
        self.assertIsNone(result['value'])
        self.assertEqual(result['status'],'single_reading')

    def test_actual_hud(self):
        im=np.array(Image.open(HERE/'fixtures/live_hud.png'))
        regions=json.loads((HERE.parent/'layout.json').read_text())['regions']
        expected={'target_chips':300,'hands_left':4,'discards_left':4,'money':4,'round':1,
                  'hand_count':{'current':8,'capacity':8},
                  'deck_count':{'current':44,'capacity':52}}
        ocr=NumericOCR()
        for field,value in expected.items():
            x,y,x2,y2=regions[field]
            result=ocr.read(im[y:y2,x:x2],field)
            self.assertEqual(result['value'],value,field)
            self.assertEqual(result['method'],'font_shapes',field)

    def test_target_excludes_reward_text(self):
        im=np.array(Image.open(HERE/'fixtures/live_target.png'))
        result=NumericOCR().read(im,'target_chips')
        self.assertEqual(result['value'],300)
        self.assertEqual(result['method'],'font_shapes')

    def test_joker_count_excludes_the_animated_card_edge(self):
        im=np.array(Image.open(HERE/'fixtures/live_joker_count.png'))
        result=NumericOCR().read(im,'joker_count')
        self.assertEqual(result['value'],{'current':4,'capacity':5})
        self.assertEqual(result['method'],'font_shapes')

    def test_actual_remaining_histogram(self):
        im=np.array(Image.open(HERE/'fixtures/live_remaining.png'))
        expected=[3,3,4,2,4,4,4,4,3,4,3,4,2]
        counts=[]
        for i in range(13):
            y=round(150+i*32.6)
            counts.append(glyph_number(im[y:y+28,379:408]))
        self.assertEqual(counts,expected)
        self.assertEqual(sum(counts),44)

    def test_actual_reward_screen_keeps_the_observed_score(self):
        from unittest.mock import Mock
        from pairplay.observer import Observer
        for name,score in [('live_round_end.png',700),('live_jokers_round_end.png',1176)]:
            im=np.array(Image.open(HERE/'fixtures'/name))
            observer=Observer(Mock(),Mock())
            observer.shot=Mock(return_value=im)
            _, result=observer.hud()
            self.assertEqual(result['phase'],'round_end',name)
            self.assertEqual(result['counters']['round_score'],score,name)

    def test_reward_probe_does_not_hide_a_live_hand(self):
        from pairplay.vision import phase
        im=np.array(Image.open(HERE/'fixtures/live_hud.png'))
        self.assertEqual(phase(im)[0],'play')

    def test_blank_region_stays_unknown(self):
        self.assertIsNone(glyph_number(np.zeros((32,32,3),np.uint8)))
        self.assertIsNone(glyph_number(np.full((32,32,3),255,np.uint8)))


if __name__=='__main__': unittest.main()
