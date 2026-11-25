"""Explicit adapters for supplied human_data descriptions; names are not C IDs."""
import json
from pathlib import Path
import derrisor as drs

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT/'human_data/consumables/consumables.json').read_text())
CONSUMABLES = {row['name']: dict(row, category=category) for category, rows in CATALOG.items() for row in rows}
JOKERS = {row['name']: row for row in json.loads((ROOT/'human_data/jokers/jokers.json').read_text())}
OBSERVED_JOKERS = {
    name: row['pairplay']['observation']
    for name, row in JOKERS.items()
    if row.get('pairplay', {}).get('observation')
}


def item(name, identity):
    if name not in CONSUMABLES:
        raise ValueError('Consumable absent from human_data: '+name)
    spec = CONSUMABLES[name].get('pairplay', {}).get('item')
    if spec is None:
        return None  # Recognized, but left to the human; never fabricated as no-effect.
    return drs.Item(identity, **spec)


def missing_sale_values(joker_names, overrides):
    """Temperance needs observed/manual resale values, never the default zero."""
    return [name for name in joker_names if 'sell_value' not in (overrides.get(name) or {})]


def _jocker_fields(spec):
    fields = dict(spec)
    ranks = fields.pop('ranks', None)
    if ranks is not None:
        if 'rank_mask' in fields or not isinstance(ranks, list) or any(
                type(rank) is not int or rank < 2 or rank > 14 for rank in ranks):
            raise ValueError('Jocker ranks must be a list of unique ranks from 2 through 14')
        if len(set(ranks)) != len(ranks):
            raise ValueError('Jocker ranks must not contain duplicates')
        fields['rank_mask'] = sum(1 << rank for rank in ranks)
    return fields


def joker(name, identity, *, count, money, override=None):
    if name not in JOKERS:
        raise ValueError('Joker absent from human_data: '+name)
    if override is not None:
        return drs.Jocker(id=identity, **_jocker_fields(override))
    spec = JOKERS[name].get('pairplay', {}).get('jocker')
    if spec is None:
        raise ValueError(f'Joker {name!r} needs a supported effect description in config.jokers; automatic play paused')
    return drs.Jocker(id=identity, **_jocker_fields(spec))


def state_from_dict(data):
    data = dict(data)
    for key, cls in [('cards_in_hand', drs.Card), ('deck', drs.Card), ('jockers', drs.Jocker),
                     ('items', drs.Item), ('usage_cards', drs.Item)]:
        data[key] = [cls(**row) for row in data.get(key, [])]
    data['hidden'] = [drs.Hidden(slot=row['slot'], sort_mode=row.get('sort_mode', 'SORT_LEVEL'),
                               possible=[drs.Card(**c) for c in row['possible']]) for row in data.get('hidden', [])]
    return drs.GameState(**data)
