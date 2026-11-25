"""Current-deal C responses and aggregate round probabilities.

No successor game states are generated. The response portfolio is built in C
once for each public deal/classification rule set. Paid offer layouts reuse
these responses. This is an explicitly conditional approximation, not a run
win probability or a substitute for the live native player.
"""
from collections import Counter, OrderedDict
from copy import deepcopy
from dataclasses import asdict
from itertools import combinations
from math import comb, sqrt, log, floor
import ctypes as C
import random
from statistics import mean, median
from time import monotonic

import derrisor as d
from .evaluate import _native, _deferred_tarot, horizon, interest
from .history import configuration_version
from .model import joker, Unsupported, RULES, CONSUMABLES, copy_config, evolve, hand_shift, shift_round_resources
from .model import HANDS

MAX_TAROT_WORKERS=4
from .probability import formation_probabilities, dkw_error


def _deferred_tarot_call_bound(task):
    """Conservative native-call bound; queued transforms use the serial path."""
    config,held,_,_,_=task
    pending=[p for p in (config.get('transform'),*config.get('transform_queue',[])) if p]
    if not pending:return 0
    if len(pending)>1:return None
    item=pending[0]
    op=item['operation']
    if CONSUMABLES.get(item['name'],{}).get('pairplay',{}).get('item'):
        return 1
    if op.get('op')=='destroy':
        count=min(op.get('count',0),len(held))
        return comb(len(held),count) if 0<count<len(held) else 0
    return 0


def make_evaluator(config):
    model=config['options'].get('model','graph-v3')
    if model=='legacy':
        from .evaluate import Evaluator
        return Evaluator()
    if model not in ('connections-v2','graph-v3','graph-fast'):raise ValueError('unknown Buyer model')
    return ResponseEvaluator()


def aggregate_round(scores, hands, target,*,upper=False):
    """Convolve an empirical current-deal distribution, with absorbing success.

    The independence assumption is explicit. There is no deck/RNG transition,
    action tree or claim that consecutive real hands are independent.
    """
    if not scores or hands < 1 or target <= 0:raise ValueError('invalid aggregate round')
    if isinstance(scores,dict):mass=scores
    else:
        mass=Counter(scores);mass={s:n/len(scores) for s,n in mass.items()}
    average=sum(s*p for s,p in mass.items())
    active={0.0:1.0};clear=unused=used=0.0
    for turn in range(1,hands+1):
        used+=sum(active.values());next_mass=Counter()
        for total,p in active.items():
            for score,q in mass.items():
                value=total+score;weight=p*q
                if value>=target:clear+=weight;unused+=weight*(hands-turn)
                else:next_mass[value]+=weight
        # Conservative lower score bins keep the aggregate bounded. This is
        # a numerical score-distribution bound, not a dropped probability.
        if len(next_mass)>4096:
            width=target/2048
            merged=Counter()
            from math import ceil
            for value,p in next_mass.items():
                value=(ceil(value/width) if upper else int(value/width))*width
                if value>=target:clear+=p;unused+=p*(hands-turn)
                else:merged[value]+=p
            next_mass=merged
        active=next_mass
        if not active:break
    return {'clear':clear,'unused_hands':unused,'hands_used':used,
            'expected_score':average*used,
            'capped_utility':clear+sum(value*p/target for value,p in active.items())}


def aggregate_progression(config,rows,used,kind):
    """Declared event moments on the current distribution, not new deals."""
    changed=copy_config(config)
    for row in changed['jokers']:
        value=joker(row,changed['deck'],changed['raw'],fresh=row.get('_fresh',False))
        from .graph import native_growth
        growth=(native_growth(row.get('name')) if config['options'].get('model','graph-v3') in ('graph-v3','graph-fast')
                and row.get('engine') is None else None)
        if growth:
            field=growth['field']
            if 'hands' in growth:events=used*sum(weight for stats,_,weight in rows if stats['hand'] in growth['hands'])
            else:events=used*sum(weight*stats.get('scored_rank_processings',{}).get(growth['rank'],0) for stats,_,weight in rows)
            updated=getattr(value,field)+value.amount*events
            row.setdefault('_values',{})[field]=int(updated) if field=='chips' else updated
            continue
        kinds={'JOCKER_HAND_GROWTH':('Two Pair','Full House','Flush House'),
               'JOCKER_HAND_CHIP_GROWTH':('Straight','Straight Flush','Royal Flush')}.get(value.effect)
        if kinds:
            activations=used*sum(weight for stats,_,weight in rows if stats['hand'] in kinds)
            field='chips' if value.effect=='JOCKER_HAND_CHIP_GROWTH' else 'mult'
            updated=getattr(value,field)+value.amount*activations
            row.setdefault('_values',{})[field]=int(updated) if field=='chips' else updated
        elif value.effect=='JOCKER_WEE_CHIPS':
            n=used*sum(weight*stats.get('scored_rank_processings',{}).get('2',0) for stats,_,weight in rows)
            row.setdefault('_values',{})['chips']=int(value.chips+value.amount*n)
    evolve(changed,'hands',used);evolve(changed,'rounds')
    gifts=sum(1 for r in changed['jokers'] if r.get('name')=='Gift Card' and not r.get('debuffed'))
    if gifts:
        for row in changed['jokers']:
            previous=row.get('_values',{}).get('sell_value',row.get('sell_value',0))
            row.setdefault('_values',{})['sell_value']=previous+gifts
    for row in changed['jokers']:
        profile=RULES['joker_profiles'].get(row.get('name'),{})
        if kind=='Boss' and profile.get('reset_boss'):row.setdefault('_values',{})[profile['reset_boss']]=1
        if row.get('perishable') and not row.get('debuffed'):
            row['perish_tally']=row.get('perish_tally',5)-1
            if row['perish_tally']<=0:
                changed['hand_size']-=hand_shift(row)
                shift_round_resources(changed,row,-1)
                if row.get('name')=='Credit Card':changed['cash_floor']+=20
                row['debuffed']=True
    from .evaluate import _prune
    _prune(changed)
    return changed


