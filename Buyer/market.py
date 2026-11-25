"""Current market offers: public generation, paid options and revealed choices.

Forecasts use synthetic draws independent of the game. All poker scores and
target preparations use the existing C engine. Rerolls renew only shop_jokers;
an unopened pack is paid once and its contents are unknown until opened.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import replace, asdict
from itertools import combinations
from math import floor, sqrt, log
from pathlib import Path
import json
import random

import derrisor as d
from .model import (ROOT, JOKERS, CONSUMABLES, HANDS, RULES, Unsupported,
                    card, candidate, joker, evolve, normalize, expand_deck, copy_config)
from .pricing import context, cost, base_cost, editions
from .probability import item_distribution
from .evaluate import Evaluator, _native, _call

DATA=json.loads((ROOT/'human_data/buyer/market.json').read_text())
PACK_PHASES={'TAROT_PACK','PLANET_PACK','SPECTRAL_PACK','STANDARD_PACK','BUFFOON_PACK'}


def progression_left(config):
    kind=config['next_kind']
    if kind not in ('Small','Big','Boss'):return True
    return 3*(config['options'].get('final_ante',8)-config['ante'])+3-('Small','Big','Boss').index(kind)>1


def projection_key(config, projection, baseline):
    """Existing lexicographic objective, without an interest-reserve gate.

    Units stay distinct: immediate clearance, horizon utility, points/hand
    improvement while progression remains, terminal wealth, terminal cash.
    This priority does not claim a conversion of dollars to poker points.
    """
    enabled=config['options'].get('reinvest_surplus',RULES['shop_policy']['reinvest_surplus'])
    gain=max(0,projection['mean_score_per_played_hand']-baseline['mean_score_per_played_hand']) if enabled and progression_left(config) else 0
    return (projection['clear_probability_interval'][0],projection['discounted_clearance_utility'],
            gain,projection['terminal_liquidation_wealth'],projection['terminal_cash'])


def _catalog():
    result={**JOKERS,**CONSUMABLES}
    for name, hand in (('Eris','FLUSH_FIVE'),('Ceres','FLUSH_HOUSE'),('Planet X','FIVE_OF_A_KIND')):
        result[name]=dict(result[name],secret_hand=hand)
    return result


def generation(config, *, reroll=False):
    """Use actual rates; restore only names in the row removed by a reroll."""
    result=deepcopy(config['raw'].get('generation',config['analysis'].get('generation',{})))
    if not isinstance(result.get('eligible'),dict) or (reroll and not result.get('weights')):
        raise Unsupported('public generation rates and eligible pools are required')
    result.setdefault('weights',{})
    result.setdefault('fallbacks',DATA['fallbacks'])
    if reroll:
        if result.get('nonordinary_shop_tags'):
            raise Unsupported('public shop tags alter ordinary generation: '+str(result['nonordinary_shop_tags']))
        for row in config['offers']:
            if row.get('shop_area')=='jokers' or ('offers' in config['raw'] and row['kind'] not in ('Voucher','Booster')):
                if row['kind'] in result['eligible'] and row['name'] not in result['eligible'][row['kind']]:
                    result['eligible'][row['kind']].append(row['name'])
    return result


def _showman(config):
    return any(r.get('name')=='Showman' and not r.get('debuffed') for r in config['jokers'])


def _pick(weights, rng):
    total=sum(weights.values())
    if total<=0:raise Unsupported('empty generation distribution')
    draw=rng.random()*total
    for key,weight in sorted(weights.items()):
        draw-=weight
        if draw<0:return key
    return sorted(weights)[-1]


def _playing_card(config, rng, *, standard=False):
    rules=DATA['playing_cards'];vouchers={r.get('id') for r in config['raw'].get('vouchers',[])}
    illusion='v_illusion' in vouchers
    enhanced=(standard or illusion) and rng.random()<rules['enhanced_probability']
    row={'name':'Playing Card','kind':'Playing Card','rank_id':rng.randrange(2,15),
         'suit':rng.choice(['Hearts','Clubs','Diamonds','Spades'])}
    if enhanced:row['enhancement_key']=rng.choice(rules['enhancements'])
    if standard:
        # _no_neg=true skips the negative interval, extending polychrome.
        rate=context(config)['edition_rate']*rules['standard_edition_modifier']
        t=__import__('Buyer.pricing',fromlist=['RULES']).RULES['edition_thresholds']
        weights={'polychrome':min(1,t['polychrome']*rate)}
        weights['holo']=max(0,min(1,t['holo']*rate)-weights['polychrome'])
        weights['foil']=max(0,min(1,t['foil']*rate)-sum(weights.values()))
        weights['base']=1-sum(weights.values());edition=_pick(weights,rng)
        if rng.random()<rules['standard_seal_probability']:row['seal']=rng.choice(rules['seals'])
    elif illusion and rng.random()<rules['illusion_edition_probability']:
        edition=_pick(rules['illusion_edition_weights'],rng)
    else:edition='base'
    if edition!='base':row['edition_key']='e_'+edition
    return row


def _variants(config,name,probability,gen):
    kind='Joker' if name in JOKERS else CONSUMABLES[name]['type']
    modifiers=context(config);result=[]
    weights=editions(modifiers['edition_rate']) if kind=='Joker' else {'base':1}
    stickers=gen.get('stickers',{})
    for edition,pedition in weights.items():
        if not pedition:continue
        states=[({},1.0)]
        if kind=='Joker':
            compat=DATA['joker_compatibility'].get(name,{})
            ep=DATA['sticker_probabilities'];eternal=ep['eternal'] if stickers.get('eternal') and compat.get('eternal_compat') else 0
            perishable=ep['perishable'] if stickers.get('perishable') and compat.get('perishable_compat') else 0
            states=[({},1-eternal-perishable)]+[({'eternal':True},eternal),({'perishable':True,'perish_tally':5},perishable)]
            if stickers.get('all_eternal') and compat.get('eternal_compat'):states=[({'eternal':True},1)]
            if stickers.get('rental'):
                states=[({**flags,**({'rental':True} if rent else {})},p*(ep['rental'] if rent else 1-ep['rental']))
                        for flags,p in states for rent in (False,True)]
        for flags,p in states:
            if not p:continue
            astro=kind=='Planet' and any(r.get('name')=='Astronomer' and not r.get('debuffed') for r in config['jokers'])
            price=cost(base_cost(name,kind),modifiers,kind=kind,edition=edition,rental=flags.get('rental',False),astronomer=astro)
            row={'name':name,'kind':kind,'cost':price,'sell_value':max(1,floor(price/2)),**flags}
            if edition!='base':row['edition_key']='e_'+edition
            result.append((row,probability*pedition*p))
    return result


def _options(config,gen,excluded,*,pack_kind=None,slot=0):
    """Conditional next-slot mass, including duplicate exclusion and specials."""
    source=deepcopy(gen);weights=source['weights'];vouchers={r.get('id') for r in config['raw'].get('vouchers',[])}
    mechanism='shop'
    if pack_kind:
        mechanism={'Arcana':'tarot_pack','Celestial':'planet_pack','Spectral':'spectral_pack','Buffoon':'joker_pack','Standard':'shop','ArcanaBase':'tarot_pack'}[pack_kind]
        if pack_kind=='Standard':return [(None,1.0)]
        if pack_kind=='Arcana' and 'v_omen_globe' in vouchers:
            # Both ordinary pools are independent of shop category rates.
            left=_options(config,gen,excluded,pack_kind='ArcanaBase',slot=slot)
            right=_options(config,gen,excluded,pack_kind='Spectral',slot=slot)
            p=DATA['omen_globe_spectral_probability']
            return [(r,w*(1-p)) for r,w in left]+[(r,w*p) for r,w in right]
    if pack_kind=='ArcanaBase':mechanism='tarot_pack'
    owned=[r.get('name') for r in config['jokers']+config['raw'].get('consumables',[])]
    dist=item_distribution(_catalog(),source,mechanism=mechanism,owned=owned,displayed=excluded,
        showman=_showman(config),played_hands=[HANDS.get(h,h) for h in config['analysis'].get('played_hand_types',[])])
    ordinary=dist.get('unconditional_individual',dist.get('individual',{}))
    if pack_kind=='Celestial' and slot==0 and gen.get('telescope_hand') and 'v_telescope' in vouchers:
        name=next((n for n,r in CONSUMABLES.items() if r.get('pairplay',{}).get('item',{}).get('hand')==HANDS.get(gen['telescope_hand'],gen['telescope_hand'])),None)
        if name:ordinary={name:1.0}
    output=[]
    for name,p in ordinary.items():
        if not p:continue
        if name in ('The Soul','Black Hole'):
            output.append(({'name':name,'kind':'Spectral','cost':0},p));continue
        output.extend(_variants(config,name,p,gen))
    if not pack_kind and weights.get('Playing Card',0):
        # Card fronts/enhancements are drawn lazily from their verified model.
        output.append((None,weights['Playing Card']/sum(weights.values())))
    if not output:raise Unsupported('no modelled public generation outcomes')
    if abs(sum(p for _,p in output)-1)>1e-8:raise Unsupported('public generation probability mass is incomplete')
    return output


def _identity(row,counts):
    signature=json.dumps({k:v for k,v in row.items() if k not in ('id','cost','sell_value')},sort_keys=True,separators=(',',':'))
    counts[signature]+=1
    row['id']='forecast:'+signature+':'+str(counts[signature])
    return row


def worlds(config, *, slots, pack_kind=None):
    """Exact small finite layouts; otherwise IID synthetic full-layout samples."""
    gen={'weights':{},'eligible':{}} if pack_kind=='Standard' else generation(config,reroll=not pack_kind)
    limit=config['options'].get('offer_exact_limit',DATA['computation']['offer_exact_limit'])
    exact=[];expanded=0
    def visit(rows,excluded,probability,counts):
        nonlocal expanded
        if len(rows)==slots:
            exact.append((rows,probability));return
        options=_options(config,gen,excluded,pack_kind=pack_kind,slot=len(rows))
        if any(r is None for r,_ in options):raise OverflowError
        for row,p in options:
            expanded+=1
            if expanded>limit:raise OverflowError
            nextcounts=counts.copy()
            row=_identity(deepcopy(row),nextcounts)
            visit(rows+[row],excluded+[row['name']],probability*p,nextcounts)
    try:
        visit([],[],1.0,Counter())
        return exact,True
    except OverflowError:
        pass
    samples=config['options'].get('offer_samples',DATA['computation']['offer_samples'])
    rng=random.Random(config['options'].get('market_seed',DATA['computation']['market_seed']))
    output=[]
    for _ in range(samples):
        rows=[];counts=Counter()
        for slot in range(slots):
            options=_options(config,gen,[r['name'] for r in rows],pack_kind=pack_kind,slot=slot)
            i=_pick({i:p for i,(_,p) in enumerate(options)},rng)
            row=deepcopy(options[i][0])
            if row is None:
                row=_playing_card(config,rng,standard=pack_kind=='Standard')
                row['cost']=cost(1,context(config),kind='Playing Card',edition=str(row.get('edition_key','base')).removeprefix('e_'))
                row['sell_value']=max(1,floor(row['cost']/2))
            rows.append(_identity(row,counts))
        output.append((rows,1/samples))
    return output,False


def pack_spec(offer):
    """Public shape only; never inspect an unopened pack's future contents."""
    spec=offer.get('pack')
    if spec is None:spec=DATA['packs'].get(offer.get('center_key'))
    if spec is None:
        matches=[v for v in DATA['packs'].values() if v['name']==offer.get('name')]
        spec=matches[0] if matches else None
    if not isinstance(spec,dict) or spec.get('kind') not in ('Arcana','Celestial','Spectral','Buffoon','Standard'):
        raise Unsupported('public pack kind/size/choices metadata is missing')
    if type(spec.get('size')) is not int or type(spec.get('choose')) is not int or not 1<=spec['choose']<=spec['size']<=8:
        raise Unsupported('invalid public pack size or number of choices')
    return spec


