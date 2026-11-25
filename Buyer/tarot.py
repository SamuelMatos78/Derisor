"""Paid future Tarot opportunity counts, evaluated on current-deal C responses.

No future card states or shop contents are revealed. This optional policy is
conditional on native use of an encountered supported Tarot. Its other effects
are omitted and its price is charged. A counter stays fixed during each blind.
"""
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict
from itertools import combinations
from math import comb, floor, isfinite
import ctypes as C
from weakref import proxy

import derrisor as d
from .history import configuration_version
from .model import RULES, CONSUMABLES, Unsupported, copy_config, joker


def opportunities(config):
    from .market import generation, _showman
    from .pricing import ordinary_cost
    source=generation(config,reroll=True);weights=source.get('weights',{})
    slots=source.get('slots_per_reroll');pool=source['eligible'].get('Tarot',[])
    if not isinstance(pool,list) or len(set(pool))!=len(pool):raise Unsupported('invalid public Tarot pool')
    if any(type(p) not in (int,float) or not isfinite(p) or p<0 for p in weights.values()):raise Unsupported('invalid public category weights')
    if type(slots) is not int or not 0<=slots<=16 or sum(weights.values())<=0:
        raise Unsupported('future Tarot growth requires public upper-row slots and category rates')
    usable=[n for n in pool if n in RULES['tarot_transforms'] and
            (not config['options'].get('live_execution') or CONSUMABLES.get(n,{}).get('pairplay',{}).get('item'))]
    capacity=max(0,config['raw'].get('consumable_limit',2)-len(config['raw'].get('consumables',[])))
    price=ordinary_cost(config,'The Magician','Tarot')
    if not pool or not usable or not slots or not capacity:
        return {'mass':{0:1.0},'price':price,'slots':slots,'capacity':capacity,'usable_names':usable,'category_probability':0}
    replacement=_showman(config)
    if not replacement and slots>len(pool):raise Unsupported('future Tarot pool fallback is not represented')
    chance=weights.get('Tarot',0)/sum(weights.values());mass=Counter()
    for m in range(slots+1):
        category=comb(slots,m)*chance**m*(1-chance)**(slots-m)
        for k in range(m+1):
            if replacement:
                p=len(usable)/len(pool);conditional=comb(m,k)*p**k*(1-p)**(m-k)
            else:
                conditional=(comb(len(usable),k)*comb(len(pool)-len(usable),m-k)/comb(len(pool),m)
                             if k<=len(usable) and 0<=m-k<=len(pool)-len(usable) else 0)
            mass[min(k,capacity)]+=category*conditional
    return {'mass':{k:p for k,p in mass.items() if p>0},'price':price,'slots':slots,'capacity':capacity,
            'usable_names':usable,'category_probability':chance,'replacement':replacement}


