"""Mechanism-specific scheduling potentials, compiled from public game rules.

Values are dimensionless log response potentials, NOT chips, win probabilities,
or authorization to buy. Producer counts, lifetime and cash constraints remain
visible in each trace. Native counterfactuals determine purchase value.
"""
from collections import Counter
from functools import lru_cache
from math import comb, log1p
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def rules():
    return json.loads((ROOT / 'human_data/buyer/connection_rules.json').read_text())


def mechanics(row):
    data = rules()
    if row.get('debuffed') or row.get('_expired'):
        return {'provides':[],'uses':[],'contributions':{},'native_spec':{}}
    name, kind = row.get('name'), str(row.get('kind', '')).lower()
    result = json.loads(json.dumps(data['items'].get(name, {})))
    result.setdefault('provides', [])
    result.setdefault('uses', [])
    if kind == 'planet':
        result['provides'].append({'channel': 'planets_used', 'count': 1, 'timing': 'once'})
    elif kind == 'tarot':
        result['provides'].append({'channel': 'tarots_used', 'count': 1, 'timing': 'once'})
    elif kind in ('playing card', 'default', 'enhanced'):
        result['provides'].append({'channel': 'cards_added', 'count': 1, 'timing': 'once'})
    # Phase contributions describe the algebraic complement only. Native
    # scoring handles activation, ordering, debuffs and exact counter values.
    from .model import JOKERS, RULES
    spec = row.get('engine') or JOKERS.get(name, {}).get('pairplay', {}).get('jocker', {})
    if not isinstance(spec, dict):
        spec = {}
    spec=dict(spec)
    spec.update(row.get('_values',{}))
    if not row.get('engine'):
        metadata=JOKERS.get(name,{}).get('pairplay',{})
        for field,path in metadata.get('api_fields',{}).items():
            value=row.get('visible_properties',{})
            for key in path:value=value.get(key) if isinstance(value,dict) else None
            if isinstance(value,(int,float)):spec[field]=value
    result['native_spec']=spec
    result['contributions'] = dict(result.get('contributions', {}))
    if spec.get('mult', 0) > 0:
        result['contributions']['mult'] = spec['mult']
    if spec.get('xmult', 0) > 1:
        result['contributions']['xmult'] = spec['xmult'] - 1
    if spec.get('effect') == 'JOCKER_FLAT_CHIPS':
        result['contributions']['chips'] = spec.get('amount', 0)
    op = RULES['tarot_transforms'].get(name, {})
    enhancement = op.get('value') if op.get('op') == 'enhance' else None
    contribution = {'ENCHANT_BONUS': ('chips', 30), 'ENCHANT_MULT': ('mult', 4),
                    'ENCHANT_GLASS': ('xmult', 1), 'ENCHANT_STEEL': ('xmult', .5)}.get(enhancement)
    if contribution:
        result['contributions'][contribution[0]] = contribution[1]
    return result


def structural_links(first, second):
    a, b = mechanics(first), mechanics(second)
    links = []
    for source, target in ((a, b), (b, a)):
        links.extend('event:' + p['channel'] for p in source['provides']
                     for u in target['uses'] if p['channel'] == u['channel'])
        links.extend('access:' + a['category'] for a in source.get('access', []) for u in target['uses'] if u['channel']==a['channel'])
        links.extend('free_purchase:' + d['category'] for d in source.get('discounts', []) if target.get('price_category')==d['category'])
        links.extend('free:' + d['category'] for d in source.get('discounts', [])
                     for u in target['uses'] if u['channel'] == d['category'] + 's_used')
        links.extend('CONFLICTS_WITH:' + r for r in source.get('removes', [])
                     if r in target.get('depends_on', []))
    for x in a.get('contributions', {}):
        for y in b.get('contributions', {}):
            if x != y or x == 'xmult':
                links.append('algebra:' + ' × '.join(sorted((x, y))))
    for source,target in ((a,b),(b,a)):
        se=source.get('native_spec',{}).get('effect','');te=target.get('native_spec',{}).get('effect','')
        if 'RETRIGGER' in se and (te.startswith('JOCKER_HELD_') or te.startswith('JOCKER_SCORED_') or te=='JOCKER_FIRST_FACE_XMULT' or target.get('contributions')):
            links.append('native activation × retrigger')
    return sorted(set(links))