def _attach_hand(config, rows):
    """Match only currently face-up hand facts to the anonymous owned multiset."""
    result=deepcopy(config);available=list(range(len(result['deck'])));held=[]
    for row in rows:
        if row.get('face_down') or row.get('hidden'):raise Unsupported('pack target card is not publicly visible')
        value=card(row,row['id'])
        index=next((i for i in available if replace(result['deck'][i],id=value.id)==value),None)
        if index is None:raise Unsupported('public pack hand contradicts full deck composition')
        available.remove(index);result['deck'][index]=value;held.append(value)
    result['raw']['editable_card_ids']=[c.id for c in held]
    result['raw']['editable_hand_cards']=held
    return result


def _targeted_offer(config,row,evaluator):
    name=row['name'];operation=RULES['tarot_transforms'].get(name,DATA['pack_direct_effects'].get(name))
    if not operation:return row
    if operation['op'] in ('cash_double','sell_total','all_planets','generate_consumables','random_edition','copy_consumable','random_deck_addition'):return row
    held=config['raw'].get('editable_hand_cards',[])
    if not held:raise Unsupported('pack effect requires a public or synthetic pack hand')
    from .response import _effect_key
    from .history import configuration_version
    cache_key=configuration_version({'effect':name,'native':_effect_key(config),
        'held':[asdict(c) for c in held],'target':config['target']})
    cache=getattr(evaluator,'target_cache',None)
    if cache is None:cache={};evaluator.target_cache=cache
    if cache_key in cache:return {**row,'targets':list(cache[cache_key])}
    spec=CONSUMABLES.get(name,{}).get('pairplay',{}).get('item')
    if spec:
        held_ids={c.id for c in held}
        state=_native(config,held,[c for c in config['deck'] if c.id not in held_ids],config['hands'],config['discards'],config['target'],preserve_order=True)
        state.items=[d.Item('pack-target',**spec)]
        if config['options'].get('direct_pack_targets',True):
            # A revealed pack requires immediate use. The native mandatory
            # domain has the same current-action comparator; keeping the
            # consumable is not an executable pack action.
            if evaluator.budget[0]>=evaluator.budget[1]:raise Unsupported('native response budget exhausted')
            evaluator.budget[0]+=1
            decision=d.item_targets(state)
            if hasattr(evaluator,'suppressed'):evaluator.suppressed['optional_pack_decisions_avoided']+=1
        else:
            decision=_call(state,evaluator.budget,allow_discard=False)
            if decision['action']['type'] not in ('USE_CONSUMABLE','USE_PLANET'):
                if evaluator.budget[0]>=evaluator.budget[1]:raise Unsupported('native response budget exhausted')
                evaluator.budget[0]+=1;decision=d.item_targets(state)
        targets=[t['id'] for t in decision['action'].get('targets',[])]
        if operation['op']=='copy':targets.reverse()
        row={**row,'targets':targets}
    elif operation['op']=='destroy':
        count=min(operation['count'],len(held)-1);best=None
        for selected in combinations(held,count):
            ids={c.id for c in selected};rest=[c for c in held if c.id not in ids]
            r=_call(_native(config,rest,[],config['hands'],0,config['target']),evaluator.budget,allow_discard=False)
            key=(r['evaluation']['expected_awarded_score'],tuple(sorted(ids)))
            if best is None or key>best[0]:best=(key,ids)
        if best:row={**row,'targets':sorted(best[1])}
    else:raise Unsupported('no native pack target policy')
    if not row.get('targets'):raise Unsupported('pack effect has no modelled legal targets')
    cache[cache_key]=list(row['targets'])
    return row


