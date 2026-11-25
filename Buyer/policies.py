"""Validated JSON policy snapshots. No executable text or code compilation."""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from math import isfinite
from pathlib import Path

PATH=Path(__file__).resolve().parents[1]/'human_data/buyer/policies.json'
FIELDS={'money','price','cash_after','ante','hands','discards','hand_size','joker_count','joker_free',
        'target','hermit_gain','hermit_return','graph_strength','growth_strength','shops_left'}
SKIP_FIELDS={'skip_probability','play_probability','reward_cash','lost_cash','reward_utility',
             'shop_loss','growth_loss','default_utility'}
OPTION_LIMITS={
    'samples':(1,4096), 'formation_samples':(1,4096), 'max_rounds':(1,24),
    'max_offers':(1,128), 'max_pairs':(0,128), 'max_native_calls':(1,200000),
    'max_reorders':(1,128), 'max_rerolls_per_shop':(0,32), 'offer_samples':(1,4096),
    'max_market_native_calls':(1,1000000), 'response_samples':(1,4096),
}
OPS={'<':0,'<=':1,'==':2,'>=':3,'>':4,'!=':5}
RISK_DEFAULTS = {
    'probability_basis': 'confidence',
    'minimum_clear_probability_per_ante': 0,
    'maximum_clearance_loss_per_ante': 0,
    'require_absolute_floor': False,
}
VALUATION_DEFAULTS = {'synergy_weight': 1, 'reinvestment_weight': 1}
RISK_PROFILES = {
    'aggressive': {
        'safety': {
            **RISK_DEFAULTS,
            'minimum_clear_probability': .70,
            'maximum_clearance_loss': .50,
            'probability_basis': 'model',
            'require_absolute_floor': True,
        },
        'valuation': {'synergy_weight': 8, 'reinvestment_weight': 0},
        'growth': {'weight': 5, 'horizon_blinds': 8},
    },
}


def add_risk_profile_argument(parser):
    parser.add_argument('--buyer-risk-profile', choices=tuple(RISK_PROFILES),
                        help='Buyer purchase preset (aggressive uses a 70%% modeled survival floor)')


def _numeric(value,lo=0,hi=1e9):
    if type(value) not in (int,float) or not isfinite(value) or not lo<=value<=hi:raise ValueError('invalid finite policy parameter')


def validate_risk(safety):
    for key in ('maximum_score_loss', 'minimum_clear_probability', 'maximum_clearance_loss'):
        _numeric(safety[key], 0, 1)
    for key in ('minimum_clear_probability_per_ante', 'maximum_clearance_loss_per_ante'):
        _numeric(safety.get(key, 0), -1, 1)
    if safety.get('probability_basis', 'confidence') not in ('model', 'confidence'):
        raise ValueError('probability_basis must be model or confidence')
    if type(safety.get('require_absolute_floor', False)) is not bool:
        raise ValueError('require_absolute_floor must be boolean')


