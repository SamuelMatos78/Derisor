"""Ordered item rules and configurable survival/risk-budget guards."""
from dataclasses import dataclass
from math import isfinite

# Compatibility export; numeric defaults live only in the runtime JSON.
from .policies import RISK_DEFAULTS, current, load, validate_risk
DEFAULTS = dict(load()['data']['safety'])


def parameters(config):
    values={**RISK_DEFAULTS, **current(config)['safety'], **config['options'].get('policies', {})}
    validate_risk(values)
    if values['minimum_cash'] is not None and (not isinstance(values['minimum_cash'],(int,float)) or not isfinite(values['minimum_cash'])):
        raise ValueError('minimum_cash must be finite')
    if type(values['hermit_positive_return']) is not bool:raise ValueError('hermit_positive_return must be boolean')
    if type(values['planet_level_gap']) is not int or values['planet_level_gap']<0:raise ValueError('planet_level_gap must be nonnegative')
    for key in ('minimum_clear_probability', 'maximum_clearance_loss'):
        values[key]=max(0, min(1, values[key]+values[key+'_per_ante']*(config['ante']-1)))
    return values


def survival_bounds(prediction, basis):
    confidence=prediction['clear_probability_interval'][0]
    model=prediction.get('model_clear_probability_interval', prediction['clear_probability_interval'])[0]
    return (model,) if basis=='model' else (confidence, model)


def risk_budget(config, baseline):
    policy=parameters(config)
    floor=policy['minimum_clear_probability']
    basis=policy['probability_basis']
    secure=all(bound+1e-12>=floor for bound in survival_bounds(baseline,basis))
    return {'minimum_clear_probability':floor, 'maximum_clearance_loss':policy['maximum_clearance_loss'],
            'probability_basis':basis, 'require_absolute_floor':policy['require_absolute_floor'],
            'ranking_mode':'net_graph' if secure else 'survival'}


@dataclass(frozen=True)
class Rule:
    item_id: str
    condition: object
    decision: object
    priority: int = 0
    definitive: bool = True
    safety: object = None


RULES = []


def register(item_id, condition=lambda row,config: True, *, priority=0, definitive=True, safety=None):
    def add(function):
        RULES.append(Rule(item_id,condition,function,priority,definitive,safety))
        return function
    return add


def identify(row, config, *, extra=None):
    """First applicable rule: descending priority, then stable registration order.

    A rule may return None to delegate to the next rule/general graph policy.
    Buy decisions still pass candidate() and the survival gate in purchase.py.
    IDs accept catalog center keys, instance IDs or canonical names.
    """
    from .policies import item_rule
    configured=item_rule(row,config,extra)
    identifiers={row.get('id'),row.get('center_key'),row.get('name')}
    for rule in sorted(RULES,key=lambda r:-r.priority):
        if rule.item_id not in identifiers or not rule.condition(row,config):continue
        result=rule.decision(row,config)
        if result is None:continue
        if configured and configured['priority']>=rule.priority:return configured
        result=dict(result,priority=rule.priority,definitive=rule.definitive,rule=rule.item_id)
        if rule.safety and not rule.safety(row,config):result.update(buy=False,reason='priority safety block',definitive=True)
        return result
    return configured


@register('The Hermit',lambda row,config:row.get('kind')=='Tarot',priority=100)
def hermit(row, config):
    balance=config['money'];price=row['cost'];after=balance-price
    gain=min(max(after,0),20);net=gain-price
    positive=parameters(config)['hermit_positive_return']
    reserve=current(config).get('shop',{}).get('hermit_reserve_fraction',0.5)
    return dict(buy=after>=balance*reserve and (net>0 if positive else net>=0),
                value=net,reason='cash after purchase >= balance/2; capped gain minus price',
                gain=gain,net_return=net,score_check=False)


@register('Grabber',lambda row,config:row.get('kind')=='Voucher',priority=80)
def grabber(row, config):
    return dict(buy=True,value=1,reason='one additional playable hand per blind',
                resource='hands',score_check=True)


@register('Paint Brush',lambda row,config:row.get('kind')=='Voucher',priority=80)
def paint_brush(row, config):
    from .hand_stats import composition
    before=composition(config['deck'],config['hand_size'],config['levels'])
    after=composition(config['deck'],config['hand_size']+1,config['levels'])
    deltas={h:after[h]-before[h] for h in ('PAIR','TWO_PAIR','THREE_OF_A_KIND','FULL_HOUSE','FLUSH')}
    gain=after['rank_native_base_moment']-before['rank_native_base_moment']
    return dict(buy=any(v>0 for v in deltas.values()),value=gain,
                reason='finite-population availability with one additional held card',
                resource='hand_size',probability_gain=deltas,score_check=True)


def safe(config, changed, prediction, baseline):
    policy=parameters(config)
    floor=policy['minimum_cash'] if policy['minimum_cash'] is not None else changed['cash_floor']
    if changed['money']<max(changed['cash_floor'],floor):return False,'cash reserve'
    old_bounds=survival_bounds(baseline,policy['probability_basis'])
    new_bounds=survival_bounds(prediction,policy['probability_basis'])
    floor=policy['minimum_clear_probability']
    baseline_secure=all(bound+1e-12>=floor for bound in old_bounds)
    candidate_secure=all(bound+1e-12>=floor for bound in new_bounds)
    if (baseline_secure or policy['require_absolute_floor']) and not candidate_secure:
        return False,'absolute survival floor'
    bounds=zip(old_bounds,new_bounds)
    if baseline_secure:
        for old,new in bounds:
            if new+policy['maximum_clearance_loss']+1e-12<old:return False,'survival risk budget exceeded'
    else:
        # Spend the risk budget only after SAVE is above the experimental floor.
        # While SAVE is below it, a purchase must preserve or improve both lower
        # confidence bounds; ranking then continues to favor survival evidence.
        if any(new<old for old,new in bounds):return False,'survival loss while below absolute floor'
    if (not baseline_secure and not (policy['require_absolute_floor'] and candidate_secure) and
            prediction['mean_score_per_played_hand'] < baseline['mean_score_per_played_hand']*(1-policy['maximum_score_loss'])):
        return False,'current scoring capacity loss'
    return True,None


def planet_preference(row,config):
    """Only a tie-break: never outweigh survival or a real scoring advantage."""
    from .model import CONSUMABLES
    hand=CONSUMABLES.get(row.get('name'),{}).get('pairplay',{}).get('item',{}).get('hand')
    policy=parameters(config);levels=config['levels'];level=levels.get(hand,1)
    other=min((levels.get(h,1) for h in ('HIGH_CARD','PAIR','TWO_PAIR','THREE_OF_A_KIND','STRAIGHT','FLUSH','FULL_HOUSE')),default=1)
    return int(hand in policy['preferred_hands'] and level-other<policy['planet_level_gap'])
