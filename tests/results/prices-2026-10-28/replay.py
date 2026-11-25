"""Reproduce prices and reserve gates without sending game actions."""
from copy import deepcopy
from pathlib import Path
import json
import sys
import time

engine = Path(sys.argv[1])
destination = Path(sys.argv[2])
sys.path.insert(0, str(engine))
from Buyer.purchase import analyze_shop
from tests.test_shopping import SurplusShoppingTests

destination.mkdir(parents=True, exist_ok=True)
cases = []
for label, ante, discount, astro in [('early-80', 1, 0, False), ('late-80', 7, 0, False),
                                    ('late-25pct', 7, 25, False), ('late-50pct', 7, 50, False),
                                    ('late-astronomer', 7, 0, True)]:
    snapshot = SurplusShoppingTests().shop(ante=ante)
    snapshot['state']['shop_analysis']['pricing'] = {'schema_version': 1,
        'discount_percent': discount, 'inflation': 0, 'edition_rate': 1}
    if astro:
        snapshot['state']['jokers'] = [{'id': 'astronomer', 'name': 'Astronomer'}]
    cases.append((label, snapshot, 'controlled scenario; not live offers'))
snapshot = json.loads((engine/'tests/fixtures/surplus-shop-api.json').read_text())
cases.append(('archived-81', snapshot, 'unaltered public archived shop; old Bridge price assumptions reported'))
records = []
for label, snapshot, scope in cases:
    (destination/(label+'-input.json')).write_text(json.dumps(snapshot, ensure_ascii=False, indent=2)+'\n')
    before = deepcopy(snapshot)
    start = time.perf_counter()
    report = analyze_shop(snapshot)
    elapsed = time.perf_counter()-start
    assert snapshot == before
    (destination/(label+'-report.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    reroll = report['reroll']
    records.append({'case': label, 'scope': scope, 'seconds': elapsed, 'status': report['status'],
        'recommended_purchase': report.get('recommended'),
        'reroll': {k: reroll.get(k) for k in ('recommended','reason','cost','reserve','remaining_shop_opportunities',
            'minimum_cash_for_budget','budget_remaining','budget_allows_reroll','net_benefit_before_budget',
            'mean_useful_item_cost','probability_useful_first_slot','expected_one_reroll_spend')},
        'pricing': {k: report['pricing'].get(k) for k in ('modifiers','categories', 'covered_slot_mass',
            'mean_price_conditional_on_covered_items','scope')}})
(destination/'summary.json').write_text(json.dumps(records, ensure_ascii=False, indent=2)+'\n')
print(json.dumps(records, ensure_ascii=False, indent=2))