def validate(data):
    keys={'schema_version','safety','hand_weights','growth','packs','skips','vouchers','item_priorities','rules'}
    optional={'valuation','formulas','evaluation','shop','hand_play','ranking','inventory'}
    if not isinstance(data,dict) or not keys<=data.keys()<=keys|optional or data['schema_version']!=1:raise ValueError('invalid Buyer policies schema')
    for name in data.keys()-{'schema_version','rules'}:
        if not isinstance(data[name],dict):raise ValueError(name+' must be an object')
    safety=data['safety']
    required_safety={'minimum_cash','maximum_score_loss','minimum_clear_probability','maximum_clearance_loss','hermit_positive_return','planet_level_gap','preferred_hands'}
    if not required_safety<=safety.keys()<=required_safety|RISK_DEFAULTS.keys():raise ValueError('invalid safety fields')
    validate_risk(safety)
    valuation=data.get('valuation', {})
    if valuation.keys()-VALUATION_DEFAULTS.keys():raise ValueError('invalid valuation fields')
    for weight in valuation.values():_numeric(weight,0,100)
    if safety['minimum_cash'] is not None:_numeric(safety['minimum_cash'],-1e6,1e6)
    if type(safety['hermit_positive_return']) is not bool:raise ValueError('invalid Hermit policy')
    if type(safety['planet_level_gap']) is not int or safety['planet_level_gap']<0:raise ValueError('invalid level gap')
    hands={'HIGH_CARD','PAIR','TWO_PAIR','THREE_OF_A_KIND','STRAIGHT','FLUSH','FULL_HOUSE','FOUR_OF_A_KIND','STRAIGHT_FLUSH','ROYAL_FLUSH','FIVE_OF_A_KIND','FLUSH_HOUSE','FLUSH_FIVE'}
    if not isinstance(safety['preferred_hands'],list) or any(h not in hands for h in safety['preferred_hands']):raise ValueError('invalid preferred hands')
    for h,w in data['hand_weights'].items():
        if h not in hands:raise ValueError('unknown hand weight')
        _numeric(w,0,100)
    if set(data['growth'])!={'weight','horizon_blinds'}:raise ValueError('invalid growth fields')
    _numeric(data['growth']['weight'],0,100)
    if type(data['growth']['horizon_blinds']) is not int or not 1<=data['growth']['horizon_blinds']<=24:raise ValueError('invalid growth horizon')
    packs=data['packs']
    if not {'minimum_net_utility','essential_utility'}<=packs.keys()<={'minimum_net_utility','essential_utility','open','choose','minimum_pick_utility'}:
        raise ValueError('invalid pack fields')
    for key in ('open','choose'):
        if key in packs and type(packs[key]) is not bool:raise ValueError('invalid pack policy')
    if 'minimum_pick_utility' in packs:_numeric(packs['minimum_pick_utility'],0,100)
    skips=data['skips']
    required_skips={'minimum_net_utility','shop_opportunity_weight','growth_loss_weight','maximum_clearance_loss','exceptions'}
    if not required_skips<=skips.keys()<=required_skips|{'enabled','rules','utility_formula','rescue','prefer_survival'}:
        raise ValueError('invalid Skip fields')
    for key in ('enabled','rescue','prefer_survival'):
        if key in skips and type(skips[key]) is not bool:raise ValueError('invalid Skip toggle')
    formulas=data.get('formulas',{})
    from .expressions import validate_formulas
    validate_formulas(formulas,FIELDS|SKIP_FIELDS)
    if 'utility_formula' in skips and skips['utility_formula'] not in formulas:
        raise ValueError('unknown Skip utility formula')
    for key,value in data.get('evaluation',{}).items():
        if key=='model' and value in ('graph-v3','legacy','connections-v2'):continue
        if key=='verify_native' and type(value) is bool:continue
        if key not in OPTION_LIMITS or type(value) is not int:raise ValueError('invalid evaluation setting')
        _numeric(value,*OPTION_LIMITS[key])
    for key,value in data.get('shop',{}).items():
        if key=='reinvest_surplus' and type(value) is bool:continue
        if key not in ('reroll_minimum_cash','reroll_spend_limit','hermit_reserve_fraction'):
            raise ValueError('invalid shop strategy')
        _numeric(value,0,1 if key=='hermit_reserve_fraction' else 1e6)
    for key,value in data.get('hand_play',{}).items():
        if key not in ('allow_discard','fewest_cards') or type(value) is not bool:
            raise ValueError('invalid hand strategy')
    for mode,criteria in data.get('ranking',{}).items():
        if (mode not in ('survival','net_graph') or not isinstance(criteria,list) or len(criteria)>10
                or any(key not in ('cash','wealth','score','clearance','net_cost','priority','growth','synergy')
                       for key in criteria)):
            raise ValueError('invalid ranking criteria')
    inventory=data.get('inventory',{})
    if inventory.keys()-{'preserve','replace','hold_consumables'}:
        raise ValueError('invalid inventory policy')
    for values in inventory.values():
        if not isinstance(values,list) or len(values)>128 or any(not isinstance(name,str) for name in values):
            raise ValueError('invalid inventory items')
    rules=skips.get('rules',[])
    if not isinstance(rules,list) or len(rules)>128:raise ValueError('invalid Skip rules')
    for rule in rules:
        if not isinstance(rule,dict) or set(rule)-{'tag','blind','min_ante','max_ante','min_cash','deck','stake','owned','bias','allow'}:
            raise ValueError('invalid Skip rule')
        if 'blind' in rule and rule['blind'] not in ('Small','Big','Boss'):raise ValueError('invalid Blind kind')
        for key in ('tag','deck','owned'):
            if key in rule and (not isinstance(rule[key],str) or not rule[key]):raise ValueError('invalid Skip selector')
        for key in ('min_ante','max_ante','min_cash','stake','bias'):
            if key in rule:_numeric(rule[key],-1e6 if key=='min_cash' else -100 if key=='bias' else 1,100 if key=='bias' else 1e6)
        if 'allow' in rule and type(rule['allow']) is not bool:raise ValueError('invalid Skip veto')
    if set(data['vouchers'])!={'reserve','defer_when_safe','minimum_priority','priorities'}:raise ValueError('invalid Voucher fields')
    for k in ('minimum_net_utility','essential_utility'):_numeric(data['packs'][k],0,100)
    for k in ('minimum_net_utility','shop_opportunity_weight','growth_loss_weight'):_numeric(data['skips'][k],0,100)
    _numeric(data['skips']['maximum_clearance_loss'],0,1)
    if not isinstance(data['skips']['exceptions'],dict):raise ValueError('invalid Skip exceptions')
    for v in data['skips']['exceptions'].values():_numeric(v,-100,100)
    vouchers=data['vouchers']
    if type(vouchers['reserve']) is not bool or type(vouchers['defer_when_safe']) is not bool:raise ValueError('invalid voucher timing')
    for mapping in (data['item_priorities'],vouchers['priorities']):
        if not isinstance(mapping,dict):raise ValueError('invalid item priorities')
        for name,value in mapping.items():
            if not isinstance(name,str):raise ValueError('invalid item name')
            _numeric(value,-10000,10000)
    _numeric(vouchers['minimum_priority'],-10000,10000)
    if not isinstance(data['rules'],list) or len(data['rules'])>128:raise ValueError('invalid policy rule count')
    ids=set()
    for r in data['rules']:
        if not isinstance(r,dict) or set(r)-{'id','item','conditions','decision','priority','definitive','value','formula','category'}:raise ValueError('invalid rule fields')
        if not isinstance(r.get('id'),str) or r['id'] in ids or not isinstance(r.get('item'),str):raise ValueError('invalid rule identifier')
        ids.add(r['id'])
        if 'formula' in r and r['formula'] not in formulas:raise ValueError('unknown item utility formula')
        if 'category' in r and not isinstance(r['category'],str):raise ValueError('invalid item category')
        if r.get('decision') not in ('buy','reject') or type(r.get('definitive',True)) is not bool:raise ValueError('invalid rule decision')
        _numeric(r.get('priority',0),-10000,10000);_numeric(r.get('value',0),-10000,10000)
        if not isinstance(r.get('conditions'),list) or len(r['conditions'])>32:raise ValueError('invalid rule conditions')
        def validate_condition(condition,depth=0):
            if depth>8 or not isinstance(condition,dict):raise ValueError('invalid or deeply nested condition')
            if set(condition) in ({'all'},{'any'}):
                children=condition.get('all',condition.get('any'))
                if not isinstance(children,list) or not children or len(children)>32:raise ValueError('condition groups require 1..32 children')
                for child in children:validate_condition(child,depth+1)
                return
            if set(condition)=={'not'}:
                validate_condition(condition['not'],depth+1);return
            if set(condition)-{'field','op','value','other_field','scale','offset'}:raise ValueError('invalid condition')
            if condition.get('field') not in FIELDS or condition.get('op') not in OPS:raise ValueError('unknown rule field/operator')
            if ('value' in condition)==('other_field' in condition):raise ValueError('condition requires one right operand')
            if 'other_field' in condition:
                if condition['other_field'] not in FIELDS:raise ValueError('unknown right field')
            else:_numeric(condition['value'],-1e12,1e12)
            _numeric(condition.get('scale',1),-10000,10000);_numeric(condition.get('offset',0),-1e12,1e12)
        for condition in r['conditions']:validate_condition(condition)
    return data