def _effect_key(config):
    """Native inputs only; receipts, IDs and unopened offers are irrelevant."""
    rows=[vars(joker(r,config['deck'],config['raw'],fresh=r.get('_fresh',False))).copy() for r in config['jokers']]
    for row in rows:row.pop('id',None)
    effects=[row['effect'] for row in rows]
    cash_sensitive=any('MONEY' in effect for effect in effects)
    return {'deck':sorted([{k:v for k,v in vars(c).items() if k!='id'} for c in config['deck']],key=str),
            'jokers':rows,'levels':config['levels'],'money':config['money'],
            'tarots':config['tarot_usage'] if 'JOCKER_TAROT_MULT' in effects else 0,'size':config['hand_size'],
            'hands':config['hands'],'discards':config['discards'],'limit':config['joker_limit'],
            'transform':config.get('transform'),'queue':config.get('transform_queue',[]),
            'preparation_target':config['target'] if config.get('transform') else None,
            'cash_sensitive':cash_sensitive,'visible_blind':config.get('visible_blind_rule',{}),'announced_type_guard':config.get('announced_boss',{}),
            # Only a first-card retrigger can change counts/money/progression
            # between orders. Other supported card-order optima dominate in
            # Mult for every nonnegative base, independently of the target.
            'order_objective_target':config['target'] if 'JOCKER_FIRST_CARD_RETRIGGER' in effects else 0}