class CurveCache:
    """Reuse one certified C snapshot per public sampled hand and rule set.

    Envelopes schedule current selections; every retained finalist is scored
    by C. IDs never identify hidden cards or decide the cached response.
    """
    def __init__(self,evaluator):
        self.evaluator=proxy(evaluator);self.contexts={};self.stack=ExitStack()

    def close(self):self.stack.close();self.contexts.clear()

    def rows(self,config,counts):
        from .response import _effect_key
        from .evaluate import _native
        e=self.evaluator;fields=_effect_key(config)
        fields['tarots']=0
        if not fields['cash_sensitive']:fields['money']=0
        fields['sampling']={k:config['options'].get(k) for k in ('seed','samples','response_samples','exact_limit','response_portfolio')}
        key=configuration_version(fields)
        context=self.contexts.get(key)
        if context is None:
            deals,_=e._deals(config);entries=[];local=ExitStack();lib=d._lib()
            certificate=lib.drs_response_components;certificate.argtypes=[C.c_void_p,C.POINTER(C.c_double)];certificate.restype=C.c_int
            try:
                for held,weight,_ in deals:
                    ids={c.id for c in held}
                    state=_native(config,held,[c for c in config['deck'] if c.id not in ids],config['hands'],config['discards'],config['target'])
                    if not any(j.effect=='JOCKER_DECK_CHIPS' for j in state.jockers):state.deck=[]
                    order=list(range(len(state.jockers)))
                    scales=[i for i,j in enumerate(state.jockers) if j.xmult not in (0,1)]
                    if len(scales)==1 and scales[0]!=len(order)-1 and state.jockers[scales[0]].xmult>=1:
                        i,j=scales[0],len(order)-1
                        state.jockers[i],state.jockers[j]=state.jockers[j],state.jockers[i];order[i],order[j]=order[j],order[i]
                    handle=local.enter_context(d._snapshot(state));constants=(C.c_double*3)()
                    if not certificate(handle,constants):raise Unsupported('future Tarot growth is outside the certified additive C response family')
                    native=asdict(state)
                    for group in ('cards_in_hand','jockers','deck'):
                        for row in native[group]:row.pop('id',None)
                    entries.append((state,native,handle,order,weight,[None]))
            except BaseException:local.close();raise
            e.suppressed['counter_snapshots_built']+=len(entries)
            self.stack.enter_context(local.pop_all());context={'entries':entries,'counts':{}};self.contexts[key]=context
        else:e.suppressed['counter_snapshots_reused']+=len(context['entries'])
        setter=getattr(d._lib(),'drs_tarot_usage',None)
        if setter is None:raise Unsupported('rebuild C for current-deal Tarot counter scenarios')
        setter.argtypes=[C.c_void_p,C.c_int];setter.restype=C.c_int
        for count in counts:
            if count not in context['counts']:
                values=[]
                for state,native,handle,order,weight,key_ref in context['entries']:
                    state.tarot_usage=count;native['tarot_usage']=count;d._check(handle,setter(handle,count))
                    if e.request is not None:e.request.update(model_tarot_counter=count,sampled_hand=[{k:v for k,v in vars(c).items() if k!='id'} for c in state.cards_in_hand])
                    if config['options'].get('response_surface',True):
                        scored=e._surface_response(handle,state,native,config,key_ref=key_ref)
                        if scored is None:raise Unsupported('certified Tarot response became incompatible')
                        stats=scored[0]
                    else:
                        actions=[slots for n in range(1,min(5,len(state.cards_in_hand))+1) if state.required_play_count in (0,n)
                                 for slots in combinations(range(len(state.cards_in_hand)),n)]
                        stats=max((r for r in e._many(handle,actions,config,state=state) if r is not None),key=e._key)
                    values.append((stats,list(order),weight));e._progress()
                context['counts'][count]=values;e.calls+=len(values)
            else:e.suppressed['cached_counter_responses']+=1
        identities=[r['id'] for r in config['jokers']]
        return {n:[(stats,[identities[i] for i in order],weight) for stats,order,weight in context['counts'][n]] for n in counts}