@lru_cache(maxsize=16)
def standard_patterns(draws=8):
    """Exact availability in a vanilla 52-card hand, not played frequencies.

    Straight is inclusion-exclusion over the ten five-rank windows; rank
    occupancy gives Two Pair (including Full House and Flush House).
    """
    total=comb(52,draws)
    windows=[sum(1<<r for r in range(start,start+5)) for start in range(9)]
    windows.append(sum(1<<r for r in (12,0,1,2,3)))
    straight=0
    for subset in range(1,1<<len(windows)):
        union=0
        for i,w in enumerate(windows):
            if subset>>i&1:union|=w
        k=union.bit_count()
        if k>draws:continue
        all_present=sum((-1)**j*comb(k,j)*comb(52-4*j,draws) for j in range(k+1) if 52-4*j>=draws)
        straight+=(-1)**(subset.bit_count()+1)*all_present
    singles=comb(13,draws)*4**draws if draws<=13 else 0
    one_repeated=sum(13*comb(4,m)*comb(12,draws-m)*4**(draws-m)
                     for m in range(2,5) if 0<=draws-m<=12)
    return {'STRAIGHT':straight/total,'TWO_PAIR':1-(singles+one_repeated)/total}


def context(config):
    data = rules()['scenario']
    ante = config.get('ante', 1)
    options = config.get('options', {})
    kind = config.get('next_kind', 'Small')
    offset = ('Small', 'Big', 'Boss').index(kind) if kind in ('Small', 'Big', 'Boss') else 0
    rounds = max(1, 3 * (options.get('final_ante', 8) - ante) + 3 - offset)
    rounds = min(rounds,options.get('growth_rounds',rounds))
    deck = config.get('deck', [])
    size = len(deck) or 52
    counts = Counter(c.level for c in deck if c.enchant != 'ENCHANT_STONE')
    faces = sum(counts[r] for r in (11, 12, 13)) if deck else 12
    natural_faces = faces
    if any(r.get('name') == 'Pareidolia' and not r.get('debuffed') for r in config.get('jokers', [])):
        faces = size
    enhanced = sum(c.enchant != 'ENCHANT_NONE' for c in deck) if deck else 0
    h = min(config.get('hand_size', 8), size)
    p_face = 1 - comb(size - faces, h) / comb(size, h) if size - faces >= h else 1.0
    money = config.get('money',0)
    spendable=max(0,money-config.get('cash_floor',0))
    weights = config.get('raw', {}).get('generation', config.get('analysis', {}).get('generation', {})).get('weights', {})
    if not weights:
        weights = dict(data['shop_weights'])
        for row in config.get('selected_items',config.get('jokers', [])):
            for access in mechanics(row).get('access', []):
                weights[access['category']] = max(weights.get(access['category'],0),access['weight'])
    total = sum(weights.values()) or 1
    slots = config.get('raw', {}).get('generation', {}).get('slots_per_reroll', data['upper_slots'])
    planets = rounds * slots * weights.get('Planet', 0) / total
    tarots = rounds * slots * weights.get('Tarot', 0) / total
    return {'ante': ante, 'rounds': rounds, 'money': money, 'spendable_cash':spendable, 'deck_size': size,
            'hands': config.get('hands', data['hands_per_round']),
            'hand_size':h,'scored_cards': min(5, h),'rank_counts':dict(counts),
            'discards':config.get('discards',3),'tarot_usage':config.get('tarot_usage',0),
            'hand_probabilities':config.get('graph_hand_probabilities',{}), 'face_fraction': faces / size, 'natural_face_fraction': natural_faces / size,
            'two_fraction': counts[2] / size,
            'p_face_in_hand': p_face, 'enhanced_fraction': enhanced / size,
            'planets_available': planets, 'tarots_available': tarots,
            'free_categories':sorted({discount['category'] for row in config.get('jokers',[]) if not row.get('debuffed') for discount in mechanics(row).get('discounts',[])}),
            'planet_price': data['planet_price'], 'tarot_price': data['tarot_price'],
            'normalizers': {**data['normalizers'],**config.get('graph_component_references',{})}, 'shop_weights': weights, 'upper_slots':slots, 'joker_count': len(config.get('jokers', [])),
            'assumptions': ['Remaining rounds stop at the configured final Ante; future skips and deaths are not assumed.',
                'Future upper-row counts are expectations under public category weights, without rerolls or future income.',
                'Scored-card and face rates are scenario moments, not an optimized hand policy.']}


