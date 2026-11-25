"""Graph-first Buyer: native checks for observed actions, aggregate market value.

Unseen items use labelled graph estimates, not fabricated native poker scores.
The public generation model remains the source of category/rarity probabilities.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from itertools import combinations, product
from math import log, log1p, exp, isfinite, comb
import json

import derrisor as d
from .model import ROOT, RULES, JOKERS, CONSUMABLES, HANDS, Unsupported, candidate, copy_config
from .graph import load_graph
from .context_graph import context, mechanics, intrinsic, interaction, contributions
from .response import ResponseEvaluator
from .history import configuration_version

DATA=json.loads((ROOT/'human_data/buyer/fast_graph.json').read_text())
PERSISTENT={'tarots_used','planets_used','cards_added','cards_sold','enhancements','stone_added',
            'steel_added','glass_destroyed','probability:chance_growth','blinds_skipped'}


def native_config(config):
    """Same engine/current-deal sampling, one observed blind, no future-use tree."""
    result=copy_config(config)
    result['options']={**config['options'],'model':'graph-v3','max_rounds':1,'future_targets':[config['target']],
                       'future_tarot_growth':False}
    return result


class Graph:
    def __init__(self,config,baseline,*,market=True):
        self.config=config;self.baseline=baseline;self.graph=load_graph();self.meta_cache={};self.edge_cache={};self.estimate_cache={}
        if self.graph is None:raise Unsupported('compiled graph unavailable')
        self.ctx=context(config);full_rounds=self.ctx['rounds']
        self.ctx['rounds']=min(full_rounds,config['options'].get('max_rounds',24))
        for field in ('tarots_available','planets_available'):self.ctx[field]*=self.ctx['rounds']/full_rounds
        refs=baseline.get('native_component_means',{})
        self.ctx['normalizers']={**self.ctx['normalizers'],**{k:max(v,1e-9) for k,v in refs.items()}}
        self.ctx['hand_probabilities']=(baseline.get('hand_formation') or {}).get('probabilities',config.get('graph_hand_probabilities',{}))
        self.ctx['expected_scored_cards']=baseline.get('expected_scored_card_count',self.ctx['scored_cards'])
        self.ctx['scored_count_distribution']=baseline.get('scored_card_count_distribution',{})
        if 'expected_suit_processings' in baseline:self.ctx['suit_processings']=baseline['expected_suit_processings']
        played=baseline.get('played_hand_frequency',{});total=sum(played.values())
        self.frequencies={HANDS.get(k,k):v/total for k,v in played.items()} if total else self.ctx['hand_probabilities']
        self.progress_ctx=dict(self.ctx,hands=baseline.get('expected_hands_used_next_blind',config['hands']))
        rounds=self.ctx['rounds'];kind=('Small','Big','Boss').index(config['next_kind']) if config['next_kind'] in ('Small','Big','Boss') else 0
        rewards=sum(config['economy'].get('reward_by_kind',{}).get(('Small','Big','Boss')[(kind+t)%3],0) for t in range(rounds))
        passive=sum(RULES['joker_profiles'].get(r.get('name'),{}).get('income_per_round',0) for r in config['jokers'] if not r.get('debuffed'))
        rent=config['economy'].get('rental_rate',3)*sum(bool(r.get('rental')) for r in config['jokers'])
        income=rounds*(baseline.get('expected_unused_hand_income',0)+baseline.get('next_interest',0)+passive-rent)+rewards
        self.conditional_wealth=config['money']+income
        moment=baseline.get('expected_unused_hand_income',0)+baseline.get('next_interest',0)+passive-rent
        before_final=sum(config['economy'].get('reward_by_kind',{}).get(('Small','Big','Boss')[(kind+t)%3],0) for t in range(max(0,rounds-1)))
        self.progress_ctx['spendable_cash']=max(0,config['money']+max(0,rounds-1)*moment+before_final-config['cash_floor'])
        for name in ('tarots_available','planets_available'):self.progress_ctx[name]*=max(0,rounds-1)/rounds
        self.progress_ctx['hand_probabilities']=self.frequencies
        from .market import generation,_catalog,_showman
        from .probability import item_distribution
        self.generation={};self.distribution={};self.showman=_showman(config)
        try:
            if not market:raise Unsupported('local combination context')
            self.generation=generation(config,reroll=True)
            self.distribution=item_distribution(_catalog(),self.generation,owned=[r.get('name') for r in config['jokers']+config['raw'].get('consumables',[])],showman=self.showman,played_hands=[HANDS.get(h,h) for h in config['analysis'].get('played_hand_types',[])])
        except (Unsupported,ValueError):pass
        if not self.generation.get('weights'):
            self.progress_ctx['tarots_available']=0;self.progress_ctx['planets_available']=0
        self.calls=Counter();self.ablations={}

    def meta(self,row):
        key=configuration_version({k:v for k,v in row.items() if k not in ('id','cost','sell_value','index','area','highlighted','shop_area')})
        if key not in self.meta_cache:
            node=self.graph['items'].get(row.get('name'),{})
            self.meta_cache[key]=(mechanics(row) if row.get('engine') is not None or row.get('visible_properties') or row.get('_values') or row.get('debuffed') else node.get('mechanics') or mechanics(row))
        return self.meta_cache[key]

    def edge(self,a,b,*,persistent=False):
        # Context is prepared once, not rebuilt from the deck for every edge.
        ak=configuration_version({k:v for k,v in a.items() if k not in ('id','cost','index','area','shop_area')})
        bk=configuration_version({k:v for k,v in b.items() if k not in ('id','cost','index','area','shop_area')})
        key=(ak,bk,persistent)
        if key in self.edge_cache:self.calls['edge_hits']+=1;return self.edge_cache[key]
        rows=list(self.config['jokers'])
        for row in (a,b):
            if row.get('kind','Joker')=='Joker' and not any(r.get('id',r['name'])==row.get('id',row['name']) for r in rows):rows.append(row)
        lifetime=min(self.lifetime(a),self.lifetime(b))-(1 if persistent else 0)
        if lifetime<=0:return 0.0,[]
        ctx=dict(self.progress_ctx,joker_count=len(rows),rounds=lifetime)
        fraction=max(0,lifetime-(0 if persistent else 1))/max(1,self.ctx['rounds']-1)
        for name in ('tarots_available','planets_available'):ctx[name]*=fraction
        combined=dict(self.config,jokers=rows)
        _,terms=interaction(a,b,self.config,prepared=(combined,ctx,self.meta(a),self.meta(b)))
        terms=[t for t in terms if t['channel']!='free_pack' and not t['channel'].startswith('algebra:') and
               (not persistent or t['channel'] in PERSISTENT or t['channel'].startswith(('access:','free_','removes:')))]
        for source,target in ((a,b),(b,a)):
            if self.meta(source).get('native_spec',{}).get('effect') in ('JOCKER_BLUEPRINT','JOCKER_BRAINSTORM'):
                known=self.ablations.get(target.get('id'))
                if known and not known.get('unavailable'):
                    terms=[t for t in terms if not (t['channel']=='native_copy' and t.get('source')==source['name'])]
                    if not persistent:
                        gain=log1p(max(0,1-exp(-known['loss'])))
                        terms.append({'source':source['name'],'target':target['name'],'channel':'native_copy',
                            'strength':gain,'formula':'log1p(native contribution fraction from the owned-item deletion response)',
                            'condition':'Eligible copy position and compatibility are checked natively when the item is observed.'})
        result=(sum(t['strength'] for t in terms),terms);self.edge_cache[key]=result;self.calls['edge_calculations']+=1
        return result

    def lifetime(self,row):
        if row.get('debuffed') or row.get('_expired'):return 0
        return min(self.ctx['rounds'],max(0,row.get('perish_tally',5))) if row.get('perishable') else self.ctx['rounds']

    def progression(self,row,rows=None,cash_delta=0):
        remaining=self.lifetime(row)-1
        if remaining<=0:return {'strength':0,'terms':[]}
        ctx=dict(self.progress_ctx,rounds=remaining)
        ctx['spendable_cash']=max(0,ctx['spendable_cash']+cash_delta)
        for name in ('tarots_available','planets_available'):ctx[name]*=remaining/max(1,self.ctx['rounds']-1)
        index=('Small','Big','Boss').index(self.config['next_kind']) if self.config['next_kind'] in ('Small','Big','Boss') else 0
        ctx['skip_opportunities']=sum((index+t)%3!=2 for t in range(1,remaining+1))
        return intrinsic(row,{**self.config,'jokers':rows if rows is not None else self.config['jokers'],'graph_hand_probabilities':self.config.get('graph_hand_probabilities') or self.ctx['hand_probabilities']},prepared=(ctx,self.meta(row)))

    def growth(self,rows,cash_delta=0):
        own=[];edges=[]
        for row in rows:
            detail=self.progression(row,rows,cash_delta)
            terms=[t for t in detail['terms'] if t['unit'] in ('chips','mult','xmult','hand_levels')]
            own.append({'name':row['name'],'strength':sum(t['strength'] for t in terms),'terms':terms})
        for a,b in combinations(rows,2):
            strength,terms=self.edge(a,b,persistent=True)
            if terms:edges.append({'source':a['name'],'target':b['name'],'strength':strength,'terms':terms})
        return sum(r['strength'] for r in own+edges),{'nodes':own,'edges':edges}

    def future(self,rows,cash_delta=0):
        from .pricing import ordinary_cost
        owned={r['name'] for r in rows};rounds=max(0,self.ctx['rounds']-1);slots=self.generation.get('slots_per_reroll',0)
        if not rounds or not slots:return 0,[]
        options=[]
        for name,p in self.distribution.get('individual',{}).items():
            node=self.graph['items'].get(name)
            if p<=0 or name in owned or not node or node.get('native_unsupported'):continue
            if not any(self.graph['edges'].get(row['name'],{}).get(name) for row in rows):continue
            kind=node['kind']
            try:price=ordinary_cost(self.config,name,kind)
            except ValueError:continue
            if price>max(0,self.progress_ctx['spendable_cash']+cash_delta):continue
            if kind=='Joker' and len(rows)>=self.config['joker_limit'] and sum(not r.get('eternal') for r in rows)<2:continue
            partner={'id':'future:'+name,'name':name,'kind':kind,'cost':price}
            terms=[];strength=0;pieces=[]
            for row in rows:
                value,evidence=self.edge(row,partner)
                # Algebra alone is not evidence of persistent growth or a specific synergy.
                strength+=max(0,value);terms.extend(evidence);pieces.append((max(0,value),min(rounds,max(0,self.lifetime(row)-1))))
            if strength<=0:continue
            group=node.get('rarity') or node.get('mechanics',{}).get('rarity') if kind=='Joker' else kind
            population=self.distribution.get('pool_sizes',{}).get(group,0)
            exact_row=not self.showman and population>=slots
            hit=min(1,slots*p) if exact_row else 1-(1-p)**slots
            weighted=sum(value*sum((1-hit)**(t-1)*hit*(lifetime-t+1)/(rounds+1) for t in range(1,lifetime+1)) for value,lifetime in pieces)
            if weighted<=0:continue
            exposure=weighted/strength
            deadline=max(lifetime for value,lifetime in pieces if value>0)
            options.append({'name':name,'rarity':node.get('mechanics',{}).get('rarity'),'probability_per_slot':p,
                'probability_before_end':1-(1-hit)**deadline,'remaining_exposure':exposure,'price':price,
                'value':exposure*strength,'connection_strength':strength,
                'availability_model':'uniform public group without replacement per row' if exact_row else 'independent-row approximation',
                'channels':sorted({t['channel'] for t in terms})})
        options.sort(key=lambda r:r['value'],reverse=True)
        # One best future connection, rather than assuming all partners are owned.
        return (options[0]['value'] if options else 0),options

    def continuation(self,rows,cash_delta=0):
        growth,trace=self.growth(rows,cash_delta);option,partners=self.future(rows,cash_delta)
        return growth+option,{'progression':trace,'progression_value':growth,'future_connection_value':option,
                             'future_partners':partners,'conditional_funding':max(0,self.progress_ctx['spendable_cash']+cash_delta),'cash_change_since_baseline':cash_delta}

    def standalone(self,row,refs=None):
        meta=self.meta(row);plain={**meta,'progression':[]};signals=contributions(plain,self.ctx)
        if row.get('kind')=='Planet':
            hand=CONSUMABLES.get(row.get('name'),{}).get('pairplay',{}).get('item',{}).get('hand')
            delta=self.graph.get('planet_responses',{}).get(hand,{})
            f=self.frequencies.get(hand,self.ctx['hand_probabilities'].get(hand,0))
            if hand=='STRAIGHT_FLUSH':f+=self.frequencies.get('ROYAL_FLUSH',0)
            signals={unit:f*delta.get(unit,0) for unit in ('chips','mult')}
        if row.get('kind')=='Tarot' and meta.get('contributions'):
            operation=RULES['tarot_transforms'].get(row['name'],{})
            factor=min(len(self.config['deck']),operation.get('count',1))*self.ctx['scored_cards']/self.ctx['deck_size']
            signals={unit:value*factor for unit,value in signals.items()}
        spec=meta.get('native_spec',{});effect=spec.get('effect','')
        moment=DATA.get('effect_moments',{}).get(effect)
        if moment and moment.get('field'):
            signals[moment['unit']]=signals.get(moment['unit'],0)+spec.get(moment['field'],0)*moment['factor']
        elif moment and effect=='JOCKER_RAISED_FIST':
            counts=self.ctx['rank_counts'];n=sum(counts.values());h=min(n,max(0,self.ctx['hand_size']-self.ctx['scored_cards']))
            if h:
                remaining=n;mean=0.0;denominator=comb(n,h)
                for rank in sorted(counts):
                    after=remaining-counts[rank]
                    probability=((comb(remaining,h) if remaining>=h else 0)-(comb(after,h) if after>=h else 0))/denominator
                    mean+=probability*(11 if rank==14 else min(rank,10));remaining=after
                signals['mult']=signals.get('mult',0)+moment['factor']*mean
        if effect.startswith('JOCKER_CONTAINS_'):
            hand=meta.get('native_spec',{}).get('hand','HIGH_CARD');f=self.ctx['hand_probabilities'].get(hand,0)
            signals={unit:value*f for unit,value in signals.items()}
        edition=str(row.get('edition_key','')).removeprefix('e_')
        for unit,value in DATA['edition_components'].get(edition,{}).items():signals[unit]=signals.get(unit,0)+value
        return sum(log1p(max(0,v)/(refs or self.ctx['normalizers']).get(unit,1)) for unit,v in signals.items() if unit in ('chips','mult','xmult'))

    def estimate(self,row,*,pack=False):
        """Best legal graph-only singleton, including a possible replacement sale."""
        from .market import _offer_key
        key=(_offer_key(row),pack)
        if key in self.estimate_cache:self.calls['estimate_hits']+=1;return self.estimate_cache[key]
        value=dict(row);value.setdefault('id','graph:'+configuration_version(value));kind=value.get('kind')
        if pack:value.update(cost=0,_pack_use=True)
        node=self.graph['items'].get(value.get('name'))
        if node and node.get('native_unsupported') and kind!='Playing Card' and not value.get('_liquidate'):
            result={'gain':0.0,'cash_delta':0,'cost':0,'row':value,'sell':None,'supported':False}
            if value.get('cost')==0 and kind=='Joker':
                try:
                    from .model import liquidation
                    changed=liquidation(self.config,value)
                    result.update(cash_delta=changed['money']-self.config['money'],row={**value,'_liquidate':True},supported=True)
                except (Unsupported,ValueError):pass
            self.estimate_cache[key]=result;return result
        best={'gain':0.0,'cash_delta':0,'cost':0,'row':value,'sell':None,'supported':False};legal=[]
        alternatives=[None]+[r['id'] for r in self.config['jokers'] if not r.get('eternal')] if kind=='Joker' else [None]
        for sell in alternatives:
            try:
                changed=candidate(self.config,value,sell=sell)
            except (Unsupported,d.Error,ValueError,TypeError,KeyError):continue
            ablation=self.ablations.get(sell) if sell is not None else None
            if ablation and ablation.get('unavailable'):continue
            from .random_consumables import value as random_value
            gain=random_value(self,value)["gain"]+self.standalone(value,ablation.get('references') if ablation else None)
            own=self.progression(value)
            gain+=sum(t['strength'] for t in own['terms'] if t['unit'] in ('chips','mult','xmult','hand_levels'))
            kept=[r for r in self.config['jokers'] if r['id']!=sell]
            gain+=sum(self.edge(value,r)[0] for r in kept)
            if sell is not None:
                sold=next(r for r in self.config['jokers'] if r['id']==sell)
                detail=self.progression(sold)
                gain-=(ablation['loss'] if ablation else self.standalone(sold))+sum(t['strength'] for t in detail['terms'] if t['unit'] in ('chips','mult','xmult','hand_levels'))
                gain-=sum(self.edge(sold,r,persistent=bool(ablation))[0] for r in kept)
            result={'gain':gain,'cash_delta':changed['money']-self.config['money'],'cost':changed.get('prices_paid',{}).get(value['id'],value['cost']),
                    'row':value,'sell':sell,'supported':True}
            legal.append(result)
            if not best['supported'] or (gain,result['cash_delta'])>(best['gain'],best['cash_delta']):best=result
        best={**best,'alternatives':legal}
        self.estimate_cache[key]=best;self.calls['estimated_items']+=1
        return best

    def choose(self,rows,*,choices=None,pack=False):
        """All feasible singleton/pair seeds, then graph greedy continuation.

        Each step shares the wallet/slots and applies real price/resource
        rules. These are item combinations, never future card/hand states.
        """
        choices=len(rows) if choices is None else choices;best=(0.0,0,[])
        initial={r['id'] for r in self.config['jokers']}
        def alternatives(graph,row):
            estimate=graph.estimate(row,pack=pack)
            legal=estimate.get('alternatives',[estimate] if estimate['supported'] else [])
            return [{**r,'row':{**r['row'],'id':row.get('id',r['row']['id'])}} for r in legal
                    if r['sell'] is None or r['sell'] in initial]
        def apply(current,item):return candidate(current,item['row'],sell=item['sell'])
        def local(current):
            g=Graph(current,self.baseline,market=False)
            for name in ('tarots_available','planets_available'):
                g.progress_ctx[name]=self.progress_ctx[name]
            g.ablations={key:value for key,value in self.ablations.items() if any(r['id']==key for r in current['jokers'])}
            return g
        for row in rows:
            for first in alternatives(self,row):
                try:current=apply(self.config,first)
                except (Unsupported,d.Error,ValueError,TypeError,KeyError):continue
                result=(first['gain'],current['money']-self.config['money'],[first])
                if result[:2]>best[:2]:best=result
                if choices<2:continue
                g=local(current)
                for other in rows:
                    if other['id']==row['id']:continue
                    for second in alternatives(g,other):
                        try:changed=apply(current,second)
                        except (Unsupported,d.Error,ValueError,TypeError,KeyError):continue
                        result=(first['gain']+second['gain'],changed['money']-self.config['money'],[first,second])
                        if result[:2]>best[:2]:best=result
        while best[2] and len(best[2])<choices:
            current=copy_config(self.config)
            for item in best[2]:current=apply(current,item)
            g=local(current);used={r['row']['id'] for r in best[2]};extension=None
            for row in rows:
                if row['id'] in used:continue
                for item in alternatives(g,row):
                    try:changed=apply(current,item)
                    except (Unsupported,d.Error,ValueError,TypeError,KeyError):continue
                    result=(best[0]+item['gain'],changed['money']-self.config['money'],best[2]+[item])
                    if result[:2]>best[:2] and (extension is None or result[:2]>extension[:2]):extension=result
            if extension is None:break
            best=extension
        return best


def measure_owned(graph,evaluator):
    """One native deletion response per known owned Joker; no unseen items."""
    from .response import _effect_key
    from .model import hand_shift,shift_round_resources,is_negative
    cache=getattr(evaluator,'owned_response_cache',None)
    if cache is None:cache={};evaluator.owned_response_cache=cache
    context=_effect_key(graph.config)
    if not context['cash_sensitive']:context['money']=0
    key=configuration_version(context)
    if key not in cache:
        rows=[]
        for old in graph.config['jokers']:
            changed=copy_config(graph.config);changed['jokers']=[r for r in changed['jokers'] if r['id']!=old['id']]
            changed['hand_size']-=hand_shift(old);shift_round_resources(changed,old,-1)
            if is_negative(old):changed['joker_limit']-=1
            if old.get('name')=='Credit Card' and not old.get('debuffed'):changed['cash_floor']+=20
            try:
                prediction=evaluator.evaluate(native_config(changed),formation=False)
                loss=log(max(graph.baseline['mean_score_per_played_hand'],1e-12)/max(prediction['mean_score_per_played_hand'],1e-12))
                rows.append({'name':old['name'],'loss':loss,'references':{k:max(v,1e-9) for k,v in prediction.get('native_component_means',{}).items()},
                             'native_points_without':prediction['mean_score_per_played_hand']})
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:rows.append({'name':old['name'],'unavailable':str(error)})
        cache[key]=rows;evaluator.suppressed['owned_native_ablation_queries']+=len(rows)
    else:evaluator.suppressed['owned_native_ablation_cache_hits']+=1
    graph.ablations={r['id']:{**value,'name':r['name']} for r,value in zip(graph.config['jokers'],cache[key])}
    graph.edge_cache.clear()
    graph.estimate_cache.clear()
    return graph.ablations


def attach_priority(plan,config,baseline,graph,base_value):
    p=plan['prediction'];value,trace=graph.continuation(config['jokers'],config['money']-graph.config['money'])
    current=log(max(p['mean_score_per_played_hand'],1e-12)/max(baseline['mean_score_per_played_hand'],1e-12))
    raw_current=current
    new_jokers=[r for r in config['jokers'] if r['id'] in {item['id'] for item in plan['items']} ]
    if new_jokers and any(r.get('perishable') for r in new_jokers):
        lifetime=min(graph.lifetime(r) for r in new_jokers)/max(1,graph.ctx['rounds'])
        current=min(current,0)+max(current,0)*lifetime
    estimate=p.get('graph_expected_gain',0)
    total=current+value-base_value+estimate
    repair=baseline.get('model_clear_probability_interval',[0,0])[1]==0
    if repair:total=current+estimate
    total+=plan.get('policy_base_value',0)
    cash=p.get('graph_expected_cash_delta',0)
    wealth=graph.conditional_wealth+cash+sum(r.get('sell_value',0) for r in config['jokers'] if not r.get('eternal'))
    plan['graph_value']={'native_log_response':current,'raw_native_log_response':raw_current,'continuation_delta':value-base_value,'market_gain':estimate,
                         'total':total,'repair_mode':repair,'scope':'conditional structural estimate, not native points or a run win rate',**trace}
    plan['selection_priority']=[p.get('model_clear_probability_interval',[0])[0] if repair else p['clear_probability_interval'][0],total,p.get('model_clear_probability_interval',[0])[0],wealth,
                                -plan['net_cost'],-len(plan['items']),p['mean_score_per_played_hand'],plan['plan_id']]
    boss=p.get('announced_boss_guard')
    if boss:
        plan['selection_priority'][1:1]=[boss['model_clear_probability'],boss['mean_native_points_per_deal']]
        plan['announced_boss_guard']=boss
    impossible=(p['maximum_modelled_round_score']<config['target'] and baseline.get('model_clear_probability_interval',[0,0])[1]>0)
    plan['native_eligible']=not impossible;plan['dominated']=impossible
    if impossible:plan['guard_reason']='No sampled current response can reach the target with available hands; baseline can.'
    return plan


def single_expectation(graph,options,slots):
    """Exact E[max positive classified singleton] for uniform public groups.

    This integrates rarity/edition variants that a small synthetic batch may
    never draw. Unclassified outcomes stay zero in this classified event only.
    """
    from .connections import favorable_encounter
    groups={};levels=set();known=0.0;classified=[]
    for row,p in options:
        if not p:continue
        if row is None:
            group=groups.setdefault(('unclassified',),{})
            for i in range(slots):group['unclassified:'+str(i)]=(p/slots,0.0)
            continue
        estimate=graph.estimate(row);gain=max(0,estimate['gain']) if estimate['supported'] else 0
        if estimate['supported']:known+=p
        group_key=(row['kind'],JOKERS.get(row['name'],{}).get('rarity','ordinary'))
        variants=groups.setdefault(group_key,{})
        variants.setdefault(row['name'],[]).append((p,gain))
        if gain>0:levels.add(gain)
        classified.append({'name':row['name'],'kind':row['kind'],'cost':row['cost'],'probability_per_slot':p,
                           'graph_gain':gain,'supported':estimate['supported'],'sell_id':estimate['sell']})
    def chance(threshold):
        inputs=[]
        for names in groups.values():
            values=[];weights=[]
            for value in names.values():
                if isinstance(value,tuple):p,gain=value;values.append(0.0);weights.append(p)
                else:
                    p=sum(w for w,_ in value);weights.append(p)
                    values.append(sum(w for w,g in value if g>=threshold)/p)
            if max(weights)-min(weights)>1e-9:raise ValueError('nonuniform group; use the conditional layout estimator')
            if len(values)<slots and not graph.showman:
                if any(values):raise ValueError('pool exhaustion needs the conditional layout estimator')
                values=[0.0]*slots
            inputs.append({'weight':sum(weights),'favorable':values})
        return favorable_encounter(inputs,slots,replacement=graph.showman)
    previous=expected=0.0;hit=0.0
    for level in sorted(levels):
        probability=chance(level);expected+=(level-previous)*probability;previous=level
        if hit==0:hit=probability
    return {'expected_gain':expected,'probability':hit,'classified_mass':known,
            'unclassified_mass':max(0,1-known),'exact_for_classified_event':True},classified


def mark_frontier(plans):
    """Pareto labels retain separate survival, graph and dollar dimensions."""
    for plan in plans:
        dimensions=6 if plan.get('announced_boss_guard') else 4
        vector=plan['selection_priority'][:dimensions]
        plan['dominated']=not plan['native_eligible'] or any(
            other is not plan and other['native_eligible'] and
            all(a>=b for a,b in zip(other['selection_priority'][:dimensions],vector)) and
            any(a>b for a,b in zip(other['selection_priority'][:dimensions],vector)) for other in plans)


def forecast(config,evaluator,baseline,*,offer=None,shop_tags=None):
    from .market import worlds,pack_spec,generation,_options,apply_shop_tags,_offer_key
    pack=offer is not None
    if pack:
        spec=pack_spec(offer);slots=spec['size'];choices=spec['choose'];cost=offer['cost']
        if spec['kind']=='Celestial' and any(r.get('name')=='Astronomer' and not r.get('debuffed') for r in config['jokers']):cost=0
    else:
        spec=None;slots=generation(config,reroll=shop_tags is None).get('slots_per_reroll');choices=None
        cost=0 if shop_tags is not None else config['analysis'].get('reroll_cost')
        if shop_tags is None and 'max_rerolls_per_shop' in config['options'] and config['options'].get('rerolls_used',0)>=config['options']['max_rerolls_per_shop']:
            raise Unsupported('explicit user reroll limit reached')
    if type(slots) is not int or not 1<=slots<=8 or type(cost) is not int or cost<0:raise Unsupported('invalid public market size/cost')
    if config['money']-cost<config['cash_floor']:raise Unsupported('market action is unaffordable')
    paid=copy_config(config);paid['money']-=cost
    floor=evaluator.evaluate(native_config(paid),formation=False)
    graph=Graph(paid,floor);measure_owned(graph,evaluator);layouts,exact=worlds(config,slots=slots,pack_kind=spec['kind'] if pack else None)
    values=[];selected=Counter();spent=sales=cash_change=0.0;chance=0.0
    for index,(rows,p) in enumerate(layouts):
        if shop_tags:rows,_,_=apply_shop_tags(config,rows,shop_tags)
        gain,cash,items=graph.choose(rows,choices=choices,pack=pack)
        singleton=max((max(0,graph.estimate(row,pack=pack)['gain']) for row in rows),default=0)
        values.append((gain,singleton,p));cash_change+=p*cash;chance+=p*bool(items)
        spent+=p*sum(r['cost'] for r in items);sales+=p*sum(next((j.get('sell_value',0) for j in paid['jokers'] if j['id']==r['sell']),0) for r in items)
        for r in items:selected[r['row']['name']]+=p
        callback=getattr(evaluator,'on_progress',None)
        if callback is not None:callback({'stage':'market_layout','layout_index':index+1,'layout_count':len(layouts),
            'items':[r['name'] for r in rows],'forecast':offer['name'] if pack else 'reroll','cost':cost,'graph_only':True})
    total=sum(p for _,_,p in values);expected=sum(g*p for g,_,p in values)/total
    classified=[];encounter=None;correction=0.0
    if not pack and shop_tags is None:
        try:
            encounter,classified=single_expectation(graph,_options(config,generation(config,reroll=True),[]),slots)
            # Control variate: exact singleton contribution + sampled joint surplus.
            correction=encounter['expected_gain']-sum(s*p for _,s,p in values)/total
            expected=max(0,expected+correction)
        except (ValueError,Unsupported,KeyError) as error:encounter={'status':'conditional_layout_estimate','reason':str(error)}
    prediction=deepcopy(floor)
    prediction.update(graph_expected_gain=expected,graph_expected_cash_delta=cash_change/total,
        offer_distribution_exact=exact,offer_scenarios=len(values),graph_singleton_correction=correction,
        forecast_scope='native paid-current-build floor; unknown offer upside is a structural graph estimate')
    # Costs are real model dollars, never converted to native score or survival.
    prediction['terminal_cash']+=cash_change/total;prediction['terminal_liquidation_wealth']+=cash_change/total
    evaluator.suppressed['hypothetical_native_forecasts_avoided']+=sum(len(rows) for rows,_ in layouts)
    return {'status':'evaluated','model':'graph-fast','cost':cost,'slots':slots,'choices':choices,'prediction':prediction,
        'graph_expected_gain':expected,'graph_singleton_correction':correction,'graph_statistics':dict(graph.calls),
        'favorable_encounter':encounter,'classified_item_cache':classified,
        'selected_items_expected_count':{k:v/total for k,v in selected.items()},'probability_any_purchase':chance/total,
        'expected_total_spend':cost+spent/total,'expected_sale_income':sales/total,'expected_net_spend':cost+(spent-sales)/total,
        'excluded_choices':{},'renewed_areas':[] if pack else ['jokers'],'retained_areas':[] if pack else ['boosters','vouchers','consumables'],
        'scope':'graph greedy plus connected-pair seeds; public generation; no native evaluation of unseen item layouts',
        'mandatory_interest_reserve':0}


def analyze(config,*,on_progress=None):
    from .purchase import _plan,_key
    from .connections import graph_report
    def progress(stage,**values):
        if on_progress is not None:on_progress({'stage':stage,**values})
    e=ResponseEvaluator();e.on_progress=on_progress;excluded=[];plans=[];configs={};checks=0
    def evaluate(changed,items,sales,identifier,*,prediction=None,action=None,steps=None):
        nonlocal checks
        if prediction is None:
            prediction=e.evaluate(native_config(changed),formation=False);checks+=1
            from .random_consumables import value as random_value
            random_gain=sum(random_value(Graph(changed,prediction),row)['gain'] for row in items if row.get('kind')=='Tarot')
            if random_gain:prediction={**prediction,'graph_expected_gain':random_gain}
        plan=_plan(changed,items,sales,prediction,baseline,identifier)
        g=Graph(changed,prediction);attach_priority(plan,changed,baseline,g,base_value)
        if items:
            from .priorities import safe
            allowed,reason=safe(config,changed,prediction,baseline)
            plan['native_eligible']=plan.get('native_eligible',True) and allowed
            if not allowed:plan['safety_block']=reason
        from .purchase import _net_graph_value
        plan['net_graph_value']=_net_graph_value(plan)
        if action is not None:plan['action']=action
        if steps is None and len(items)==1 and items[0].get('_buy_and_use'):
            row=items[0];steps=[{'type':'buy_and_use_item','id':row['id'],'name':row['name'],'kind':row['kind'],
                              'cost':changed['prices_paid'][row['id']],'money_after':changed['money']}]
        if steps:plan['execution_steps']=steps
        plan['evaluation_cache']=dict(e.request or {});plans.append(plan);configs[identifier]=changed
        progress('candidate',plan=plan,rank=list(_key(plan)),statistics=e.diagnostics())
        return plan
    try:
        order=list(DATA['selection_order'])
        if config.get('announced_boss'):order[1:1]=['announced fixed-type boss model clearance','announced fixed-type boss native response']
        progress('policy',selection_order=order,model='graph-fast')
        baseline=e.evaluate(native_config(config));checks+=1
        if 'max_market_native_calls' in config['options']:e.budget[1]=config['options']['max_market_native_calls']
        config['graph_component_references']=baseline.get('native_component_means',{})
        config['graph_hand_probabilities']=(baseline.get('hand_formation') or {}).get('probabilities',{})
        root=Graph(config,baseline);base_value,base_trace=root.continuation(config['jokers'])
        evaluate(config,[],[],'save',prediction=baseline)
        # A legal immediately usable cash Tarot with positive net cash and
        # no native scoring loss funds the next decision. No uncertain reroll
        # can dominate performing this reversible-in-order transaction first.
        profits=[]
        for row in config['offers']:
            op=RULES['tarot_transforms'].get(row.get('name'),{}).get('op')
            if row.get('kind')!='Tarot' or op not in ('cash_double','sell_total'):continue
            try:
                changed=candidate(config,row)
                gain=changed['money']-config['money']
                if gain<=0:continue
                plan=evaluate(changed,[row],[],row['id'])
                p=plan['prediction']
                if not plan['native_eligible'] or p['mean_score_per_played_hand']<baseline['mean_score_per_played_hand']:continue
                profits.append((gain,plan))
            except (Unsupported,d.Error,ValueError,TypeError,KeyError):continue
        # A free, unmodelled Joker can be acquired solely for its observed
        # resale. It never becomes a zero-effect placeholder in a native build.
        for row in config['offers']:
            node=root.graph['items'].get(row.get('name'),{})
            if row.get('kind')!='Joker' or row.get('cost')!=0 or not node.get('native_unsupported'):continue
            try:
                from .model import liquidation
                changed=liquidation(config,row);gain=changed['money']-config['money']
                if gain<=0:continue
                salvage={'name':row['name'],'source_id':row['id'],'sell_value':row['sell_value']}
                step={'type':'buy_item',**{k:row[k] for k in ('id','name','kind','cost')},'liquidation':salvage}
                plan=evaluate(changed,[row],[],row['id']+':liquidate',steps=[step])
                plan['liquidation']=salvage
                if plan['native_eligible'] and plan['prediction']['mean_score_per_played_hand']>=baseline['mean_score_per_played_hand']:profits.append((gain,plan))
            except (Unsupported,d.Error,ValueError,TypeError,KeyError):continue
        if profits:
            gains={p['plan_id']:gain for gain,p in profits}
            for plan in plans:plan['selection_priority']=[gains.get(plan['plan_id'],0),*plan['selection_priority']]
            plans.sort(key=lambda p:(gains.get(p['plan_id'],0),*_key(p)),reverse=True);best=plans[0]
            progress('ranked',recommended=best['plan_id'],native_calls=e.budget[0])
            return {'schema_version':1,'model':'graph-fast','status':'evaluated','recommended':best['plan_id'],
                'recommended_action':best['action'],'buylist':plans,'baseline':baseline,'excluded':[],
                'reason':'Guaranteed positive net cash from an executable cash transaction; reobserve before other spending.',
                'guaranteed_cash_gain':gains[best['plan_id']],
                'selection_order':['guaranteed net cash gain',*order],
                'reroll':{'status':'deferred','recommended':False,'reason':'Reevaluate the shop after the guaranteed cash transaction.'},
                'evaluation_statistics':e.diagnostics(),'coverage':{'observed_native_checks':checks,'hypothetical_native_checks':0}}
        measure_owned(root,e)
        offers=config['offers'][:config['options'].get('max_offers',len(config['offers']))]
        cache_rows=[]
        for row in offers:
            if row['kind']=='Booster':continue
            value=root.estimate(row)
            cache_rows.append({'id':row['id'],'name':row['name'],'ante':config['ante'],'money':config['money'],
                'cache_key':configuration_version(row),'schedule_priority':[value['gain'],int(value['supported'])]})
        progress('priority_cache',priority_cache={'entries':cache_rows,'scope':'compiled graph estimates for public items'})
        for row in offers:
            if row['kind']=='Booster':continue
            alternatives=[None]+[j['id'] for j in config['jokers'] if not j.get('eternal')] if row['kind']=='Joker' or config['money']<row['cost'] else [None]
            errors=[];legal=False
            for sell in alternatives:
                try:
                    changed=candidate(config,row,sell=sell)
                    progress('evaluating',offer={k:row.get(k) for k in ('id','name','kind','cost')},sell=sell)
                    evaluate(changed,[row],[] if sell is None else [sell],str(row['id'])+(':'+str(sell) if sell else ''));legal=True
                except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:errors.append(str(error))
            if not legal:excluded.append({'id':row['id'],'name':row.get('name'),'reasons':sorted(set(errors))})
        upper=[r for r in offers if r.get('shop_area')=='jokers' or ('offers' in config['raw'] and r['kind'] not in ('Booster','Voucher'))]
        _,_,joint=root.choose(upper)
        if len(joint)>1:
            changed=copy_config(config);steps=[];items=[];sold=[]
            try:
                for r in joint:
                    changed=candidate(changed,r['row'],sell=r['sell']);items.append(r['row'])
                    if r['sell']:sold.append(r['sell']);steps.append({'type':'sell_item','id':r['sell']})
                    steps.append({'type':'buy_and_use_item' if r['row'].get('_buy_and_use') else 'buy_item','money_after':changed['money'],**{k:r['row'][k] for k in ('id','name','kind')},'cost':changed['prices_paid'].get(r['row']['id'],r['row']['cost'])})
                    if r['row'].get('_liquidate'):steps[-1]['liquidation']={'name':r['row']['name'],'source_id':r['row']['id'],'sell_value':r['row']['sell_value']}
                evaluate(changed,items,sold,'joint:'+':'.join(r['id'] for r in items),steps=steps)
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:excluded.append({'id':'joint','reasons':[str(error)]})
        packs=[]
        for row in offers:
            if row['kind']!='Booster':continue
            try:
                progress('pack',offer={k:row.get(k) for k in ('id','name','kind','cost')})
                report=forecast(config,e,baseline,offer=row);packs.append(report)
                changed=copy_config(config);changed['money']-=report['cost']
                plan=evaluate(changed,[row],[],row['id'],prediction=report['prediction'],action='open_pack');plan['pack']=report
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:excluded.append({'id':row['id'],'name':row['name'],'reasons':[str(error)]})
        # Consider one funded combination of currently observed purchases.
        # Dispatch only the pack prefix; the revealed state is replanned.
        from .order import cash_option
        from .market import pack_spec
        ordinary=[p for p in plans if p['action']=='buy' and p['native_eligible'] and _key(p)>_key(plans[0])]
        follow=max(ordinary,key=_key) if ordinary else None
        if follow:
            for pack_row in (r for r in offers if r['kind']=='Booster'):
                try:
                    spec=pack_spec(pack_row)
                    if spec['kind']!='Arcana':continue
                    pack_plan=next((p for p in plans if p['plan_id']==pack_row['id']),None)
                    if not pack_plan or _key(pack_plan)<=_key(plans[0]):continue
                    later=configs[follow['plan_id']]
                    if config['money']-pack_row['cost']<config['cash_floor'] or later['money']-pack_row['cost']<later['cash_floor']:continue
                    first=cash_option(config,pack_row,config['money']-pack_row['cost'])
                    last=cash_option(later,pack_row,later['money']-pack_row['cost'])
                    advantage=first['expected_cash_option']-last['expected_cash_option']
                    if advantage<=1e-12:continue
                    projected=forecast(later,e,follow['prediction'],offer=pack_row)
                    funded=copy_config(later);funded['money']-=pack_row['cost']
                    prediction=e.evaluate(native_config(funded),formation=False)
                    prediction={**prediction,'graph_expected_gain':projected['prediction'].get('graph_expected_gain',0)}
                    identifier='pack-first:'+pack_row['id']+':'+follow['plan_id']
                    steps=[{'type':'buy_item',**{k:pack_row[k] for k in ('id','name','kind','cost')}}]
                    plan=evaluate(funded,[pack_row],[],identifier,prediction=prediction,action='open_pack',steps=steps)
                    plan['planned_followup']=follow['items'];plan['purchase_order']={'pack_first':first,'pack_after_observed_purchase':last,'cash_option_advantage':advantage,
                        'scope':'known funded follow-up counterfactual; no unopened pack score or refund assumed; execute pack only then reobserve',
                        'worst_case_reserved_cash':funded['money']}
                except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:excluded.append({'id':'pack-first:'+pack_row['id'],'reasons':[str(error)]})
        mark_frontier(plans)
        plans.sort(key=lambda p:(p['native_eligible'],*_key(p)),reverse=True);best=plans[0]
        reroll={'status':'unavailable','recommended':False}
        from .shop_search import reroll_cash_block
        blocked=reroll_cash_block(config)
        if blocked:
            reroll=blocked
        else:
            try:
                progress('reroll',native_calls=e.budget[0]);reroll=forecast(config,e,baseline)
                paid=copy_config(config);paid['money']-=reroll['cost']
                proposal=_plan(paid,[],[],reroll['prediction'],baseline,'reroll')
                attach_priority(proposal,paid,baseline,Graph(paid,reroll['prediction']),base_value)
                from .priorities import safe
                allowed,reason=safe(config,paid,reroll['prediction'],baseline)
                proposal['native_eligible']=proposal.get('native_eligible',True) and allowed
                if not allowed:proposal['safety_block']=reason
                from .purchase import _net_graph_value
                proposal['net_graph_value']=_net_graph_value(proposal)
                reroll['selection_priority']=proposal['selection_priority']
                reroll['recommended']=proposal['native_eligible'] and _key(proposal)>_key(best)
                reroll['reason']='graph opportunity after public costs beats observed plans' if reroll['recommended'] else 'observed plan dominates the graph reroll estimate'
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:reroll['reason']=str(error)
        progress('ranked',recommended=best['plan_id'],native_calls=e.budget[0])
        return {'schema_version':1,'model':'graph-fast','status':'evaluated','recommended':best['plan_id'],
            'recommended_action':'reroll_shop' if reroll['recommended'] else best['action'],'buylist':plans,'baseline':baseline,
            'selection_order':order,'excluded':excluded,'packs':packs,'reroll':reroll,
            'pareto_frontier':[p['plan_id'] for p in plans if not p['dominated']],
            'connections':graph_report(config,offers),'graph_baseline':base_trace,'owned_item_ablations':root.ablations,'evaluation_statistics':e.diagnostics(),
            'priority_cache':{'entries':cache_rows,'hits':root.calls['estimate_hits']+root.calls['edge_hits'],'misses':root.calls['estimated_items']+root.calls['edge_calculations'],
                              'scope':'public rarity/context graph; no hypothetical native plans'},
            'coverage':{'offers_evaluated':len(offers),'observed_native_checks':checks,'hypothetical_native_checks':0},
            'suppression':dict(e.suppressed),'native_budget':{'used':e.budget[0],'limit':e.budget[1]},
            'shop_policy':{'priority':'survival lower bounds while below the floor; net graph value inside the safe zone',
                           'risk_budget':plans[0]['safety_policy'],
                           'mandatory_interest_reserve':0,'reroll_limit':'explicit user option only'},
            'limitations':['Graph continuation and unseen-item values are structural estimates, not calibrated run survival or certified bounds.',
                'Native precautions evaluate the observed next blind on public synthetic deals; rare unseen outcomes can exceed the samples.',
                'Future connected partners are weighted by public rarity, affordability and remaining exposure; none is assumed owned.',
                'Graph layouts use all feasible singleton/pair seeds and greedy larger continuations, without a global optimum claim.',
                'Future funding assumes continued blind clearance at current income moments; it never authorizes spending unobserved cash.']}
    finally:e.close()


def analyze_pack(config,options,choices,*,held=False):
    from .market import _targeted_offer
    from .purchase import _plan,_key
    e=ResponseEvaluator();excluded={}
    try:
        baseline=e.evaluate(native_config(config))
        config['graph_hand_probabilities']=(baseline.get('hand_formation') or {}).get('probabilities',{})
        config['graph_component_references']=baseline.get('native_component_means',{})
        root=Graph(config,baseline);value,_=root.continuation(config['jokers'])
        plans=[_plan(config,[],[],baseline,baseline,'skip')];attach_priority(plans[0],config,baseline,root,value)
        for row in options:
            if row.get('kind')=='Joker' and not held:
                try:
                    from .model import liquidation
                    changed=liquidation(config,row);prediction=e.evaluate(native_config(changed),formation=False)
                    identifier=row['id']+':liquidate';item={**row,'cost':0}
                    plan=_plan(changed,[item],[],prediction,baseline,identifier);attach_priority(plan,changed,baseline,Graph(changed,prediction),value)
                    from .priorities import safe
                    allowed,reason=safe(config,changed,prediction,baseline)
                    plan['native_eligible']=plan.get('native_eligible',True) and allowed
                    if not allowed:plan['safety_block']=reason
                    from .purchase import _net_graph_value
                    plan['net_graph_value']=_net_graph_value(plan)
                    plan['targeted_row']=item;plan['liquidation']={'name':row['name'],'source_id':row['id'],'sell_value':row['sell_value']};plans.append(plan)
                except (Unsupported,d.Error,ValueError,TypeError,KeyError):pass
            try:
                item=_targeted_offer(config,{**row,'cost':0,'_pack_use':True,'_held_use':held},e)
                changed=candidate(config,item);prediction=e.evaluate(native_config(changed),formation=False)
                from .random_consumables import value as random_value
                moment=random_value(root,item)
                prediction={**prediction,'graph_expected_gain':moment['gain']}
                plan=_plan(changed,[item],[],prediction,baseline,item['id']);attach_priority(plan,changed,baseline,Graph(changed,prediction),value)
                from .priorities import safe
                allowed,reason=safe(config,changed,prediction,baseline)
                plan['native_eligible']=plan.get('native_eligible',True) and allowed
                if not allowed:plan['safety_block']=reason
                from .purchase import _net_graph_value
                plan['net_graph_value']=_net_graph_value(plan)
                plan['random_effect']=moment;plan['targeted_row']=item;plans.append(plan)
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:excluded[row.get('name','unknown')]=str(error)
        # After native/graph value and wealth, a free permanent upgrade or
        # usable resource beats throwing it away. Do not let item-count ties
        # discard a paid, non-destructive benefit.
        for plan in plans:
            row=plan.get('targeted_row',{})
            resource=(1 if row.get('kind')=='Planet' else plan.get('random_effect',{}).get('resource',0))
            plan['selection_priority'].insert(6 if config.get('announced_boss') else 4,resource)
        plans.sort(key=lambda p:(p['native_eligible'],*_key(p)),reverse=True);best=plans[0];row=best.get('targeted_row')
        action={'type':'use_consumable' if held else 'choose_pack_item','id':row['id']} if row else {'type':'skip_pack'}
        if row and row.get('targets'):
            if config['raw'].get('shop_analysis',{}).get('market_schema_version')!=1:raise Unsupported('Reopen Balatro for native pack target selection')
            action['cards']=row['targets']
        return {'status':'evaluated','model':'graph-fast','recommended':best['plan_id'],'action':action,'choices_left':choices,'baseline':baseline,
                'prediction':best['prediction'],'buylist':plans,'selection_order':([*DATA['selection_order'][:1],'announced fixed-type boss model clearance','announced fixed-type boss native response',*DATA['selection_order'][1:4]] if config.get('announced_boss') else DATA['selection_order'][:4])+['free permanent upgrade or usable resource']+DATA['selection_order'][4:],
                'liquidation':best.get('liquidation'),'excluded_choices':excluded,'pack_cost_already_paid':not held,'owned_consumable':held,'evaluation_statistics':e.diagnostics()}
    finally:e.close()