def project(config,targets,round_math,evaluator):
    from .response import aggregate_progression
    from .evaluate import interest
    if config.get('transform'):raise Unsupported('current deferred Tarot targets are not a future purchase commitment')
    opportunity=opportunities(config)
    if evaluator.curves is None:evaluator.curves=CurveCache(evaluator)
    working=copy_config(config);mass={0:1.0};alive=1.0;cash=float(config['money'])
    utility=unused_income=spent=0.0;income_trace=[];scores_trace=[];hands_trace=[];growth=[]
    start=config['tarot_usage'];gamma=config['options'].get('gamma',1)
    index=('Small','Big','Boss').index(config['next_kind']) if config['next_kind'] in ('Small','Big','Boss') else None
    for t,target in enumerate(targets):
        if t:
            working['hands']=working['analysis'].get('next_blind',{}).get('base_hands',working['hands'])
            working['discards']=working['analysis'].get('next_blind',{}).get('base_discards',working['discards'])
            working.pop('visible_blind_rule',None)
        working['target']=target;working['money']=max(working['cash_floor'],int(cash))
        if evaluator.request is not None:evaluator.request['horizon_target']=target
        counts=tuple(start+n for n,p in mass.items() if p>0)
        responses=evaluator.curves.rows(working,counts)
        totals=Counter();success=Counter();combined=[];score=money_per_play=0.0
        for count,p in mass.items():
            rows=responses[start+count];distribution=Counter()
            for stats,_,weight in rows:
                distribution[stats['expected_awarded_score']]+=weight;combined.append((stats,[],weight*p))
            model=round_math(dict(distribution),working['hands'],target)
            for key,value in model.items():totals[key]+=p*value
            success[count]=p*model['clear'];score+=p*sum(s*w for s,w in distribution.items())
            money_per_play+=p*sum(stats['guaranteed_money']*w for stats,_,w in rows)*model['hands_used']
        scores_trace.append(score);hands_trace.append(working['hands'])
        growth.append({'round':t,'target':target,'mean_tarot_usage':start+sum(n*p for n,p in mass.items()),
                       'probability_no_additional_tarot':mass.get(0,0),'counter_distribution':dict(mass),'reach_probability':alive})
        utility+=gamma**t*alive*totals['capped_utility']
        kind=('Small','Big','Boss')[(index+t)%3] if index is not None else 'unknown'
        income=sum(RULES['joker_profiles'].get(r.get('name'),{}).get('income_per_round',0) for r in working['jokers'] if not r.get('debuffed'))
        reward=config['economy'].get('reward_by_kind',{}).get(kind,config['economy'].get('round_reward',0))
        bonus=totals['unused_hands']*config['economy'].get('dollars_per_unused_hand',1)
        rent=config['economy'].get('rental_rate',3)*sum(bool(r.get('rental')) for r in working['jokers'])
        payout=alive*(bonus+totals['clear']*(reward+income+interest(cash-rent,config['economy']))-rent+money_per_play)
        unused_income+=alive*bonus;cash+=payout;income_trace.append(payout);alive*=totals['clear']
        working=aggregate_progression(working,combined,totals['hands_used'],kind)
        if alive==0:
            evaluator.suppressed['unreachable_tarot_horizon_rounds']+=len(targets)-t-1;break
        if t==len(targets)-1:break
        price=opportunity['price'];capacity=opportunity['capacity']
        budget=capacity if price==0 else min(capacity,max(0,floor((cash-working['cash_floor'])/price)))
        active=any(joker(r,working['deck'],working['raw'],fresh=r.get('_fresh',False)).effect=='JOCKER_TAROT_MULT' for r in working['jokers'])
        next_mass=Counter();added=0.0
        for count,p in success.items():
            if p==0:continue
            for offered,q in opportunity['mass'].items():
                used=min(offered,budget) if active else 0;weight=p/totals['clear']*q
                next_mass[count+used]+=weight;added+=weight*used
        payment=alive*price*added;spent+=payment;cash-=payment;mass=dict(next_mass)
    resale=sum(r.get('_values',{}).get('sell_value',r.get('sell_value',0)) for r in working['jokers'] if not r.get('eternal'))
    result={'discounted_clearance_utility':utility,'terminal_cash':cash,'terminal_liquidation_wealth':cash+resale,
            'expected_unused_hand_income':unused_income,'round_income_projection':income_trace,
            'horizon_mean_score_per_hand':scores_trace,'horizon_available_hands':hands_trace}
    return result,{'opportunity':opportunity,'rounds':growth,'expected_spending':spent,'assumptions':[
        'Only ordinary upper-row encounters are counted; packs, rerolls and generation Jokers add no forecast uses.',
        'An encountered supported affordable Tarot is assumed used; other effects and cash rewards are omitted.',
        'Counter mass is conditioned on reaching the next shop. Spending is charged after success and capped by projected wallet moments.',
        'Wallet moments do not guarantee pathwise affordability. Real actions require observed cash and native authorization.']}
