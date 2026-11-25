"""Public item/resource connections and aggregated encounter probabilities.

Connections prioritize native evaluations; they never add a score bonus.
Only exact absence of a required public resource permits structural pruning.
An unobserved activation in sampled deals is not an impossibility proof.
"""
from collections import Counter
from copy import deepcopy
from math import comb, factorial
import json

from .model import ROOT, JOKERS, CONSUMABLES, RULES, ENCHANT

RELATIONS=json.loads((ROOT/'human_data/buyer/synergies.json').read_text())['relations']


def _raw_features(row):
    name=row.get('name');kind=row.get('kind')
    spec=row.get('engine') or JOKERS.get(name,{}).get('pairplay',{}).get('jocker',{})
    if not isinstance(spec,dict):spec={}
    effect=spec.get('effect','');result=set()
    if spec.get('hand'):result.add('hand:'+spec['hand'])
    if 'SUIT' in effect:result.add('suit:'+str(spec.get('level',0)))
    if 'RANK' in effect:
        result.update('rank:'+str(rank) for rank in spec.get('ranks',[]))
    if effect=='JOCKER_HELD_LEVEL_XMULT':result.add('rank:'+str(spec.get('level')))
    if 'HELD' in effect:result.add('held')
    if 'RETRIGGER' in effect:result.add('retrigger')
    if 'BLUEPRINT' in effect or 'BRAINSTORM' in effect:result.add('copy')
    if 'MONEY' in effect:result.add('money')
    if 'TAROT' in effect or kind=='Tarot':result.add('Tarot')
    if name=='Constellation' or kind=='Planet':result.add('Planet')
    if name in ('Hologram',) or kind=='Playing Card':result.add('cards_added')
    if effect=='JOCKER_DECK_CHIPS' or kind=='Playing Card':result.add('deck_count')
    profile=RULES['joker_profiles'].get(name,{})
    if profile.get('deck_scaling'):result.add(profile['deck_scaling']['enchant'])
    if profile.get('enhanced_threshold'):result.add('enhanced_count')
    if kind=='Playing Card' and row.get('enhancement_key') in ENCHANT:
        result.update((ENCHANT[row['enhancement_key']],'enhanced_count'))
    if 'CHIP' in effect or spec.get('chips'):result.add('chips')
    if 'MULT' in effect or spec.get('mult') or spec.get('xmult'):result.add('mult')
    if kind=='Planet':
        hand=CONSUMABLES.get(name,{}).get('pairplay',{}).get('item',{}).get('hand')
        if hand:result.add('hand:'+hand)
    operation=RULES['tarot_transforms'].get(name,{})
    if operation.get('op')=='suit':result.add('suit:'+str(operation['value']))
    if operation.get('op')=='enhance':result.add(operation['value'])
    return result


def features(row):
    from .graph import known_features
    compiled=known_features(row)
    return _raw_features(row) if compiled is None else compiled


def _links(first,second,a,b):
    reasons=[]
    for row in RELATIONS:
        if (row['source']==first.get('name') and row['target']==second.get('name') or
            row['source']==second.get('name') and row['target']==first.get('name')):
            reasons.append(row['relation'])
    from .context_graph import structural_links
    reasons.extend(structural_links(first, second))
    if ('copy' in a or 'copy' in b) and str(first.get('kind', 'Joker')).lower() == 'joker' and str(second.get('kind', 'Joker')).lower() == 'joker':
        reasons.append('native copy/order interaction')
    return sorted(set(reasons))


def links(first,second):
    from .graph import known_edges
    compiled=known_edges(first,second)
    return _links(first,second,features(first),features(second)) if compiled is None else compiled


def interaction(first,second,config):
    """Signed scheduling weight; the native C score remains the decision value."""
    reasons=links(first,second)
    from .graph import editor_edge
    edited=editor_edge(first.get('name',''),second.get('name',''),config)
    if edited:
        from .policies import valuation_weight
        polarity=edited['polarity'];formula=edited['formula']
        raw=(abs(formula['base']) + formula.get('per_ante',0.0)*max(0,config.get('ante',1)-1)
             + formula.get('per_100_money',0.0)*max(0,config.get('money',0))/100.0)
        magnitude=max(0.0,min(5.0,raw))
        if edited.get('conditions'):
            from .policies import match,facts
            source=first if first.get('name')==edited['source'] else second
            if not match(edited['conditions'],facts({**source,'cost':source.get('cost',0)},config)):magnitude=0
        reasons=sorted(set(reasons+[edited.get('reason') or 'manual graph relation']))
        magnitude*=valuation_weight(config,'synergy_weight')
    else:
        from .context_graph import interaction as contextual_interaction
        signed,trace=contextual_interaction(first,second,config)
        reasons=sorted(set(reasons+[term["channel"] for term in trace]))
        polarity='repel' if signed<0 else 'attract'
        magnitude=abs(signed)
    signed=magnitude if polarity=='attract' else -magnitude
    return signed,reasons,polarity


