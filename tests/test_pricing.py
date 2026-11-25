"""Price controls are independent of the native scoring and shop policy."""
from copy import deepcopy
import ctypes as C
import ctypes.util
from pathlib import Path
import re
import unittest
import zipfile

from Buyer.model import normalize, JOKERS
from Buyer.pricing import context, cost, editions, price_table, RULES
from Buyer.purchase import analyze_shop
from tests import test_shopping as shopping_tests


class PriceControls(unittest.TestCase):
    def test_exact_discount_rounding_and_overrides(self):
        m = {'discount_percent': 0, 'inflation': 0}
        self.assertEqual(cost(3, m, kind='Planet'), 3)
        m['discount_percent'] = 25
        self.assertEqual(cost(3, m, kind='Planet'), 2)
        m['discount_percent'] = 50
        self.assertEqual(cost(3, m, kind='Planet'), 1)
        self.assertEqual(cost(3, m, kind='Planet', astronomer=True), 0)
        self.assertEqual(cost(8, m, kind='Joker', edition='negative', rental=True), 1)
        self.assertEqual(cost(8, m, kind='Joker', edition='negative', rental=True, coupon=True), 0)
        m['discount_percent'] = 100
        self.assertEqual(cost(3, m, kind='Planet'), 1)

    def test_edition_mass_is_disjoint_and_normalized(self):
        expected = {'negative': .003, 'polychrome': .003, 'holo': .014, 'foil': .02, 'base': .96}
        for rate in (0, .01, 1, 2, 4, 1000):
            weights = editions(rate)
            self.assertAlmostEqual(sum(weights.values()), 1)
            self.assertTrue(all(0 <= p <= 1 for p in weights.values()))
        for edition, probability in expected.items():
            self.assertAlmostEqual(editions(1)[edition], probability)

    def test_table_uses_category_probabilities_and_distinct_prices(self):
        s = shopping_tests.SurplusShoppingTests().shop()
        config = normalize(s)
        distribution = {'individual': {'Joker': .5, 'Pluto': .5}}
        table = price_table(config, distribution)
        self.assertEqual(table['covered_slot_mass'], 1)
        # Joker: 2 + .02*2 + .014*3 + .003*5 + .003*5 = 2.112.
        self.assertAlmostEqual(table['categories']['Joker']['conditional_mean_price'], 2.112)
        self.assertAlmostEqual(table['mean_price_conditional_on_covered_items'], 2.556)
        row = next(r for r in table['items'] if r['name'] == 'Joker')
        self.assertEqual(row['edition_prices'], {'base': 2, 'foil': 4, 'holo': 5, 'polychrome': 7, 'negative': 7})

    def test_observed_context_overrides_reference_and_malformed_data_reject(self):
        s = shopping_tests.SurplusShoppingTests().shop()
        s['state']['vouchers'] = [{'id': 'v_liquidation'}, {'id': 'v_glow_up'}]
        self.assertEqual(context(normalize(s))['discount_percent'], 50)
        p = {'schema_version': 1, 'discount_percent': 25, 'inflation': 2, 'edition_rate': 1}
        s['state']['shop_analysis']['pricing'] = p
        self.assertEqual(context(normalize(s))['discount_percent'], 25)
        self.assertEqual(context(normalize(s))['assumptions'], [])
        for key, value in (('discount_percent', 101), ('inflation', -1), ('edition_rate', None)):
            bad = deepcopy(s)
            bad['state']['shop_analysis']['pricing'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                context(normalize(bad))

    def test_reroll_pays_the_discounted_target_and_reports_its_price(self):
        s = shopping_tests.SurplusShoppingTests().shop()
        s['state']['shop_analysis']['pricing'] = {'schema_version': 1, 'discount_percent': 50, 'inflation': 0, 'edition_rate': 1}
        before = deepcopy(s)
        report = analyze_shop(s)
        r = report['reroll']
        self.assertTrue(r['recommended'])
        self.assertEqual(r['mean_purchase_price'], 1)
        self.assertEqual(r['selected_items_expected_count']['Pluto'], 2)
        self.assertEqual(r['expected_total_spend'], 7)
        self.assertEqual(s, before)

    def test_known_prices_have_no_artificial_reserve_gate(self):
        s=shopping_tests.SurplusShoppingTests().shop(ante=1)
        r=analyze_shop(s)['reroll']
        self.assertTrue(r['recommended'])
        self.assertEqual(r['mandatory_interest_reserve'],0)
        self.assertEqual(r['mean_purchase_price'],3)
        self.assertNotIn('budget_allows_reroll',r)


GAME = Path.home()/'.local/share/Steam/steamapps/common/Balatro/Balatro.exe'
LUA = ctypes.util.find_library('luajit-5.1')


@unittest.skipUnless(LUA and GAME.is_file(), 'installed vanilla game and LuaJIT unavailable')
class InstalledPriceFormulaControl(unittest.TestCase):
    def test_all_joker_catalog_base_prices_match_installed_game(self):
        with zipfile.ZipFile(GAME) as z:
            text = z.read('game.lua').decode()
        found = {}
        for line in text.splitlines():
            if re.match(r'\s*j_\w+\s*=', line):
                name = re.search(r'''name\s*=\s*(['"])(.*?)\1''', line)
                price = re.search(r'\bcost\s*=\s*(\d+)', line)
                if name and price:
                    key = RULES['catalog_name_aliases'].get(name[2], name[2])
                    found[key] = int(price[1])
        self.assertEqual(len(JOKERS), 150)
        self.assertEqual({name: row['cost'] for name, row in JOKERS.items()}, found)
        consumables = 0
        for line in text.splitlines():
            if re.match(r'\s*c_\w+\s*=', line):
                kind = re.search(r'''\bset\s*=\s*(['"])(.*?)\1''', line)
                price = re.search(r'\bcost\s*=\s*(\d+)', line)
                if kind and price and kind[2] in ('Tarot', 'Planet', 'Spectral'):
                    self.assertEqual(int(price[1]), RULES['category_base_cost'][kind[2]])
                    consumables += 1
        self.assertEqual(consumables, 52)

    def test_price_table_matches_actual_installed_set_cost(self):
        with zipfile.ZipFile(GAME) as z:
            text = z.read('card.lua').decode()
        start = text.index('function Card:set_cost()')
        end = text.index('\nfunction ', start+1)
        source = text[start:end]
        checks = []
        for discount in (0, 25, 50, 100):
            for inflation in (0, 2):
                for base in (1, 2, 3, 8):
                    for edition in ('base', 'foil', 'holo', 'polychrome', 'negative'):
                        for kind, astro, rental, coupon in (('Joker', False, False, False), ('Planet', True, False, False), ('Joker', False, True, True)):
                            m = {'discount_percent': discount, 'inflation': inflation}
                            expected = cost(base, m, kind=kind, edition=edition, astronomer=astro, rental=rental, coupon=coupon)
                            ed = '{}' if edition == 'base' else '{'+edition+'=true}'
                            checks.append(f"G.GAME.discount_percent={discount};G.GAME.inflation={inflation};astro={str(astro).lower()};"
                                f"local c=setmetatable({{base_cost={base},edition={ed},ability={{set='{kind}',rental={str(rental).lower()},couponed={str(coupon).lower()}}},area=G.shop_jokers}},{{__index=Card}});"
                                f"c:set_cost();assert(c.cost=={expected},'native price mismatch')")
        program = ("Card={};G={GAME={modifiers={}},SETTINGS={tutorial_complete=true},shop_jokers={}};"
            "function find_joker(_) return astro and {true} or {} end\n"+source+'\n'+'\n'.join('do '+c+' end' for c in checks)).encode()
        lib = C.CDLL(LUA)
        lib.luaL_newstate.restype = C.c_void_p
        lib.luaL_openlibs.argtypes = [C.c_void_p]
        lib.luaL_loadstring.argtypes = [C.c_void_p, C.c_char_p]
        lib.lua_pcall.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int]
        lib.lua_tolstring.argtypes = [C.c_void_p, C.c_int, C.c_void_p]
        lib.lua_tolstring.restype = C.c_char_p
        lib.lua_close.argtypes = [C.c_void_p]
        state = lib.luaL_newstate()
        try:
            lib.luaL_openlibs(state)
            code = lib.luaL_loadstring(state, program)
            if code == 0:
                code = lib.lua_pcall(state, 0, 0, 0)
            if code:
                self.fail(lib.lua_tolstring(state, -1, None).decode())
        finally:
            lib.lua_close(state)


if __name__ == '__main__':
    unittest.main()
