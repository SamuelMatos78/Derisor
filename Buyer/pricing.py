"""Public purchase-price translation; no scoring or dollars-to-score weights."""
from math import floor, isfinite
import json

from .model import ROOT, JOKERS, CONSUMABLES

RULES = json.loads((ROOT / 'human_data/buyer/prices.json').read_text())


def _number(value, label, *, maximum=None):
    if type(value) not in (int, float) or not isfinite(value) or value < 0 or (maximum is not None and value > maximum):
        raise ValueError('Invalid public pricing ' + label)
    return value


def context(config):
    """Prefer API modifiers; old Bridges use an explicitly labelled vanilla model."""
    raw, analysis = config['raw'], config['analysis']
    given = raw.get('pricing', analysis.get('pricing'))
    if given is not None:
        if not isinstance(given, dict) or given.get('schema_version') != 1:
            raise ValueError('Invalid public pricing schema')
        discount = _number(given.get('discount_percent'), 'discount_percent', maximum=100)
        inflation = _number(given.get('inflation'), 'inflation')
        rate = _number(given.get('edition_rate'), 'edition_rate')
        return {'discount_percent': discount, 'inflation': inflation, 'edition_rate': rate,
                'source': 'observed API pricing modifiers', 'assumptions': []}
    if config['economy'].get('inflation'):
        raise ValueError('Direct inflation amount is unavailable in this Bridge')
    vouchers = raw.get('vouchers', [])
    ids = {v.get('id') for v in vouchers if isinstance(v, dict)}
    return {'discount_percent': max([0] + [v for k, v in RULES['discount_vouchers'].items() if k in ids]),
            'edition_rate': max([1] + [v for k, v in RULES['edition_vouchers'].items() if k in ids]),
            'inflation': 0, 'source': 'vanilla reference derived from public vouchers',
            'assumptions': ['No unreported price modifiers; old Bridge does not publish direct pricing.']}


def cost(base, modifiers, *, kind, edition='base', rental=False, coupon=False, astronomer=False):
    base = _number(base, 'base cost')
    discount = _number(modifiers['discount_percent'], 'discount_percent', maximum=100)
    inflation = _number(modifiers['inflation'], 'inflation')
    if edition not in RULES['edition_extra_cost']:
        raise ValueError('Unknown price edition')
    value = max(RULES['minimum_purchase_cost'], floor((base + inflation + RULES['edition_extra_cost'][edition] + .5) * (100-discount)/100))
    if kind == 'Planet' and astronomer:
        value = 0
    if rental:
        value = RULES['rental_purchase_cost']
    if coupon:
        value = RULES['coupon_purchase_cost']
    return value


def base_cost(name, kind):
    if kind == 'Joker':
        value = JOKERS.get(name, {}).get('cost')
        if value is None:
            raise ValueError('Missing public Joker base cost: ' + str(name))
        return value
    if kind not in RULES['category_base_cost']:
        raise ValueError('No ordinary shop base price for ' + str(kind))
    return RULES['category_base_cost'][kind]


def ordinary_cost(config, name, kind):
    astro = any(r.get('name') == 'Astronomer' and not r.get('debuffed') for r in config['jokers'])
    return cost(base_cost(name, kind), context(config), kind=kind, astronomer=astro)


def editions(rate):
    """Disjoint threshold intervals of ordinary poll_edition; never call its RNG."""
    _number(rate, 'edition_rate')
    thresholds = RULES['edition_thresholds']
    previous, result = 0.0, {}
    for name in ('negative', 'polychrome', 'holo', 'foil'):
        boundary = min(1, max(0, thresholds[name] * (1 if name == 'negative' else rate)))
        result[name] = max(0, boundary-previous)
        previous = max(previous, boundary)
    result['base'] = 1-previous
    return result


def price_table(config, distribution):
    """Per-item variations and probability-weighted ordinary FIRST-slot prices.

    Edition-adjusted Joker means exclude rentals/coupons/tags. These rows
    explain marginal prices; the joint market forecast values supported purchases.
    """
    modifiers = context(config)
    astro = any(r.get('name') == 'Astronomer' and not r.get('debuffed') for r in config['jokers'])
    catalog = {**JOKERS, **CONSUMABLES}
    rows, omitted, categories = [], [], {}
    mass = expected = 0.0
    for name, probability in sorted(distribution.get('individual', {}).items()):
        if probability <= 0:
            continue
        entry = catalog.get(name, {})
        kind = 'Joker' if name in JOKERS else entry.get('type')
        try:
            base = base_cost(name, kind)
        except ValueError:
            omitted.append(name)
            continue
        variants = {ed: cost(base, modifiers, kind=kind, edition=ed, astronomer=astro)
                    for ed in RULES['edition_extra_cost']}
        weights = editions(modifiers['edition_rate']) if kind == 'Joker' else {'base': 1}
        mean = sum(p*variants[ed] for ed, p in weights.items())
        row = {'name': name, 'kind': kind, 'probability_per_slot': probability,
               'base_cost': base, 'ordinary_price': variants['base'], 'edition_prices': variants,
               'edition_probabilities': weights, 'mean_ordinary_price': mean}
        rows.append(row)
        group = categories.setdefault(kind, {'mass': 0.0, 'weighted_price': 0.0})
        group['mass'] += probability
        group['weighted_price'] += probability*mean
        mass += probability
        expected += probability*mean
    card_mass=distribution.get('category',{}).get('Playing Card',0)
    if card_mass:
        # Only Illusion adds editions to ordinary playing-card shop offers.
        from .market import DATA
        rules=DATA['playing_cards'];owned={r.get('id') for r in config['raw'].get('vouchers',[])}
        weights={'base':1.0}
        if 'v_illusion' in owned:
            weights={'base':1-rules['illusion_edition_probability'],
                     **{ed:p*rules['illusion_edition_probability'] for ed,p in rules['illusion_edition_weights'].items()}}
        variants={ed:cost(1,modifiers,kind='Playing Card',edition=ed) for ed in RULES['edition_extra_cost']}
        average=sum(p*variants[ed] for ed,p in weights.items())
        rows.append({'name':'Playing Card','kind':'Playing Card','probability_per_slot':card_mass,
                     'base_cost':1,'edition_prices':variants,'edition_probabilities':weights,'mean_ordinary_price':average})
        categories['Playing Card']={'mass':card_mass,'weighted_price':card_mass*average}
        mass+=card_mass;expected+=card_mass*average
    for group in categories.values():
        group['conditional_mean_price'] = group.pop('weighted_price') / group['mass']
    return {'modifiers': modifiers, 'items': rows, 'categories': categories,
            'covered_slot_mass': mass, 'mean_price_conditional_on_covered_items': expected/mass if mass else None,
            'observed_offers': [{k: r.get(k) for k in ('id','name','kind','cost')} for r in config['offers']],
            'omitted_items': omitted, 'rental_purchase_price': RULES['rental_purchase_cost'],
            'coupon_purchase_price': RULES['coupon_purchase_cost'],
            'scope': 'ordinary first-slot marginal; Joker editions included; rental/coupon/tag frequencies and packs excluded; no affordability or scoring benefit implied'}
