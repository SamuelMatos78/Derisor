"""Load an offline-compiled public dependency graph; substitute runtime inputs."""
from collections import Counter
import ctypes as C
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def load_graph():
    path=ROOT/'human_data/buyer/generated/graph.json'
    if not path.exists():return None
    graph=json.loads(path.read_text())
    if graph.get('schema_version')!=1:raise ValueError('unsupported Buyer graph schema; run make buyer-graph')
    for name,value in graph['sources'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=value:
            raise ValueError('stale Buyer graph: '+name+'; run make buyer-graph')
    return graph


def known_features(row):
    if row.get('engine') is not None or row.get('kind')=='Playing Card':return None
    graph=load_graph();node=graph['items'].get(row.get('name')) if graph else None
    if node and node['kind']!='Joker' and row.get('kind')!=node['kind']:return None
    return set(node['features']) if node else None


def known_edges(first,second):
    if first.get('engine') is not None or second.get('engine') is not None:return None
    graph=load_graph()
    if not graph or first.get('name') not in graph['items'] or second.get('name') not in graph['items']:return None
    if first.get('name')==second.get('name'):return None
    for row in (first,second):
        node=graph['items'][row['name']]
        if node['kind']!='Joker' and row.get('kind')!=node['kind']:return None
    return graph['edges'].get(first['name'],{}).get(second['name'],[])


@lru_cache(maxsize=1)
def native_graph():
    graph=load_graph()
    path=ROOT/'.build/libbuyergraph.so'
    if graph is None or not path.exists():raise ValueError('Buyer graph unavailable; run make buyer-graph all')
    lib=C.CDLL(str(path));lib.buyer_graph_id.restype=C.c_char_p
    if lib.buyer_graph_id().decode()!=graph['graph_id']:raise ValueError('Buyer graph library is stale; run make')
    lib.buyer_graph_round.argtypes=[C.POINTER(C.c_double),C.POINTER(C.c_double),C.c_int,C.c_int,C.c_double,C.POINTER(C.c_double)]
    lib.buyer_graph_round.restype=C.c_int
    return lib


@lru_cache(maxsize=4096)
def _round(items,hands,target):
    lib=native_graph();n=len(items)
    scores=(C.c_double*n)(*(x[0] for x in items));weights=(C.c_double*n)(*(x[1] for x in items))
    output=(C.c_double*5)()
    if not lib.buyer_graph_round(scores,weights,n,hands,target,output):raise ValueError('invalid compiled round inputs')
    return tuple(output)


def compiled_round(scores,hands,target):
    """Exact count aggregation under the existing IID model, or explicit fallback.

    No normal approximation. More than ten score bins or six hands is left to
    the prior empirical convolution; no probability mass is dropped.
    """
    if not scores or type(hands) is not int or hands<1 or not math.isfinite(target) or target<=0:
        raise ValueError('invalid aggregate round')
    if not isinstance(scores,dict):
        mass=Counter(scores);scores={s:n/len(scores) for s,n in mass.items()}
    items=tuple(sorted((float(s),float(p)) for s,p in scores.items() if p))
    if len(items)>10 or hands>6:return None
    values=_round(items,hands,float(target))
    return dict(zip(('clear','unused_hands','hands_used','expected_score','capped_utility'),values))


def reward(key,inputs):
    graph=load_graph();program=graph['skip_formulas'].get(key) if graph else None
    if program is None:return None
    registers=[]
    for node in program:
        op=node[0]
        if op=='input':value=inputs[node[1]]
        elif op=='const':value=node[1]
        else:
            a,b=registers[node[1]],registers[node[2]]
            value={'add':lambda:a+b,'mul':lambda:a*b,'min':lambda:min(a,b),'max':lambda:max(a,b)}[op]()
        if not math.isfinite(value):raise ValueError('nonfinite graph input')
        registers.append(value)
    return registers[-1]


def event_rules(name):
    graph=load_graph()
    return graph['items'].get(name,{}).get('events',{}) if graph else None


@lru_cache(maxsize=8)
def _editor_snapshot(text):
    data=json.loads(text)
    if not isinstance(data,dict) or data.get('schema_version',1)!=1 or not isinstance(data.get('edges'),list):raise ValueError('invalid runtime graph edits')
    def formula(value):
        if not isinstance(value,dict) or set(value)!={'base','per_ante'}:
            raise ValueError('base value formula requires base and per_ante')
        if any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>10000 for v in value.values()):
            raise ValueError('base value coefficients must be finite numbers between -10000 and 10000')
    if 'global_value' in data:formula(data['global_value'])
    items=data.get('item_values',{})
    if not isinstance(items,dict):raise ValueError('item_values must be an object')
    for name,value in items.items():
        if not isinstance(name,str) or not name:raise ValueError('invalid base value item name')
        formula(value)
    result={}
    adjustments=data.get('channel_adjustments',[])
    if not isinstance(adjustments,list) or len(adjustments)>300:raise ValueError('invalid channel adjustments')
    seen=set()
    for row in adjustments:
        required={'source','target','channel','weight'}
        if not isinstance(row,dict) or not required<=row.keys()<=required|{'min_ante','max_ante','reason'}:
            raise ValueError('invalid channel adjustment')
        if any(not isinstance(row[k],str) or not row[k] or len(row[k])>160 for k in ('source','target','channel')):
            raise ValueError('invalid channel selector')
        if (type(row['weight']) not in (int,float) or not -5<=row['weight']<=5 or
                any(type(row[k]) is not int or row[k]<1 for k in ('min_ante','max_ante') if k in row)):
            raise ValueError('invalid channel multiplier')
        key=tuple(row.get(k) for k in ('source','target','channel','min_ante','max_ante'))
        if key in seen:raise ValueError('duplicate channel adjustment')
        seen.add(key)
    for row in data['edges']:
        if not isinstance(row,dict) or not isinstance(row.get('source'),str) or not isinstance(row.get('target'),str) or row.get('polarity') not in ('attract','repel'):raise ValueError('invalid runtime graph relation')
        formula=row.get('formula')
        if not isinstance(formula,dict) or 'base' not in formula or set(formula)-{'base','per_ante','per_100_money'}:raise ValueError('invalid runtime edge formula')
        for value in formula.values():
            if type(value) not in (int,float) or not math.isfinite(value) or abs(value)>5:raise ValueError('invalid finite runtime edge coefficient')
        if formula['base']<0 and row['polarity']!='repel':raise ValueError('negative attraction base')
        if 'conditions' in row:
            from .policies import load,validate
            from copy import deepcopy
            sample=deepcopy(load()['data']);sample['rules']=[dict(id='edge',item=row['source'],conditions=row['conditions'],decision='buy')];validate(sample)
        pair=tuple(sorted((row['source'],row['target'])))
        if pair in result:raise ValueError('duplicate runtime graph edge')
        result[pair]=row
    return data,result