@lru_cache(maxsize=8)
def _parse(text):
    data=validate(json.loads(text))
    return dict(data=data,version=hashlib.sha256(text.encode()).hexdigest())


def load(overrides=None, *, risk_profile=None, profile=None):
    from .profiles import canonical, snapshot as profile_snapshot
    if profile is None:
        profile=profile_snapshot()
    snapshot=_parse(canonical(profile['policies']))
    if overrides is not None and not isinstance(overrides,dict):raise ValueError('strategy overrides must be an object')
    if risk_profile is not None and (not isinstance(risk_profile,str) or risk_profile not in RISK_PROFILES):
        raise ValueError('unknown Buyer risk profile')
    if not overrides and risk_profile is None:return snapshot
    data=deepcopy(snapshot['data'])
    for layer in (RISK_PROFILES.get(risk_profile, {}), overrides or {}):
        for name,value in layer.items():
            if isinstance(value,dict) and isinstance(data.get(name),dict):data[name].update(value)
            else:data[name]=deepcopy(value)
    text=json.dumps(validate(data),sort_keys=True)
    return _parse(text)


def current(config):
    snapshot=config.get('_runtime')
    return (snapshot if snapshot is not None else load())['data']


def valuation_weight(config, key):
    return current(config).get('valuation', {}).get(key, VALUATION_DEFAULTS[key])