def _offer_key(row):
    return json.dumps({k:v for k,v in row.items() if k not in ('id','_fresh','targets')},sort_keys=True,default=str)


def best_observed(config, offers, evaluator, baseline, *, choices=None, pack=False, excluded=None,singletons=None):
    """Choose feasible purchases/choices after seeing a complete offer layout.

    Shared money, slots, replacement sales, order and combined effects are
    applied to copied configurations. A pack choice costs zero; pack cost is
    paid by the caller. Unknown options remain skippable exclusions.
    """
    excluded=excluded if excluded is not None else Counter()
    from .priorities import parameters, safe
    strict_floor=parameters(config)['require_absolute_floor']
    seen={};initial_sales={r['id'] for r in config['jokers']}
    def visit(current,remaining,left,projection=None):
        key=(tuple(r['id'] for r in remaining),json.dumps(current,sort_keys=True,default=str))
        if key in seen:return seen[key]
        if projection is None:projection=evaluator.evaluate(current,formation=False)
        best=(current,projection,[])
        if left<=0:return best
        for index,original in enumerate(remaining):
            row=deepcopy(original)
            if pack:row.update(cost=0,_pack_use=True)
            alternatives=[None]
            if not pack and row.get('kind')=='Joker':
                alternatives += [j['id'] for j in current['jokers'] if j['id'] in initial_sales and not j.get('eternal')]
            for sell in alternatives:
                try:
                    if pack:row=_targeted_offer(current,row,evaluator)
                    changed=candidate(current,row,sell=sell)
                    classify=singletons is not None and left==(len(offers) if choices is None else choices) and sell is None
                    single=evaluator.evaluate(changed,formation=False) if strict_floor or classify else None
                    if strict_floor:
                        allowed,reason=safe(config,changed,single,baseline)
                        if not allowed:raise Unsupported(reason)
                    if classify:
                        rank=projection_key(config,single,baseline);reference=projection_key(config,projection,baseline)
                        singletons[_offer_key(original)]={'name':original.get('name'),'kind':original.get('kind'),'cost':original.get('cost'),
                            'favorable':rank>reference,'priority':list(rank),'reference_priority':list(reference)}
                    result=visit(changed,remaining[:index]+remaining[index+1:],left-1,single)
                    if projection_key(config,result[1],baseline)>projection_key(config,best[1],baseline):
                        effective={**row,'cost':changed.get('prices_paid',{}).get(row['id'],row['cost'])}
                        best=(result[0],result[1],[{'row':effective,'sell':sell}]+result[2])
                except (Unsupported,d.Error,ValueError) as error:
                    if 'budget' in str(error):raise
                    excluded[row.get('name','unknown')+': '+str(error)]+=1
        seen[key]=best
        return best
    return visit(config,list(offers),len(offers) if choices is None else choices)


