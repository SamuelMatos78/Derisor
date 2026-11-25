"""Integration of supplied sprites, names and normal/negative colour matching.

These are synthetic sprite-placement tests, not live consumable-use evidence.
"""
from pathlib import Path
import unittest
import cv2
import numpy as np
from view.matching import ConsumableMatcher, sprite_rgb, negative_rgb
from pairplay.catalog import item

ROOT=Path(__file__).resolve().parents[2]/'human_data/consumables'


class ConsumableSpriteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matcher=ConsumableMatcher(ROOT)

    def test_three_categories_and_negative_edition(self):
        for category,name,edition in [('tarot','The_Magician','normal'),
                                      ('spectral','Deja_Vu','normal'),
                                      ('planet','Mercury','normal'),
                                      ('spectral','Black_Hole','negative')]:
            image=np.full((768,1366,3),[30,70,60],dtype=np.uint8)
            sprite=sprite_rgb(ROOT/(category+'_img')/(name+'.png'))
            if edition=='negative': sprite=negative_rgb(sprite)
            image[40:190,1010:1122]=cv2.resize(sprite,(112,150))
            matches=self.matcher.read(image,[987,30,1265,196])
            self.assertEqual(len(matches),1)
            match=matches[0]
            self.assertEqual((match['name'],match['category'],match['edition'],match['status']),
                             (name.replace('_',' '),category,edition,'matched'))
            self.assertIsNotNone(item(match['name'],'observed-item'))


if __name__=='__main__': unittest.main()