def _events(producer, ctx):
    count = producer.get('count', 1)
    timing = producer.get('timing', 'once')
    if timing == 'round':
        count *= (ctx['rounds'] + 1) / 2
    elif timing == 'round_end':
        count *= max(0,ctx['rounds'] - 1) / 2
    elif timing == 'hand':
        count *= (ctx['hands'] * ctx['rounds'] + 1) / 2
    if producer.get('condition') == 'scored_faces':
        count *= ctx['scored_cards'] * ctx['face_fraction']
    if producer.get('condition') == 'new_faces':
        count *= ctx['scored_cards'] * (1 - ctx['natural_face_fraction'])
    if producer.get('condition') == 'scored_twos':
        count *= ctx['scored_cards'] * ctx['two_fraction']
    if producer.get('condition') == 'four_cards':
        count = 0  # Requires an observed/native four-card policy frequency.
    if producer.get('per_other_joker'):
        count *= max(0, ctx['joker_count'] - 1)
    return count


def _rank_mass(ctx, ranks):
    return sum(ctx['rank_counts'].get(r,0) for r in ranks)


def _at_least_one(ctx, count, draws):
    n=ctx['deck_size'];draws=min(n,max(0,int(draws)))
    return 1-comb(n-count,draws)/comb(n,draws) if n-count>=draws else 1.0


def _rank_moment(ctx, count, draws, factor):
    """Hypergeometric MGF; never factor raised to an expected count."""
    n=ctx['deck_size'];draws=min(n,max(0,int(draws)))
    return sum(comb(count,k)*comb(n-count,draws-k)*factor**k/comb(n,draws)
               for k in range(max(0,draws-(n-count)),min(count,draws)+1))


def contributions(meta, ctx):
    """Conditional scheduling signals. Native C owns actual activation/order."""
    out=dict(meta.get('contributions',{}));spec=meta.get('native_spec',{})
    effect=spec.get('effect','');amount=spec.get('amount',0);h=ctx['scored_cards']
    def add(unit,value):out[unit]=out.get(unit,0)+max(0,value)
    if effect=='JOCKER_MONEY_CHIPS':add('chips',amount*ctx['money'])
    if effect=='JOCKER_MONEY_MULT' and spec.get('money_step',0)>0:add('mult',amount*int(ctx['money']/spec['money_step']))
    if effect=='JOCKER_COUNT_MULT':add('mult',amount*ctx['joker_count'])
    if effect=='JOCKER_DISCARD_CHIPS':add('chips',amount*ctx['discards'])
    if effect=='JOCKER_DECK_CHIPS':add('chips',amount*max(0,ctx['deck_size']-ctx['hand_size']))
    if effect=='JOCKER_TAROT_MULT':add('mult',amount*ctx['tarot_usage'])
    if effect in ('JOCKER_WEE_CHIPS','JOCKER_HAND_CHIP_GROWTH'):add('chips',spec.get('chips',0))
    if effect=='JOCKER_SCORED_FACE_CHIPS':add('chips',amount*h*ctx['face_fraction'])
    if effect=='JOCKER_SCORED_FACE_MULT':add('mult',amount*h*ctx['face_fraction'])
    if effect=='JOCKER_HELD_LEVEL_XMULT':
        k=_rank_mass(ctx,[spec.get('level')]);held=ctx['hand_size']-h
        add('xmult',_rank_moment(ctx,k,held,amount)-1)
    for event in meta.get('progression',[]):
        if event['unit'] not in ('chips','mult','xmult') or event.get('condition') in ('no_discards','no_scored_face'):
            continue
        n=_events(event,ctx)
        if event.get('condition')=='hand_pattern':
            from .model import HANDS
            name=event.get('hand');prob=ctx['hand_probabilities']
            n*=prob.get(name,prob.get(HANDS.get(name),0))
        add(event['unit'],n*event['delta'])
    return out