def _mixture(values, exact, baseline, alpha, iid):
    keys=('mean_round_score','mean_score_per_played_hand','discounted_clearance_utility','terminal_cash',
          'terminal_liquidation_wealth','cash_after_purchase','next_interest','clearance_margin')
    total=sum(p for _,p in values)
    result={k:sum(p*r[k] for r,p in values)/total for k in keys}
    for key in ('expected_unused_hand_income','expected_hands_used_next_blind','expected_unused_hands_next_blind'):
        if all(key in r for r,_ in values):result[key]=sum(p*r[key] for r,p in values)/total
    for key in ('clear_probability_interval','model_clear_probability_interval'):
        result[key]=[sum(p*r[key][i] for r,p in values)/total for i in range(2)]
    result['surplus_reinvestment_gain']=max(0,result['mean_score_per_played_hand']-baseline['mean_score_per_played_hand'])
    result['offer_distribution_exact']=exact;result['offer_scenarios']=len(values)
    squared_weights=sum(p*p for _,p in values)/(total*total)
    result['offer_effective_sample_size']=None if exact else 1/squared_weights
    result['offer_probability_error']=0 if exact else min(1,sqrt(log(2/alpha)*squared_weights/2))
    result['offer_confidence_level']=1-alpha
    result['probability_interval_scope']='weighted conditional player-model intervals; outer offer integration error is reported separately'
    if not exact and iid and len(values)>1:
        n=len(values);mu=result['mean_score_per_played_hand']
        result['offer_score_standard_error']=sqrt(sum((r['mean_score_per_played_hand']-mu)**2 for r,_ in values)/(n*(n-1)))
    else:result['offer_score_standard_error']=0 if exact else None
    return result