def validate_editor_data(data):
    _editor_snapshot(json.dumps(data,sort_keys=True))
    return data


def editor_edge(first,second,config=None):
    data=(config or {}).get('_graph_edits')
    text=json.dumps(data,sort_keys=True) if data is not None else (ROOT/'human_data/buyer/graph_edits.json').read_text()
    return _editor_snapshot(text)[1].get(tuple(sorted((first,second))))


def base_value(row,config):
    """Signed policy utility, independent of build links and native poker points."""
    data=config.get('_graph_edits')
    text=json.dumps(data,sort_keys=True) if data is not None else (ROOT/'human_data/buyer/graph_edits.json').read_text()
    rules=_editor_snapshot(text)[0]
    ante=max(1,config.get('ante',1));steps=ante-1
    global_formula=rules.get('global_value',{'base':0,'per_ante':0})
    item_formula=rules.get('item_values',{}).get(row.get('name'),{'base':0,'per_ante':0})
    evaluate=lambda f:f['base']+f['per_ante']*steps
    common=evaluate(global_formula);own=evaluate(item_formula)
    return dict(value=common+own,global_value=common,item_value=own,ante=ante,
                global_formula=dict(global_formula),item_formula=dict(item_formula))


def purchase_base_value(items,sales,config):
    """Acquired policy value minus the current-Ante value of removed Jokers."""
    def entry(row):return dict(id=row.get('id'),name=row.get('name'),**base_value(row,config))
    acquired=[entry(row) for row in items]
    owned={row.get('id',f'owned-{i}'):row for i,row in enumerate(config.get('raw',{}).get('jokers',[]))}
    removed=[entry(owned[identity]) for identity in sales]
    gain=sum(row['value'] for row in acquired);loss=sum(row['value'] for row in removed)
    return dict(value=gain-loss,acquired_total=gain,removed_total=loss,acquired=acquired,removed=removed)