def priority(row,config):
    from .context_graph import intrinsic
    from .policies import current
    own=intrinsic(row,config)
    edges=[];weight=own['growth_strength']*current(config)['growth']['weight']+own['base_value']['value']
    for owned in config['jokers']:
        strength,reasons,polarity=interaction(row,owned,config)
        if reasons:
            edges.append({'with':owned['name'],'reasons':reasons,
                          'polarity':polarity,'strength':strength})
            weight+=strength
    counts=Counter(c.level for c in config['deck'] if c.enchant!='ENCHANT_STONE')
    suits=Counter(c.nipe for c in config['deck'] if c.enchant!='ENCHANT_STONE')
    resources=[]
    for feature in sorted(features(row)):
        if feature.startswith('rank:'):resources.append({'feature':feature,'count':counts[int(feature[5:])]})
        if feature.startswith('suit:'):resources.append({'feature':feature,'count':suits[int(feature[5:])]})
    return (round(weight,6),sum(r['count'] for r in resources)),edges,resources


def pair_priority(first,second,config):
    return interaction(first,second,config)[0]


class PriorityCache:
    """Content-keyed, analysis-local scheduling potentials, never score bounds."""
    def __init__(self):self.entries={};self.pairs={};self.hits=0;self.misses=0

    def _key(self,rows,config):
        from .history import configuration_version
        inputs={k:config.get(k) for k in ('deck','jokers','hand_size','hands','discards','ante','money','cash_floor',
            'tarot_usage','next_kind','graph_hand_probabilities','graph_component_references','selected_items')}
        inputs['runtime_version']=config.get('_runtime',{}).get('version')
        inputs['manual_edges']=config.get('_graph_edits')
        inputs['final_ante']=config.get('options',{}).get('final_ante',8)
        inputs['generation']=config.get('raw',{}).get('generation',config.get('analysis',{}).get('generation',{}))
        return configuration_version({'rows':rows,'context':inputs})

    def priority(self,row,config):
        key=self._key([row],config)
        if key in self.entries:self.hits+=1
        else:
            self.misses+=1
            self.entries[key]={'cache_key':key,'id':row.get('id'),'name':row.get('name'),'ante':config.get('ante'),
                               'money':config.get('money'),'value':priority(row,config)}
        return deepcopy(self.entries[key]['value'])

    def pair(self,a,b,config):
        key=self._key(sorted([a,b],key=lambda r:str(r.get('id',r.get('name')))),config)
        if key in self.pairs:self.hits+=1
        else:self.misses+=1;self.pairs[key]=pair_priority(a,b,config)
        return self.pairs[key]

    def snapshot(self):
        return {'hits':self.hits,'misses':self.misses,'pair_entries':len(self.pairs),
                'entries':[{'cache_key':r['cache_key'],'id':r['id'],'name':r['name'],'ante':r['ante'],'money':r['money'],
                            'schedule_priority':list(r['value'][0])} for r in self.entries.values()],
                'scope':'scheduling potential; not a certified solution bound'}


def favorable_encounter(groups,slots,*,replacement=False):
    """Exact no-hit mass for fixed category rates and uniform item pools.

    Each group has its per-draw probability and one favorable-variant
    probability per item. Name exclusion within a category is represented by
    elementary symmetric means, so 1-(1-p)^n is NOT used for dependent draws.
    Empty-pool fallback requires a separate model and is rejected here.
    """
    if type(slots) is not int or slots<0:raise ValueError('invalid slots')
    if abs(sum(g['weight'] for g in groups)-1)>1e-8:raise ValueError('incomplete category mass')
    if replacement:
        p=sum(g['weight']*sum(g['favorable'])/len(g['favorable']) for g in groups if g['weight'])
        return 1-(1-p)**slots
    coeff=[1.0]+[0.0]*slots
    for group in groups:
        weight=group['weight'];q=[1-p for p in group['favorable']]
        if any(not 0<=p<=1 for p in group['favorable']):raise ValueError('invalid favorable variant mass')
        if not weight:continue
        if len(q)<slots:raise ValueError('small pool needs conditional fallback model')
        elementary=[1.0]+[0.0]*slots
        for miss in q:
            for k in range(slots,0,-1):elementary[k]+=elementary[k-1]*miss
        polynomial=[weight**k*elementary[k]/comb(len(q),k)/factorial(k) for k in range(slots+1)]
        coeff=[sum(coeff[i]*polynomial[k-i] for i in range(k+1)) for k in range(slots+1)]
    return max(0,min(1,1-factorial(slots)*coeff[slots]))


def graph_report(config,offers,*,cache=None):
    nodes=[]
    for row in offers:
        score,edges,resources=cache.priority(row,config) if cache is not None else priority(row,config)
        nodes.append({'id':row['id'],'name':row.get('name'),'schedule_priority':score,
                      'connections':edges,'public_resources':resources})
    from .context_graph import context
    return {'context':context(config),'nodes':nodes,'evaluation':'C responses on shared public deals',
            'priority':'signed attraction/repulsion and public resources schedule native evaluations; C decides value',
            'suppression':'identical native inputs are reused; no sampled-zero effect is declared impossible',
            'scope':'declared connections schedule work; they are not additive score bonuses'}