def apply_shop_tags(config, rows, tags):
    """Public next-shop rules on synthetic offers; never grant an owned Joker.

    Edition tags claim only an uneditioned Joker. Others remain pending; no
    free Joker is assumed before the Blind or guaranteed in the first row.
    Coupon sell values are computed before its zero-cost flag, as in Balatro.
    """
    from .skips import DATA as SKIPS
    result=deepcopy(rows);applied=[];pending=[]
    for key in tags:
        rule=SKIPS.get('shop_rewards',{}).get(key)
        if rule is None:raise Unsupported('Skip shop reward not modelled: '+str(key))
        if rule.get('all_free'):
            for row in result:row['cost']=0
            applied.append(key);continue
        row=next((r for r in result if r['kind']=='Joker' and not r.get('edition_key')),None)
        if row is None:pending.append(key);continue
        edition=rule['edition'];row['edition_key']='e_'+edition
        price=cost(base_cost(row['name'],'Joker'),context(config),kind='Joker',edition=edition,rental=row.get('rental',False))
        row['cost']=0;row['sell_value']=max(1,floor(price/2))
        applied.append(key)
    return result,applied,pending


def forecast(config, evaluator, baseline, *, offer=None, shop_tags=None):
    """E[value of legal choices AFTER revelation], minus actual paid costs.

    Fixed current packs/vouchers are never regenerated by a reroll. Every
    world may buy multiple revealed items subject to its same shared cash.
    No mandatory interest reserve or default reroll-count cap is imposed.
    """
    if offer is not None and config['options'].get('model','graph-v3')=='graph-v3' and pack_spec(offer)['kind'] in ('Arcana','Celestial','Spectral'):
        from .strategy import pack_forecast
        return pack_forecast(config,evaluator,baseline,offer)
    if config['options'].get('model')=='graph-fast':
        from .fast import forecast as graph_forecast
        return graph_forecast(config,evaluator,baseline,offer=offer,shop_tags=shop_tags)
    pack=offer is not None
    if pack:
        spec=pack_spec(offer);slots=spec['size'];paid_cost=offer['cost'];choices=spec['choose']
        if spec['kind']=='Celestial' and any(row.get('name')=='Astronomer' and not row.get('debuffed') for row in config['jokers']):
            paid_cost=0
    else:
        gen=generation(config,reroll=shop_tags is None);slots=gen.get('slots_per_reroll');paid_cost=0 if shop_tags is not None else config['analysis'].get('reroll_cost');choices=None
    if type(slots) is not int or not 1<=slots<=8:raise Unsupported('observed renewed slot count is missing or invalid')
    if type(paid_cost) is not int or paid_cost<0:raise Unsupported('observed market cost is missing or invalid')
    if config['money']-paid_cost<config['cash_floor']:raise Unsupported('market action is unaffordable')
    if not pack and shop_tags is None and 'max_rerolls_per_shop' in config['options'] and config['options'].get('rerolls_used',0)>=config['options']['max_rerolls_per_shop']:
        raise Unsupported('explicit user reroll limit reached')
    paid=copy_config(config);paid['money']-=paid_cost
    layouts,exact=worlds(config,slots=slots,pack_kind=spec['kind'] if pack else None)
    layouts_exact=exact
    values=[];excluded=Counter();selected=Counter();beneficial=spend=sale_income=0.0;singletons={}
    sale_prices={j['id']:j.get('sell_value',0) for j in config['jokers']}
    applied_tags=Counter();unapplied_tags=Counter()
    for number,(rows,probability) in enumerate(layouts):
        callback=getattr(evaluator,'on_progress',None)
        if callback is not None:callback({'stage':'market_layout','layout_index':number+1,'layout_count':len(layouts),
            'items':[r.get('name') for r in rows],'forecast':offer.get('name') if pack else 'reroll','cost':paid_cost,'choices':choices})
        current=copy_config(paid)
        if shop_tags:
            rows,applied,pending=apply_shop_tags(config,rows,shop_tags)
            for key in applied:applied_tags[key]+=probability
            for key in pending:unapplied_tags[key]+=probability
        if pack and spec['kind'] in ('Arcana','Spectral'):
            rng=random.Random(f"{config['options'].get('market_seed',0)}:pack-hand:{number}")
            available=current['analysis'].get('available_deck')
            if available:
                pool=expand_deck(available,prefix='public-pack-hand')
                sample=rng.sample(pool,min(current['hand_size'],len(pool)))
                current=_attach_hand(current,[asdict(c) for c in sample])
            else:
                sample=rng.sample(current['deck'],min(current['hand_size'],len(current['deck'])))
                current['raw']['editable_hand_cards']=sample
                current['raw']['editable_card_ids']=[c.id for c in sample]
            exact=False
        retained=[] if pack else [row for row in config['offers'] if row['kind']!='Booster' and
            row.get('shop_area')!='jokers' and (row['kind']=='Voucher' or 'offers' not in config['raw'])]
        _,projection,steps=best_observed(current,rows+retained,evaluator,baseline,choices=choices,pack=pack,excluded=excluded,
                                       singletons=singletons if not pack else None)
        values.append((projection,probability))
        spend+=probability*(paid_cost+sum(step['row']['cost'] for step in steps))
        sale_income+=probability*sum(sale_prices.get(step['sell'],0) for step in steps)
        beneficial+=probability*bool(steps)
        for step in steps:selected[step['row']['name']]+=probability
    total=sum(p for _,p in values)
    spend/=total;beneficial/=total;sale_income/=total
    selected={k:v/total for k,v in selected.items()}
    prediction=_mixture(values,exact,baseline,config['options'].get('confidence_alpha',DATA['computation']['confidence_alpha']),iid=not layouts_exact)
    encounter=None
    if not pack and shop_tags is None:
        from .connections import favorable_encounter
        try:
            groups={};known=favorable=0.0
            for row,p in _options(config,generation(config,reroll=True),[]):
                if row is None:raise ValueError('playing-card variants use a sampled current-deal model')
                k=_offer_key(row);positive=singletons.get(k,{}).get('favorable',False)
                if k in singletons:known+=p
                if positive:favorable+=p
                group=(row['kind'],JOKERS.get(row['name'],{}).get('rarity','ordinary'))
                names=groups.setdefault(group,{})
                mass,hit=names.get(row['name'],(0,0));names[row['name']]=(mass+p,hit+p*positive)
            inputs=[]
            for names in groups.values():
                weights=[p for p,_ in names.values()]
                if max(weights)-min(weights)>1e-9:raise ValueError('nonuniform item pool requires the conditional layout integration')
                inputs.append({'weight':sum(weights),'favorable':[hit/p for p,hit in names.values()]})
            chance=favorable_encounter(inputs,slots,replacement=_showman(config))
            encounter={'probability':chance,'favorable_first_slot_mass':favorable,'evaluated_first_slot_mass':known,
                'unclassified_first_slot_mass':max(0,1-known),'exact_for_classified_event':True,
                'scope':'at least one classified favorable affordable singleton; no sale; other outcomes remain unclassified; not the probability of a winning run'}
        except (ValueError,Unsupported) as error:encounter={'status':'conditional_layout_model','reason':str(error)}
    pack_fields={}
    if pack:
        # A sampled Standard/Buffoon outcome is useful evidence about its
        # marginal benefit, but cannot promise that an unseen item saves the
        # next Blind. Keep this estimate separate from current safety.
        from .connections import features
        from .graph import base_value
        from .strategy import dollar_value
        sensitive=paid_cost and any('money' in features(j) or j.get('engine') for j in config['jokers'])
        reference=evaluator.evaluate(paid,formation=False) if sensitive else baseline
        expected_gain=sum(p*log(max(1,r['mean_score_per_played_hand'])/max(1,reference['mean_score_per_played_hand'])) for r,p in values)/total
        net=expected_gain+dollar_value(config,-paid_cost)+base_value(offer,config)['value']
        pack_fields=dict(model='conditional-native-estimate',conditional_reveal_estimate=prediction,
            graph_expected_gain=expected_gain,strategic_net_utility=net,
            eligible=net>__import__('Buyer.policies',fromlist=['current']).current(config)['packs']['minimum_net_utility'],
            simulated_layouts=len(layouts),
            limitations=['Complex card/Joker interactions retain a bounded conditional native estimate.',
                'Unseen pack outcomes provide no current survival credit.'])
        prediction=deepcopy(reference)
        prediction.update(cash_after_purchase=paid['money'],
            next_interest=__import__('Buyer.evaluate',fromlist=['interest']).interest(paid['money'],paid['economy']),
            terminal_cash=reference['terminal_cash']-(0 if sensitive else paid_cost),
            terminal_liquidation_wealth=reference['terminal_liquidation_wealth']-(0 if sensitive else paid_cost),
            graph_expected_gain=expected_gain,strategic_net_utility=net,
            forecast_scope='paid current-build reference; conditional outcome utility is reported separately')
    return {'status':'evaluated','cost':paid_cost,'slots':slots,'choices':choices,'prediction':prediction,
            **pack_fields,
            'favorable_encounter':encounter,
            'classified_item_cache':list(singletons.values()),
            'selected_items_expected_count':dict(selected),'probability_any_purchase':beneficial,
            'expected_total_spend':spend,'expected_sale_income':sale_income,'expected_net_spend':spend-sale_income,
            'mean_purchase_price':(spend-paid_cost)/sum(selected.values()) if selected else None,
            'excluded_choices':dict(excluded),
            'information_scope':'public pools; synthetic joint offers; choices optimized only after revelation',
            'reward_tags_applied_expected_count':dict(applied_tags),'reward_tags_pending_expected_count':dict(unapplied_tags),
            'reveal_kind':'pack' if pack else 'next_shop' if shop_tags is not None else 'reroll',
            'renewed_areas':[] if pack else ['jokers'],
            'retained_areas':[] if pack else ['boosters','vouchers','consumables'],
            'scope':'one paid reveal then feasible supported purchases/choices; later paid pack reveals are re-evaluated from the next real snapshot; unknown effects may be skipped'}