def native_growth(name):
    graph=load_graph()
    return graph['items'].get(name,{}).get('native_growth') if graph else None


def value_trace(config,prediction):
    """Ante-dependent native margins and declared growth, never an added bonus."""
    from .evaluate import horizon
    graph=load_graph();targets,source=horizon(config)
    values=prediction.get('horizon_mean_score_per_hand',[prediction['mean_score_per_played_hand']])
    hands=prediction.get('horizon_available_hands',[config['hands']]*len(values))
    return {'graph_id':graph['graph_id'] if graph else None,'ante':config['ante'],'target_source':source,
        'coverage_by_round':[score*h/target for score,h,target in zip(values,hands,targets)],
        'declared_growth':{r['name']:event_rules(r['name']) for r in config['jokers'] if event_rules(r['name'])},
        'formula':'native points × available hands / ante target; projected counters use declared events',
        'scope':'conditional model inputs; no fixed strength tier or hidden future information'}


def match_conditions(left,right,ops):
    lib=native_graph();fn=lib.buyer_policy_match
    fn.argtypes=[C.POINTER(C.c_double),C.POINTER(C.c_double),C.POINTER(C.c_int),C.c_int];fn.restype=C.c_int
    n=len(left)
    answer=fn((C.c_double*n)(*left),(C.c_double*n)(*right),(C.c_int*n)(*ops),n)
    if answer<0:raise ValueError('invalid native policy condition')
    return bool(answer)


@lru_cache(maxsize=256)
def _straight_probability(counts,total,draws,needed,shortcut):
    lib=native_graph();fn=lib.buyer_straight_probability
    fn.argtypes=[C.POINTER(C.c_int),C.c_int,C.c_int,C.c_int,C.c_int];fn.restype=C.c_double
    p=fn((C.c_int*13)(*counts),total,draws,needed,shortcut)
    if p<0:raise ValueError('invalid finite rank population')
    return p


def straight_probability(counts,total,draws,needed=5,shortcut=False):
    return _straight_probability(tuple(counts),total,draws,needed,bool(shortcut))


def pack_value(groups,slots,choices,*,showman=False,special=(0,0),forced=None):
    """Native exact order statistics for at most two uniform name categories."""
    if len(special)!=2:raise ValueError('two special utility values are required')
    values=[v for group in groups for v in group['values']]
    levels=sorted({v for v in values+list(special)+[g.get('fallback',0) for g in groups]+([forced] if forced is not None else []) if v>0})
    lib=native_graph();fn=lib.buyer_pack_value;ptr=C.POINTER(C.c_double)
    fn.argtypes=[ptr,C.POINTER(C.c_int),ptr,ptr,ptr,ptr,ptr,C.c_int,C.c_int,C.c_int,C.c_int,C.c_double,C.c_int,ptr,C.c_int,ptr,ptr];fn.restype=C.c_int
    arr=lambda xs:(C.c_double*len(xs))(*xs)
    output=(C.c_double*4)();tails=(C.c_double*len(levels))()
    okay=fn(arr(values),(C.c_int*len(groups))(*(len(g['values']) for g in groups)),arr([g['weight'] for g in groups]),
        arr([g.get('soul',0) for g in groups]),arr([g.get('hole',0) for g in groups]),arr(special),
        arr([g.get('fallback',0) for g in groups]),len(groups),slots,choices,bool(showman),forced or 0,forced is not None,
        arr(levels),len(levels),output,tails)
    if not okay:raise ValueError('invalid native pack population')
    return dict(expected_utility=output[0],probability_interesting=output[1],expected_choices_used=output[2],
        count_classes=int(output[3]),levels=levels,tail_choice_expectations=list(tails))