def repeat_terms(first, second, a, b, ctx):
    terms=[]
    for source_row,target_row,source,target in ((first,second,a,b),(second,first,b,a)):
        p=source.get('native_spec',{});q=target.get('native_spec',{})
        se=p.get('effect','');te=q.get('effect','')
        defaults=rules()['native_retriggers'].get(se,{})
        repeat=p.get('amount',defaults.get('repeats',0))
        gain=0;unit='xmult';condition=None
        if se=='JOCKER_HELD_RETRIGGER' and te in ('JOCKER_HELD_LEVEL_XMULT','JOCKER_HELD_LEVEL_MULT'):
            k=_rank_mass(ctx,[q.get('level')]);held=ctx['hand_size']-ctx['scored_cards']
            if te=='JOCKER_HELD_LEVEL_XMULT':gain=_rank_moment(ctx,k,held,q.get('amount',1)**repeat)-1
            else:gain=q.get('amount',0)*repeat*held*k/ctx['deck_size'];unit='mult'
            condition='Hypergeometric rank count in a uniform held-card subset; actual retention and correlations are scored in C.'
        played=se in ('JOCKER_FACE_RETRIGGER','JOCKER_FIRST_CARD_RETRIGGER','JOCKER_LOW_RETRIGGER') or se=='JOCKER_LAST_RETRIGGER' and ctx['hands']==1
        if played and te in ('JOCKER_FIRST_FACE_XMULT','JOCKER_SCORED_FACE_CHIPS','JOCKER_SCORED_FACE_MULT'):
            ranks=range(2,15) if ctx['face_fraction']==1 else (11,12,13)
            if se=='JOCKER_LOW_RETRIGGER':ranks=[r for r in ranks if r<=defaults['max_rank']]
            k=_rank_mass(ctx,ranks);h=ctx['scored_cards']
            prob=_at_least_one(ctx,k,h)
            if te=='JOCKER_FIRST_FACE_XMULT':gain=(q.get('amount',1)**repeat-1)*prob
            else:
                events=prob if se=='JOCKER_FIRST_CARD_RETRIGGER' else h*k/ctx['deck_size']
                gain=q.get('amount',0)*repeat*events
                unit='chips' if te=='JOCKER_SCORED_FACE_CHIPS' else 'mult'
            condition='Face/rank intersection and first-card order must activate; uniform scored-subset scenario, checked by C for purchases.'
        if gain>0:
            terms.append({'source':source_row['name'],'target':target_row['name'],'channel':'native_retrigger',
                'strength':log1p(gain/ctx['normalizers'].get(unit,1)),'gain':gain,'unit':unit,
                'formula':'log1p(hypergeometric activation gain / reference)','condition':condition})
        if se in ('JOCKER_BLUEPRINT','JOCKER_BRAINSTORM'):
            signals=contributions(target,ctx)
            gain=sum(value/ctx['normalizers'].get(unit,1) for unit,value in signals.items())
            if gain>0:
                terms.append({'source':source_row['name'],'target':target_row['name'],'channel':'native_copy',
                    'strength':log1p(gain),'formula':'log1p(copied conditional component signal)',
                    'condition':'Copy-compatible scoring target in its eligible position; exact copying and order remain native C.'})
    return terms


def counter_reference(row, consumer, ctx):
    unit = consumer.get('unit', 'xmult')
    reference = consumer.get('base', ctx['normalizers'].get(unit, 1))
    current = row.get('_values', {}).get(unit)
    properties = row.get('visible_properties', {})
    if current is None:
        current = properties.get({'xmult': 'x_mult', 'mult': 'mult', 'chips': 'chips'}.get(unit, unit))
    engine = row.get('engine', {})
    if current is None and isinstance(engine, dict):
        current = engine.get(unit)
    return max(reference, current if isinstance(current, (int, float)) else 0)