def analyze_pack(snapshot,*,profile=None):
    """Value only revealed choices, with no second pack charge or storage slot."""
    config=normalize(snapshot) if profile is None else normalize(snapshot,profile=profile)
    game=config['raw'];rows=game.get('pack',{}).get('cards')
    choices=game.get('pack',{}).get('choices_left')
    if game.get('phase') not in PACK_PHASES or not isinstance(rows,list) or type(choices) is not int or choices<1:
        raise Unsupported('open pack choices are missing or invalid')
    from .policies import current,needs_graph
    pack_policy=current(config)['packs']
    if not pack_policy.get('choose',True):
        return {'status':'evaluated','action':{'type':'skip_pack'},'choices_left':choices,
                'reason':'configured to skip revealed pack','profile':config['_profile']}
    config=_attach_hand(config,game.get('hand',[]))
    options=[]
    for row in rows:
        if row.get('face_down') or row.get('hidden'):continue
        value=deepcopy(row);value['name']=row.get('name');value['kind']=row.get('kind',row.get('set'))
        if value['kind'] in ('Default','Enhanced'):value['kind']='Playing Card'
        value['cost']=0;options.append(value)
    if config['options'].get('model')=='graph-fast':
        from .fast import analyze_pack as graph_pack
        return graph_pack(config,options,choices)
    from .response import make_evaluator
    from .strategy import item_value,strategic_config,economic_value
    from .priorities import identify,risk_budget,safe
    from .purchase import _plan,_key
    evaluator=make_evaluator(config);baseline=evaluator.evaluate(config,formation=False);excluded=Counter()
    evaluator.budget[1]=config['options'].get('max_market_native_calls',DATA['computation']['response_native_calls'])
    if config['options'].get('model','graph-v3')!='graph-v3':
        _,projection,steps=best_observed(config,options,evaluator,baseline,choices=choices,pack=True,excluded=excluded)
        first=steps[0]['row'] if steps else None
    else:
        jobs=[];projection=baseline;first=None
        for row in options:
            decision=identify(row,config)
            if decision and decision['definitive'] and not decision['buy']:
                excluded[row['name']+': configured rejection']+=1;continue
            detail=item_value(row,config,baseline)
            if needs_graph(row,config):
                from .connections import priority as graph_priority
                decision=identify(row,config,extra=dict(graph_strength=graph_priority(row,strategic_config(config,baseline))[0][0],
                    growth_strength=detail.get('growth',{}).get('value',0)))
                if decision and decision['definitive'] and not decision['buy']:
                    excluded[row['name']+': configured rejection']+=1;continue
            priority=max(current(config)['item_priorities'].get(row['name'],0),decision['priority'] if decision else 0)
            jobs.append((priority,detail['value']+(decision or {}).get('strategic_value',0),row,detail))
        best_key=None
        for priority,value,row,detail in sorted(jobs,key=lambda j:(-j[0],-j[1],str(j[2]['id']))):
            try:
                chosen=_targeted_offer(config,{**row,'_pack_use':True},evaluator)
                changed=candidate(config,chosen)
                evaluated=evaluator.evaluate(changed,formation=False)
                allowed,reason=safe(config,changed,evaluated,baseline)
                if not allowed:raise Unsupported(reason)
                immediate=evaluated['mean_score_per_played_hand']>baseline['mean_score_per_played_hand'] or changed['money']>config['money']
                if value<=0 and priority<=0 and not immediate:raise Unsupported('no supported marginal gain')
                if 'minimum_pick_utility' in pack_policy and value<pack_policy['minimum_pick_utility']:
                    raise Unsupported('revealed item below the configured utility floor')
                # Revealed choices share the shop's guard and ranking rule.
                # In the secure zone, rank net graph value before a marginal
                # difference in survival; below the floor, survival stays first.
                ranking=_plan(changed,[chosen],[],evaluated,baseline,str(chosen['id']))
                ranking['strategic_utility']=value-ranking['policy_base_value']
                ranking['net_synergy_value']=0
                ranking['economic_utility']=economic_value(changed,evaluated,baseline)
                ranking['policy_priority']=priority
                from .purchase import _net_graph_value
                ranking['net_graph_value']=_net_graph_value(ranking)
                key=_key(ranking)
                if best_key is None or key>best_key:
                    best_key=key;projection=evaluated;first=chosen
            except (Unsupported,d.Error,ValueError,KeyError,TypeError) as error:excluded[row['name']+': '+str(error)]+=1
    action={'type':'choose_pack_item','id':first['id']} if first else {'type':'skip_pack'}
    if first and first.get('targets'):
        if game.get('shop_analysis',{}).get('market_schema_version')!=1:
            raise Unsupported('Reopen Balatro to load native pack target selection before using this choice')
        action['cards']=first['targets']
    return {'status':'evaluated','action':action,'choices_left':choices,'baseline':baseline,
            'prediction':projection,'excluded_choices':dict(excluded),'pack_cost_already_paid':True,
            'safety_policy':risk_budget(config,baseline),'profile':config['_profile'],
            'scope':'one revealed choice, native target/safety check, then reobserve; no successor choice tree',
            'native_calls':evaluator.budget[0]}


def analyze_held(snapshot):
    """Free, non-targeted resources already owned, restricted to legal API IDs."""
    config=normalize(snapshot)
    from .policies import current
    hold=current(config).get('inventory',{}).get('hold_consumables',[])
    legal={r.get('id') if isinstance(r,dict) else r for a in snapshot.get('actions_available',[]) if a.get('type')=='use_consumable' for r in a.get('parameters',{}).get('id',{}).get('item_ids',[])}
    rows=[]
    for row in config['raw'].get('consumables',[]):
        kind=row.get('kind',row.get('set'))
        op=RULES['tarot_transforms'].get(row.get('name'),{}).get('op')
        if row.get('name') not in hold and row['id'] in legal and (kind=='Planet' or op in ('generate_consumables','random_edition')):
            rows.append({**row,'kind':kind,'cost':0})
    if not rows:return None
    from .fast import analyze_pack as graph_pack
    return graph_pack(config,rows,1,held=True)