def match(conditions,values):
    from .graph import match_conditions
    def matches(c):
        if 'all' in c or 'any' in c:
            operator='all' if 'all' in c else 'any'
            results=[matches(child) for child in c[operator]]
            if operator=='all':return False if False in results else None if None in results else True
            return True if True in results else None if None in results else False
        if 'not' in c:
            result=matches(c['not'])
            return None if result is None else not result
        if c['field'] not in values or c.get('other_field',c['field']) not in values:return None
        base=values[c['other_field']] if 'other_field' in c else c['value']
        return match_conditions([values[c['field']]],[base*c.get('scale',1)+c.get('offset',0)],[OPS[c['op']]])
    return all(matches(condition) is True for condition in conditions)


def facts(row,config,extra=None):
    values=dict(money=config['money'],price=row['cost'],cash_after=config['money']-row['cost'],ante=config['ante'],
        hands=config['hands'],discards=config['discards'],hand_size=config['hand_size'],joker_count=len(config['jokers']),
        joker_free=config['joker_limit']-len(config['jokers']),target=config['target'],
        shops_left={'Small':2,'Big':1,'Boss':0}.get(config['next_kind'],0))
    values['hermit_gain']=min(max(values['cash_after'],0),20);values['hermit_return']=values['hermit_gain']-row['cost']
    values.update(extra or {})
    return values


def item_rule(row,config,extra=None):
    values=facts(row,config,extra)
    ids={row.get('id'),row.get('center_key'),row.get('name')}
    policy=current(config)
    for rule in sorted(policy['rules'],key=lambda r:-r.get('priority',0)):
        if (rule['item'] in ids or rule['item']=='*') and rule.get('category',row.get('kind'))==row.get('kind') and match(rule['conditions'],values):
            value=rule.get('value',0)
            if 'formula' in rule:
                from .expressions import evaluate
                calculated=evaluate(rule['formula'],policy['formulas'],values)
                if calculated is None:continue
                value=max(-10000,min(10000,calculated))
            return dict(buy=rule['decision']=='buy',priority=rule.get('priority',0),definitive=rule.get('definitive',True),
                value=value,strategic_value=value,rule=rule['id'],formula=rule.get('formula'),reason='configured native condition',score_check=True)
    return None


def needs_graph(row,config):
    identifiers={row.get('id'),row.get('center_key'),row.get('name')}
    fields={'graph_strength','growth_strength'}
    def references(c):
        if 'not' in c:return references(c['not'])
        if 'all' in c or 'any' in c:return any(references(child) for child in c.get('all',c.get('any',[])))
        return c.get('field') in fields or c.get('other_field') in fields
    return any((r['item'] in identifiers or r['item']=='*') and
               (r.get('formula') or any(references(c) for c in r['conditions'])) for r in current(config)['rules'])


def hand_policy(profile, overrides=None):
    return {'fewest_cards':False,'allow_discard':True,
            **profile['policies'].get('hand_play',{}),**(overrides or {})}


def hand_snapshot(snapshot, profile):
    hold=profile['policies'].get('inventory',{}).get('hold_consumables',[])
    if not hold:return snapshot
    state=snapshot['state']
    return {**snapshot,'state':{**state,'consumables':[
        row for row in state.get('consumables',[]) if row.get('name') not in hold]}}