def interaction(first, second, config):
    """Return signed potential and full dimensional evidence for one pair."""
    combined = dict(config, jokers=list(config.get('jokers', [])))
    for row in (first, second):
        if str(row.get('kind', 'Joker')).lower() == 'joker' and not any(r.get('id', r['name']) == row.get('id', row['name']) for r in combined['jokers']):
            combined['jokers'].append(row)
    ctx = context(combined)
    a, b = mechanics(first), mechanics(second)
    terms = []
    for producer_row, consumer_row, source, target in ((first, second, a, b), (second, first, b, a)):
        for producer in source['provides']:
            for consumer in target['uses']:
                if producer['channel'] != consumer['channel']:
                    continue
                count = _events(producer, ctx)
                unit = consumer.get('unit', 'xmult')
                denominator = counter_reference(consumer_row, consumer, ctx)
                delta = consumer.get('delta', 1)
                amount = count * delta
                value = log1p(abs(amount) / max(denominator, 1e-9))
                polarity = consumer.get('polarity', 'attract')
                terms.append({'source': producer_row['name'], 'target': consumer_row['name'],
                    'channel': producer['channel'], 'events': count, 'delta': delta, 'unit': unit,
                    'strength': -value if polarity == 'repel' else value,
                    'timing': producer.get('timing', 'once'), 'reference': denominator,
                    'order': producer.get('order'),
                    'order_satisfied': (next((i for i,r in enumerate(combined['jokers']) if r['name']==producer_row['name']),-1)<next((i for i,r in enumerate(combined['jokers']) if r['name']==consumer_row['name']),-1)) if producer.get('order') else None, 'condition': consumer.get('condition', producer.get('condition')),
                    'formula': 'sign * log1p(expected_events * abs(delta) / counter_reference)'})
        # A price waiver expands the affordable number of future public offers.
        for access in source.get('access', []):
            consumers=[u for u in target['uses'] if u['channel']==access['channel']]
            if not consumers:
                continue
            weights=ctx['shop_weights'];old=4 if access['category'] in ('Planet','Tarot') else 0;total=sum(weights.values())-weights.get(access['category'],0)+old
            # Measured vanilla weights are 9.6 and 32, not literal tooltip multipliers.
            added=ctx['rounds']*ctx['upper_slots']*max(0,access['weight']/(total-old+access['weight'])-old/total)
            funded=added if access['category'].lower() in ctx['free_categories'] else min(added,ctx['spendable_cash']/access['price'])
            consumer=consumers[0];value=log1p(funded*consumer['delta']/counter_reference(consumer_row,consumer,ctx))
            terms.append({'source':producer_row['name'],'target':consumer_row['name'],'channel':'access:'+access['category'],
                          'events':funded,'strength':value,'formula':'funded additional category mass * counter delta',
                          'condition':'Weights come from installed game.lua; public API generation weights take precedence.'})
        for discount in source.get('discounts', []):
            if target.get('price_category')==discount['category']:
                saved=consumer_row.get('cost') or 0
                terms.append({'source':producer_row['name'],'target':consumer_row['name'],
                              'channel':'free_pack','cash_saved':saved,'strength':log1p(saved/(ctx['spendable_cash']+1)),
                              'formula':'log1p(waived_pack_cost / (available_cash + 1))'})
            category = discount['category']
            if not any(u['channel'] == category + 's_used' for u in target['uses']):
                continue
            available = ctx[category + 's_available']
            price = ctx[category + '_price']
            funded = min(available, ctx['spendable_cash'] / price)
            extra = available - funded
            consumer = next(u for u in target['uses'] if u['channel'] == category + 's_used')
            delta = consumer['delta']
            # Saved dollars remain a separate economic term, never converted to chips.
            value = log1p(extra * delta / consumer.get('base', 1))
            terms.append({'source': producer_row['name'], 'target': consumer_row['name'],
                'channel': 'free_' + category, 'events': extra, 'delta': delta, 'unit': consumer['unit'],
                'strength': value, 'cash_saved': funded * price,
                'formula': 'log1p((expected_offers - min(expected_offers, cash / price)) * delta / base)',
                'condition': 'Future category opportunities are conditional expectations; no generated item is inspected.'})
    # Direct destructive interference requires an actual declared resource.
    for source_row, target_row, source, target in ((first, second, a, b), (second, first, b, a)):
        for conflict in source.get('removes', []):
            for dependency in target.get('depends_on', []):
                if conflict != dependency:
                    continue
                value = log1p(ctx['hands'] * (ctx['rounds'] + 1) / 2 * ctx['enhanced_fraction'])
                terms.append({'source': source_row['name'], 'target': target_row['name'],
                    'channel': 'removes:' + conflict, 'events': ctx['enhanced_fraction'],
                    'strength': -value, 'condition': 'Enhancements consumed before their dependent scoring phase.',
                    'formula': '-log1p(hands * mean_remaining_rounds * enhanced_fraction)'})
    # Positive second-order term in (C+dC)*(M+dM)*(1+dX).
    # It is a scheduling potential; phases are still evaluated in native C.
    terms.extend(repeat_terms(first,second,a,b,ctx))
    for x, dx in contributions(a,ctx).items():
        for y, dy in contributions(b,ctx).items():
            if x == y and x != 'xmult':
                continue
            value = log1p(dx / ctx['normalizers'].get(x, 1) * dy / ctx['normalizers'].get(y, 1))
            terms.append({'source': first['name'], 'target': second['name'],
                'channel': 'algebra:' + x + '*' + y, 'strength': value,
                'formula': 'log1p((delta_a / reference_a) * (delta_b / reference_b))',
                'condition': 'Activation and play probability require the native counterfactual; this is not a score bonus.'})
    from .policies import valuation_weight
    weight=valuation_weight(config,'synergy_weight')
    adjustments=config.get('_graph_edits',{}).get('channel_adjustments',[])
    ante=config.get('ante',1)
    for term in terms:
        rules=[edit for edit in adjustments
               if all(edit[key] in ('*',term[key]) for key in ('source','target','channel'))
               and edit.get('min_ante',1)<=ante<=edit.get('max_ante',float('inf'))]
        if rules:
            term['channel_adjustments']=rules
            term['strength']*=max(-5,min(5,1+sum(edit['weight'] for edit in rules)))
        term['strength']*=weight
    return sum(t['strength'] for t in terms), terms