class ResponseEvaluator:
    """Memoized response surface; scoring and classification remain in C.

    Only deterministic constant Chips/Mult families share a Pareto portfolio.
    Other effects score every current selection. Native pair swaps are local.
    Missing activation in finite deals is not a proof of impossibility.
    """
    def __init__(self):
        self.cache={};self.responses={};self.portfolios={};self.deal_cache={};self.calls=0;self.hits=0
        self.budget=None;self.suppressed=Counter();self.base_deck=None;self.tarot_cache={};self.surfaces=OrderedDict()
        self.on_progress=None;self.request=None;self._last_progress=0;self.curves=None

    def close(self):
        if self.curves is not None:self.curves.close();self.curves=None

    def __del__(self):
        self.close()

    def diagnostics(self):
        return {'native_calls':self.budget[0] if self.budget else 0,'native_limit':self.budget[1] if self.budget else 0,
                'deals':self.calls,'projection_hits':self.hits,'suppressed':dict(self.suppressed),
                'cache_entries':{name:len(getattr(self,name)) for name in ('cache','responses','deal_cache','surfaces','tarot_cache')},
                'request':self.request}

    def _progress(self):
        if self.on_progress is not None and monotonic()-self._last_progress>=.5:
            self._last_progress=monotonic()
            self.on_progress({'stage':'statistics','statistics':self.diagnostics()})

    def _tick(self):
        if self.budget is not None:
            if self.budget[0]>=self.budget[1]:raise Unsupported('native response budget exhausted')
            self.budget[0]+=1

    def _score(self,handle,slots,swap=(-1,-1)):
        self._tick()
        array=(C.c_int*len(slots))(*slots)
        lib=d._lib();function=getattr(lib,'drs_evaluate_best',lib.drs_evaluate)
        function.argtypes=lib.drs_evaluate.argtypes;function.restype=lib.drs_evaluate.restype
        payload=function(handle,array,len(slots),-1,-1,-1,-1,-1,*swap)
        if payload is None and str(d._error(handle))=='Invalid current action or unsupported effect combination':
            self.suppressed['unsupported_current_actions']+=1;return None
        return d._result(handle,payload)['evaluation']

    def _many(self,handle,actions,config,state=None):
        """Primitive array transport over the SAME C evaluate_action call."""
        requested_actions=list(actions)
        lib=d._lib();n=len(actions)
        if not n:return []
        if not hasattr(lib,'drs_evaluate_many') or not config['options'].get('batch_transport',True):
            result=[self._score(handle,slots) for slots in actions]
            return [None if stats is None else {**stats,'_selected_slots':list(slots)} for stats,slots in zip(result,requested_actions)]
        aliases=None
        allowed={'JOCKER_NONE','JOCKER_DISCARD_DECAY_XMULT','JOCKER_FLAT_CHIPS','JOCKER_COUNT_MULT','JOCKER_DISCARD_CHIPS',
            'JOCKER_DECK_CHIPS','JOCKER_MONEY_CHIPS','JOCKER_MONEY_MULT','JOCKER_HALF_MULT',
            'JOCKER_NO_DISCARD_MULT','JOCKER_RANDOM_MULT','JOCKER_STENCIL_MULT','JOCKER_SWASHBUCKLER_MULT',
            'JOCKER_TAROT_MULT','JOCKER_WEE_CHIPS','JOCKER_PLANET_GROWTH','JOCKER_FINAL_HAND_XMULT',
            'JOCKER_GOLD_CARD_MONEY','JOCKER_FACE_MONEY','JOCKER_PAREIDOLIA','JOCKER_FIRST_FACE_XMULT',
            'JOCKER_FIRST_CARD_RETRIGGER','JOCKER_LAST_RETRIGGER','JOCKER_LOW_RETRIGGER','JOCKER_FACE_RETRIGGER',
            'JOCKER_OOPS_ALL_6S','JOCKER_FOUR_FINGERS','JOCKER_SHORTCUT','JOCKER_SMEARED',
            'JOCKER_BLUEPRINT','JOCKER_BRAINSTORM','JOCKER_SCORED_LEVEL_MULT','JOCKER_SCORED_EVEN_MULT',
            'JOCKER_SCORED_ODD_CHIPS','JOCKER_SCORED_FACE_CHIPS','JOCKER_SCORED_FACE_MULT',
            'JOCKER_SCORED_SUIT_MULT','JOCKER_SCORED_RANK_BONUS','JOCKER_SCORED_RANK_XMULT'}
        safe=state is not None and all(j.effect in allowed for j in state.jockers)
        if safe and hasattr(lib,'drs_classify_many') and config['options'].get('selection_suppression',True):
            classify=lib.drs_classify_many
            classify.argtypes=[C.c_void_p,C.POINTER(C.c_int),C.c_int,C.POINTER(C.c_uint64)];classify.restype=C.c_int
            inputs=(C.c_int*(6*n))(*(v for slots in actions for v in (len(slots),*slots,*([-1]*(5-len(slots))))))
            keys=(C.c_uint64*(2*n))();d._check(handle,classify(handle,inputs,n,keys))
            special={i for i,c in enumerate(state.cards_in_hand) if c.enchant in ('ENCHANT_STEEL','ENCHANT_GOLD','ENCHANT_STONE')}
            groups={};unique=[];aliases=[]
            for i,slots in enumerate(actions):
                key=(keys[2*i],keys[2*i+1],len(slots),tuple(j for j in slots if j in special))
                if key not in groups:groups[key]=len(unique);unique.append(slots)
                aliases.append(groups[key])
            self.suppressed['equivalent_current_selections']+=n-len(unique)
            self.suppressed['native_classifications']+=n
            actions=unique;n=len(actions)
        if self.budget[0]+n>self.budget[1]:raise Unsupported('native response budget exhausted')
        self.budget[0]+=n
        function=(lib.drs_evaluate_best_many if state is not None and hasattr(lib,'drs_evaluate_best_many')
                  else lib.drs_evaluate_many)
        function.argtypes=[C.c_void_p,C.POINTER(C.c_int),C.c_int,C.POINTER(C.c_double)]
        function.restype=C.c_int
        arguments=(C.c_int*(6*n))(*(value for slots in actions for value in (len(slots),*slots,*([-1]*(5-len(slots))))))
        output=(C.c_double*(9*n))()
        d._check(handle,function(handle,arguments,n,output))
        names={d._hand_symbol(symbol):name for name,symbol in HANDS.items()}
        self.suppressed['scalar_json_responses_avoided']+=n
        self.suppressed['unsupported_current_actions']+=sum(not output[9*i] for i in range(n))
        result=[{'hand':names[int(output[9*i+1])],'hand_id':int(output[9*i+1]),
            'minimum_score':output[9*i+2],'maximum_score':output[9*i+3],
            'expected_awarded_score':output[9*i+4],'guaranteed_money':int(output[9*i+5]),
            'chips':output[9*i+6],'mult':output[9*i+7],
            'scored_rank_processings':{'2':int(output[9*i+8])}} if output[9*i] else None for i in range(n)]
        resolved=[result[i] for i in aliases] if aliases is not None else result
        return [None if stats is None else {**stats,'_selected_slots':list(slots)} for stats,slots in zip(resolved,requested_actions)]

    @staticmethod
    def _key(stats):
        return (stats['expected_awarded_score'],stats['minimum_score'],stats['guaranteed_money'])

    def _surface_response(self, handle, state, native, config, key_ref=None):
        """Reuse certified current-action algebra; C verifies every finalist.

        This is an envelope of current selections, not a rollout or purchase
        tree. Rounded-score ties are evaluated by C in original action order.
        Effects outside the certified separable family keep exhaustive C work.
        """
        lib=d._lib()
        if not config['options'].get('response_surface',True) or not hasattr(lib,'drs_response_components'):
            return None
        fn=lib.drs_response_components
        fn.argtypes=[C.c_void_p,C.POINTER(C.c_double)];fn.restype=C.c_int
        constants=(C.c_double*3)()
        if not fn(handle,constants):return None
        current=tuple(constants)
        if max(abs(v) for v in current)>1e9 or min(current)<0:
            return None  # Retain full C work outside the stable numeric range.
        if key_ref is not None and key_ref[0] is not None:key=key_ref[0]
        else:
            basis=deepcopy(native)
            constant={'JOCKER_NONE','JOCKER_FLAT_CHIPS','JOCKER_DISCARD_DECAY_XMULT','JOCKER_PLANET_GROWTH',
                      'JOCKER_COUNT_MULT','JOCKER_DISCARD_CHIPS','JOCKER_DECK_CHIPS','JOCKER_NO_DISCARD_MULT',
                      'JOCKER_TAROT_MULT','JOCKER_SWASHBUCKLER_MULT'}
            basis['jockers']=[{k:v for k,v in row.items() if k not in
                ({'mult','sell_value','edit','xmult','eternal','id'} |
                 ({'chips'} if row['effect'] in ('JOCKER_HAND_CHIP_GROWTH','JOCKER_WEE_CHIPS') else set()))}
                for row in native['jockers'] if row['effect'] not in constant]
            for field in ('money','tarot_usage','max_jokers','discard','hands','target_score'):basis.pop(field,None)
            basis['deck']=[]
            key=configuration_version(basis)
            if key_ref is not None:key_ref[0]=key
        cached=self.surfaces.get(key)
        if cached is not None:self.surfaces.move_to_end(key)
        if cached is None:
            actions=[slots for size in range(1,min(5,len(state.cards_in_hand))+1)
                     if state.required_play_count in (0,size)
                     for slots in combinations(range(len(state.cards_in_hand)),size)]
            scored=self._many(handle,actions,config,state=state)
            valid=[(slots,stats) for slots,stats in zip(actions,scored) if stats is not None]
            if not valid:raise Unsupported('no native current-deal response')
            limit=config['options'].get('response_surface_cache_entries',256)
            while len(self.surfaces)>=limit:
                self.surfaces.popitem(last=False);self.suppressed['response_surfaces_evicted']+=1
            self.surfaces[key]=(valid,current)
            self.suppressed['native_response_surfaces_built']+=1
            return max(valid,key=lambda pair:self._key(pair[1]))[1],(-1,-1)
        valid,old=cached
        predicted=[]
        for slots,stats in valid:
            chips=stats['chips']-old[0]+current[0]
            mult=(stats['mult']/old[2]-old[1]+current[1])*current[2]
            predicted.append((slots,chips*mult))
        top=max(v for _,v in predicted)
        tolerance=max(1,abs(top)*1e-12)
        finalists=[slots for slots,value in predicted if value>=floor(top)-tolerance]
        verified=self._many(handle,finalists,config,state=state)
        actual=[stats for stats in verified if stats is not None]
        if not actual:raise Unsupported('native response surface finalist rejected')
        self.suppressed['native_actions_reused_by_surface']+=len(valid)-len(finalists)
        self.suppressed['native_response_surface_hits']+=1
        return max(actual,key=self._key),(-1,-1)

    def _deal_response(self,config,held,origin=None):
        held_ids={c.id for c in held};bag=[c for c in config['deck'] if c.id not in held_ids]
        state=_native(config,held,bag,config['hands'],config['discards'],config['target'])
        if not any(j.effect=='JOCKER_DECK_CHIPS' for j in state.jockers):state.deck=[]
        native=asdict(state)
        for group in ('cards_in_hand','jockers','deck'):
            for row in native[group]:row.pop('id',None)
        native['deck']=[{'count':len(bag)}] if any(j.effect=='JOCKER_DECK_CHIPS' for j in state.jockers) else []
        native_key=configuration_version({'native':native,'announced_type_guard':config.get('announced_boss',{})})
        if native_key in self.deal_cache and config['options'].get('response_cache',True):
            stats,swap=self.deal_cache[native_key]
            order=[r['id'] for r in config['jokers']]
            if swap!=(-1,-1):i,j=swap;order[i],order[j]=order[j],order[i]
            self.suppressed['identical_current_deals']+=1
            return deepcopy(stats),order
        flat=all(j.effect in ('JOCKER_NONE','JOCKER_FLAT_CHIPS') for j in state.jockers)
        flat=flat and not any(c.enchant in ('ENCHANT_LUCKY','ENCHANT_MULT') or c.edit=='EDIT_HOLOGRAPHIC'
                              for c in state.cards_in_hand)
        typed=config.get('announced_boss',{}).get('name')=='The Mouth'
        shared=flat and config['options'].get('response_portfolio',True) and not typed
        # Hand types depend on these classification rules; levels and scored
        # features affect portfolio ranking, and therefore belong in its key.
        classifiers=[asdict(j) for j in state.jockers if j.effect in
                     ('JOCKER_FOUR_FINGERS','JOCKER_SHORTCUT','JOCKER_SMEARED','JOCKER_PAREIDOLIA','JOCKER_SPLASH')]
        for row in classifiers:row.pop('id',None)
        base={'held':[{k:v for k,v in vars(c).items() if k!='id'} for c in state.cards_in_hand], 'rules':classifiers,
              'levels':config['levels'],'visible_blind':config.get('visible_blind_rule',{}),
              'flat_response_family':shared}
        portfolio_key=configuration_version(base)
        with d._snapshot(state) as handle:
            surface=None if typed else self._surface_response(handle,state,native,config)
            swap=(-1,-1)
            if surface is None and not typed and config['options'].get('response_surface',True):
                scales=[i for i,j in enumerate(state.jockers) if j.xmult not in (0,1)]
                if len(scales)==1 and scales[0]!=len(state.jockers)-1 and state.jockers[scales[0]].xmult>=1:
                    i,j=scales[0],len(state.jockers)-1
                    ordered=deepcopy(state);ordered.jockers[i],ordered.jockers[j]=ordered.jockers[j],ordered.jockers[i]
                    inputs=deepcopy(native);inputs['jockers'][i],inputs['jockers'][j]=inputs['jockers'][j],inputs['jockers'][i]
                    with d._snapshot(ordered) as reordered:surface=self._surface_response(reordered,ordered,inputs,config)
                    if surface is not None:swap=(i,j);self.suppressed['certified_scalar_order_swaps']+=1
            if surface is not None:
                stats,_=surface
                stats=self._score(handle,stats['_selected_slots'],swap)
                self.deal_cache[native_key]=(deepcopy(stats),swap)
                order=[r['id'] for r in config['jokers']]
                if swap!=(-1,-1):i,j=swap;order[i],order[j]=order[j],order[i]
                return stats,order
            portfolio=self.portfolios.get(portfolio_key) if shared else None
            if portfolio is None and origin is not None and shared:
                old_ids={c.id for c in origin}
                old_state=_native(config,origin,[c for c in config['deck'] if c.id not in old_ids],config['hands'],config['discards'],config['target'])
                old_base={**base,'held':[{k:v for k,v in vars(c).items() if k!='id'} for c in old_state.cards_in_hand]}
                old_portfolio=self.portfolios.get(configuration_version(old_base))
                if old_portfolio is not None:
                    indices={c.id:i for i,c in enumerate(state.cards_in_hand)}
                    old_ids={c.id for c in old_state.cards_in_hand};new_slots={i for i,c in enumerate(state.cards_in_hand) if c.id not in old_ids}
                    retained=[]
                    for slots in old_portfolio:
                        ids=[old_state.cards_in_hand[i].id for i in slots]
                        if all(i in indices for i in ids):retained.append(tuple(sorted(indices[i] for i in ids)))
                    new_actions=[slots for n in range(1,min(5,len(held))+1)
                                 for slots in combinations(range(len(held)),n) if new_slots.intersection(slots)]
                    portfolio=list(dict.fromkeys(retained+new_actions))
                    self.portfolios[portfolio_key]=portfolio
                    self.suppressed['unchanged_card_portfolio_reuse']+=1
            best=None;best_slots=None;type_best={}
            if portfolio is None:
                groups={};all_actions=[]
                actions=[slots for size in range(1,min(5,len(held))+1)
                         if config.get('visible_blind_rule',{}).get('required_play_count',0) in (0,size)
                         for slots in combinations(range(len(held)),size)]
                for slots,stats in zip(actions,self._many(handle,actions,config,state=state)):
                    if stats is None:continue
                    all_actions.append((slots,stats))
                    if typed and (stats['hand'] not in type_best or self._key(stats)>self._key(type_best[stats['hand']])):type_best[stats['hand']]=stats
                    groups.setdefault(stats['hand'],[]).append((self._key(stats),slots))
                    if best is None or self._key(stats)>self._key(best):best,best_slots=stats,slots
                if shared:
                    # Within a classified type and the constant nonnegative
                    # Chips/Mult family, both score axes are monotone. Retain
                    # their Pareto frontier, including guaranteed money.
                    # Held/rank/suit/copy effects do NOT use this shortcut.
                    portfolio=[]
                    for hand in groups:
                        axes={}
                        for slots,stats in all_actions:
                            if stats['hand']==hand:
                                axes[(stats['chips'],stats['mult'],stats['guaranteed_money'])]=slots
                        for value,slots in axes.items():
                            if not any(all(a>=b for a,b in zip(other,value)) and other!=value for other in axes):portfolio.append(slots)
                    self.portfolios[portfolio_key]=portfolio
                else:portfolio=[s for s,_ in all_actions]
                self.suppressed['portfolio_actions']+=len(all_actions)-len(portfolio)
            else:
                self.suppressed['reused_portfolios']+=1
                portfolio=[slots for slots in portfolio if config.get('visible_blind_rule',{}).get('required_play_count',0) in (0,len(slots))]
                for slots,stats in zip(portfolio,self._many(handle,portfolio,config,state=state)):
                    if stats is None:continue
                    if best is None or self._key(stats)>self._key(best):best,best_slots=stats,slots
            if best is None:raise Unsupported('no native current-deal response')
            # Native pair swaps, scored in C. This is a local ordering check,
            # with no global-order claim and no copied multiplication formula.
            best_swap=(-1,-1)
            for i,j in combinations(range(len(state.jockers)),2):
                stats=self._score(handle,best_slots,(i,j))
                if stats is None:continue
                if self._key(stats)>self._key(best):best=stats;best_swap=(i,j)
            best=self._score(handle,best_slots,best_swap)
            if typed:
                optimized={}
                for name,stats in type_best.items():
                    top=stats
                    for swap in combinations(range(len(state.jockers)),2):
                        candidate=self._score(handle,stats['_selected_slots'],swap)
                        if candidate is not None and self._key(candidate)>self._key(top):top=candidate
                    optimized[name]={k:top[k] for k in ('minimum_score','maximum_score','expected_awarded_score')}
                best['_type_best']=optimized
        order=[r['id'] for r in config['jokers']]
        if best_swap!=(-1,-1):i,j=best_swap;order[i],order[j]=order[j],order[i]
        self.deal_cache[native_key]=(deepcopy(best),best_swap)
        return best,order

    def _deals(self,config):
        deck=sorted(config['deck'],key=lambda c:tuple(str(v) for k,v in vars(c).items() if k!='id'))
        size=min(config['hand_size'],len(deck))
        total=comb(len(deck),size);limit=config['options'].get('exact_limit',128)
        exact=total<=limit
        count=config['options'].get('response_samples',config['options'].get('samples',8))
        rng=random.Random(config['options'].get('seed',0))
        if self.base_deck is None:self.base_deck=list(deck)
        old={c.id:c for c in self.base_deck};new=[c for c in deck if c.id not in old]
        unchanged=[c for c in deck if c.id in old and c==old[c.id]]
        if not exact and len(new)==1 and len(unchanged)==len(self.base_deck) and size<=len(unchanged):
            # Exact inclusion mass h/(N+1), then conditional current-deal
            # samples. Most added cards are NOT drawn: do not resimulate an
            # unrelated whole deck for each possible Standard-pack offer.
            inclusion=size/len(deck);small=min(count,2)
            originals=[rng.sample(self.base_deck,size) for _ in range(count)]
            deals=[(held,(1-inclusion)/count,None) for held in originals]
            for origin in originals[:small]:
                missing=rng.randrange(size)
                deals.append((origin[:missing]+origin[missing+1:]+new,inclusion/small,origin))
            self.suppressed['added_card_inclusion_strata']+=1
        else:
            plain=list(combinations(deck,size)) if exact else [rng.sample(deck,size) for _ in range(count)]
            deals=[(held,1/len(plain),None) for held in plain]
        return deals,exact

    def _responses(self,config):
        relevant=_effect_key(config)
        relevant['sampling']={k:config['options'].get(k) for k in ('seed','samples','response_samples','exact_limit','response_portfolio')}
        target_ops=[p['operation']['op'] for p in [config.get('transform'),*config.get('transform_queue',[])] if p]
        if not relevant['cash_sensitive'] and all(op in ('enhance','suit','rank_increment','copy','destroy','seal') for op in target_ops):relevant['money']=0
        key=configuration_version(relevant)
        if key in self.responses and config['options'].get('response_cache',True):
            self.suppressed['equivalent_native_inputs']+=1
            return self.responses[key]
        deals,exact=self._deals(config)
        tasks=[]
        for held,weight,origin in deals:
            if self.request is not None:self.request['sampled_hand']=[{k:v for k,v in vars(c).items() if k!='id'} for c in held]
            self._progress()
            current=copy_config(config);held=list(held)
            if current.get('transform'):
                held_ids={card.id for card in held}
                bag=[card for card in current['deck'] if card.id not in held_ids]
            else:
                bag=[]
            tasks.append((current,held,bag,origin,weight))

        def apply_deferred_tarot(task):
            current,held,bag,origin,weight=task
            if current.get('transform'):
                held,_,_=_deferred_tarot(current,held,bag,self.budget,
                    self.tarot_cache if config['options'].get('response_cache',True) else None)
            return current,held,origin,weight

        transformed_count=sum(bool(task[0].get('transform')) for task in tasks)
        call_bounds=[_deferred_tarot_call_bound(task) for task in tasks if task[0].get('transform')]
        parallel_safe=(self.budget is None or
                       all(bound is not None for bound in call_bounds) and
                       sum(call_bounds)<=self.budget[1]-self.budget[0])
        if transformed_count>1 and parallel_safe:
            from concurrent.futures import ThreadPoolExecutor
            import os
            workers=min(MAX_TAROT_WORKERS,transformed_count,os.cpu_count() or 1)
            with ThreadPoolExecutor(max_workers=max(1,workers),thread_name_prefix='buyer-tarot') as pool:
                transformed=list(pool.map(apply_deferred_tarot,tasks))
        else:
            transformed=[apply_deferred_tarot(task) for task in tasks]

        result=[]
        for current,held,origin,weight in transformed:
            stats,order=self._deal_response(current,held,origin=origin);result.append((stats,order,weight))
        self.calls+=len(result);self.responses[key]=(result,exact)
        return result,exact

    def evaluate(self,config,*,formation=True):
        def round_math(scores,hands,target,*,upper=False):
            if config['options'].get('statistical_suppression',True) and (max(scores)*hands<target or min(scores)>=target):
                average=sum(s*p for s,p in scores.items());clears=min(scores)>=target;used=1 if clears else hands
                self.suppressed['bounded_round_aggregations']+=1
                return {'clear':float(clears),'unused_hands':hands-used,'hands_used':used,
                        'expected_score':average*used,'capped_utility':1.0 if clears else average*hands/target}
            if config['options'].get('model','graph-v3') in ('graph-v3','graph-fast'):
                from .graph import compiled_round
                value=compiled_round(scores,hands,target)
                if value is not None:
                    self.suppressed['compiled_round_evaluations']+=1
                    return value
                self.suppressed['empirical_convolution_fallbacks']+=1
            return aggregate_round(scores,hands,target,upper=upper)
        if self.budget is None:self.budget=[0,config['options'].get('max_native_calls',200000)]
        inputs={k:v for k,v in config.items() if k not in ('offers','version','prices_paid','raw','graph_hand_probabilities','graph_component_references','_runtime','_graph_edits','_interests')}
        inputs['scoring']=_effect_key(config)
        inputs['future_tarot_market']={k:config['raw'].get(k,config['analysis'].get(k)) for k in ('generation','pricing','consumable_limit','consumables')}
        key=configuration_version({'formation':formation,'inputs':inputs})
        self.request={'key':key,'status':'hit' if key in self.cache else 'miss','ante':config['ante'],'money':config['money'],
                      'tarot_usage':config['tarot_usage'],'target':config['target'],'hands':config['hands'],
                      'discards':config['discards'],'jokers':[r.get('name') for r in config['jokers']],
                      'deck_size':len(config['deck']),'hand_size':config['hand_size'],'levels':dict(config['levels'])}
        self._progress()
        if key in self.cache and config['options'].get('response_cache',True):self.hits+=1;return deepcopy(self.cache[key])
        targets,source=horizon(config)
        tarot_growth=(config['options'].get('future_tarot_growth',True) and any(joker(r,config['deck'],config['raw'],fresh=r.get('_fresh',False)).effect=='JOCKER_TAROT_MULT' for r in config['jokers']))
        if (not tarot_growth and len(config['deck'])<=config['hand_size'] and config['hands']==1 and config['discards']==0
                and len(targets)>1 and not config.get('transform')):
            # A degenerate known deal needs no sampling or stochastic tree.
            # Preserve the exact native deterministic progression control.
            from .evaluate import Evaluator
            exact_engine=Evaluator();exact_engine.budget=self.budget
            result=exact_engine.evaluate(config,formation=formation)
            self.calls+=exact_engine.calls;self.cache[key]=deepcopy(result);return result
        rows,exact=self._responses(config)
        def distribution(field):
            result=Counter()
            for stats,_,weight in rows:result[stats[field]]+=weight
            return dict(result)
        def average(field):
            values={stats[field] for stats,_,_ in rows}
            return next(iter(values)) if len(values)==1 else sum(stats[field]*weight for stats,_,weight in rows)/sum(r[2] for r in rows)
        scores=distribution('expected_awarded_score');minimum=distribution('minimum_score');maximum=distribution('maximum_score')
        hands=config['hands'];alpha=config['options'].get('confidence_alpha',.05)
        round_low=round_math(minimum,hands,targets[0]);round_high=round_math(maximum,hands,targets[0],upper=True)
        avg=round_math(scores,hands,targets[0]);err=0 if exact else min(1,hands*sqrt(sum(r[2]**2 for r in rows)*log(2*len(rows)/alpha)/2))
        if not exact and len({r[2] for r in rows})>1:err=1.0
        cash=float(config['money']);alive=1.0;utility=0.0;unused_income=0.0;round_income=[]
        kind_index=('Small','Big','Boss').index(config['next_kind']) if config['next_kind'] in ('Small','Big','Boss') else None
        gamma=config['options'].get('gamma',1)
        working=copy_config(config);future_rows=rows;horizon_scores=[];horizon_hands=[]
        for t,target in enumerate(targets):
            if t:
                working['hands']=working['analysis'].get('next_blind',{}).get('base_hands',working['hands'])
                working['discards']=working['analysis'].get('next_blind',{}).get('base_discards',working['discards'])
                working['target']=target
                working.pop('visible_blind_rule',None)
                working['money']=max(working['cash_floor'],int(cash))
                future_rows,_=self._responses(working)
            future_distribution=Counter()
            for stats,_,weight in future_rows:future_distribution[stats['expected_awarded_score']]+=weight
            model=round_math(dict(future_distribution),working['hands'],target)
            horizon_hands.append(working['hands'])
            horizon_scores.append(sum(s*p for s,p in future_distribution.items()))
            utility+=gamma**t*alive*model['capped_utility']
            kind=('Small','Big','Boss')[(kind_index+t)%3] if kind_index is not None else 'unknown'
            income=sum(RULES['joker_profiles'].get(r.get('name'),{}).get('income_per_round',0)
                       for r in working['jokers'] if not r.get('debuffed'))
            reward=config['economy'].get('reward_by_kind',{}).get(kind,config['economy'].get('round_reward',0))
            bonus=model['unused_hands']*config['economy'].get('dollars_per_unused_hand',1)
            rent=config['economy'].get('rental_rate',3)*sum(bool(r.get('rental')) for r in working['jokers'])
            payout=alive*(bonus+model['clear']*(reward+income+interest(cash-rent,config['economy']))-rent)
            # Guaranteed per-play earnings are a model expectation here; they
            # never enter the observed wallet or an action affordability check.
            payout+=alive*sum(stats['guaranteed_money']*weight for stats,_,weight in future_rows)*model['hands_used']
            unused_income+=alive*bonus;cash+=payout;round_income.append(payout);alive*=model['clear']
            working=aggregate_progression(working,future_rows,model['hands_used'],kind)
            if alive==0 and config['options'].get('statistical_suppression',True):
                self.suppressed['unreachable_horizon_rounds']+=len(targets)-t-1
                break
        resale=sum(r.get('_values',{}).get('sell_value',r.get('sell_value',0)) for r in working['jokers'] if not r.get('eternal'))
        probabilities=formation_probabilities(config['deck'],config['hand_size'],
            jokers=[joker(r,config['deck'],config['raw'],fresh=r.get('_fresh',False)) for r in config['jokers']],
            samples=config['options'].get('formation_samples',32),seed=config['options'].get('seed',0),exact_limit=config['options'].get('exact_limit',128)) if formation else None
        median_score=next(s for s in sorted(scores) if sum(p for v,p in scores.items() if v<=s)>=.5)
        result={'native_component_means':{'chips':average('chips'),'mult':average('mult')},
            'mean_round_score':avg['expected_score'],'median_round_score':median_score*avg['hands_used'],
            'mean_score_per_played_hand':average('expected_awarded_score'),'minimum_modelled_round_score':min(minimum)*hands,
            'maximum_modelled_round_score':max(maximum)*hands,'clearance_margin':average('minimum_score')*hands/targets[0]-1,
            'clear_probability_interval':[max(0,round_low['clear']-err),min(1,round_high['clear']+err)],
            'model_clear_probability_interval':[round_low['clear'],round_high['clear']],
            'discounted_clearance_utility':utility,'terminal_cash':cash,'terminal_liquidation_wealth':cash+resale,
            'cash_after_purchase':config['money'],'next_interest':interest(config['money'],config['economy']),
            'expected_unused_hand_income':unused_income,'expected_unused_hands_next_blind':avg['unused_hands'],
            'expected_hands_used_next_blind':avg['hands_used'],'round_income_projection':round_income,
            'horizon_mean_score_per_hand':horizon_scores,'horizon_available_hands':horizon_hands,
            'hand_formation':probabilities,'played_hand_frequency':dict(Counter(r[0]['hand'] for r in rows)),
            'horizon_targets':targets,'horizon_source':source,'samples':len(rows),'exact':exact and hands==1,
            'sampling_cdf_error':err,'scenario_seed':config['options'].get('seed',0),'simulation_steps':0,
            'representative_joker_order':rows[0][1],
            'assumptions':['Repeated-hand score convolution assumes IID current-deal responses; no future card states are expanded.',
                'Discards and unknown boss rules are not simulated; declared growth/decay use aggregate event moments on current deals.',
                'Pareto action suppression is restricted to the deterministic constant Chips/Mult family; other effects evaluate all current selections.',
                'Joker order is checked with one native pair swap on the best retained selection.'],
            'scope':'conditional current-deal C response model; not calibrated full-run survival','model':'connections-v2'}
        result['scored_card_count_distribution']={count:sum(weight for stats,_,weight in rows if len(stats.get('scored_card_slots',[]))==count) for count in range(1,6)}
        result['expected_scored_card_count']=sum(weight*len(stats.get('scored_card_slots',[])) for stats,_,weight in rows)
        result['expected_suit_processings']=[sum(weight*stats.get('scored_suit_processings',[0]*4)[s] for stats,_,weight in rows) for s in range(4)]
        if config.get('announced_boss',{}).get('name')=='The Mouth':
            target=config['announced_boss']['score'];policies={}
            for name in sorted({name for stats,_,_ in rows for name in stats.get('_type_best',{})}):
                distribution=Counter();available=mean=0.0
                for stats,_,weight in rows:
                    option=stats.get('_type_best',{}).get(name)
                    score=option['expected_awarded_score'] if option else 0
                    distribution[score]+=weight;available+=weight*bool(option);mean+=weight*score
                outcome=round_math(dict(distribution),hands,target)
                policies[name]={'model_clear_probability':outcome['clear'],'mean_native_points_per_deal':mean,'availability_in_samples':available}
            chosen=max(policies,key=lambda name:(policies[name]['model_clear_probability'],policies[name]['mean_native_points_per_deal'])) if policies else None
            result['announced_boss_guard']={'boss':'The Mouth','target':target,'fixed_type':chosen,'policies':policies,
                **(policies[chosen] if chosen else {'model_clear_probability':0,'mean_native_points_per_deal':0}),
                'scope':'public announced boss; IID native current-deal fixed-type score aggregation; unavailable type scores zero; discards not credited'}
        if tarot_growth and len(targets)>1:
            from .tarot import project
            try:
                funded,trace=project(config,targets,round_math,self)
                objective=lambda p:(p['discounted_clearance_utility'],p['terminal_liquidation_wealth'],p['terminal_cash'])
                frozen={k:result[k] for k in ('discounted_clearance_utility','terminal_cash','terminal_liquidation_wealth')}
                selected=objective(funded)>objective(result)
                if selected:result.update(funded)
                result['tarot_projection']={**trace,'status':'conditional','selected':'funded_opportunities' if selected else 'no_future_purchase',
                    'frozen':frozen,'funded':{k:funded[k] for k in frozen}}
            except (Unsupported,d.Error,ValueError,KeyError) as error:
                result['tarot_projection']={'status':'unavailable','reason':str(error),'selected':'no_future_purchase'}
        result['evaluated_horizon_rounds']=len(result['horizon_mean_score_per_hand'])
        self.cache[key]=deepcopy(result);return result