def intrinsic(row, config):
    """Standalone progression/affordability trace; no future purchases invented."""
    ctx = context(config)
    meta = mechanics(row)
    terms = []
    for event in meta.get('progression', []):
        count = _events(event, ctx)
        if event.get('condition') in ('no_scored_face', 'no_discards'):
            # Consecutive reset-sensitive counters are not projected as monotone growth.
            continue
        if event.get('condition') == 'hand_pattern':
            from .model import HANDS
            probabilities = config.get('graph_hand_probabilities', {})
            name=event.get('hand')
            count *= probabilities.get(name, probabilities.get(HANDS.get(name),0))
        terms.append({'event': event['channel'], 'events': count, 'delta': event['delta'],
                      'strength': log1p(count * event['delta'] / event.get('base', ctx['normalizers'].get(event['unit'], 1)))})
    price = row.get('cost')
    if price is not None and (str(row.get('kind', '')).lower() == 'planet' or meta.get('price_category')=='planet') and any(r.get('name') == 'Astronomer' for r in config.get('jokers', [])):
        price = 0
    from .graph import base_value
    base=base_value(row,config);growth=sum(t['strength'] for t in terms)
    return {'strength': growth+base['value'], 'growth_strength':growth,'base_value':base, 'terms': terms,
            'cost': price, 'cash_after': None if price is None else config.get('money', 0) - price,
            'affordable': price is None or config.get('money', 0) - price >= config.get('cash_floor', 0)}


def build_report(config, rows):
    ctx = context(config)
    ranking = []
    selected = config.get('selected_items',config.get('jokers', []))
    selected_ids = {r.get('id', r['name']) for r in selected}
    for row in rows:
        if row.get('id', row['name']) in selected_ids:
            continue
        own = intrinsic(row, config)
        edges = []
        for owned in selected:
            strength, trace = interaction(row, owned, config)
            if trace:
                edges.append({'with': owned['name'], 'strength': strength, 'terms': trace})
        score = own['strength'] + sum(e['strength'] for e in edges)
        ranking.append({'name': row['name'], 'strength': score,'attraction_strength':sum(e['strength'] for e in edges), 'intrinsic': own, 'edges': edges})
    ranking.sort(key=lambda r: (r['intrinsic']['affordable'],r['strength'],r['strength'],r['name']),reverse=True)
    return {'context': ctx, 'ranking': ranking,
            'scope': 'Mechanism-specific scheduling potential. Native scoring, legal slots, price and survival decide purchases.'}
