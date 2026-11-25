"""Current-state strategic interests and finite-population reveal utilities.

Utilities are dimensionless policy values, never invented native poker scores
or run-win probabilities. Every scoring safety check stays with the C scorer.
"""
from collections import Counter
from copy import deepcopy
from math import comb, log, log1p

import derrisor as d
from .model import CONSUMABLES,HANDS,RULES,Unsupported,joker
from .policies import current
from .history import configuration_version
from .hand_stats import composition,rank_selection,TYPES
from .context_graph import mechanics,contributions,context,intrinsic
from .connections import interaction
from .graph import straight_probability,pack_value


def dollar_value(config,amount):
    reference=max(1,config['economy'].get('interest_cap',25))
    available=max(0,config['money']-config['cash_floor'])
    if available+amount<0:return float('-inf')
    return log((reference+available+amount)/(reference+available))


def economic_value(config,prediction,baseline):
    """Cash plus modeled unused-hand income, at the same liquidity scale.

    A fractional expected hand is worth its actual payout, not an absolute
    lexicographic preference over every longer-term build improvement.
    """
    reference=max(1,config['economy'].get('interest_cap',25))
    before=max(0,baseline['cash_after_purchase']-config['cash_floor'])+baseline.get('expected_unused_hand_income',0)
    after=max(0,config['money']-config['cash_floor'])+prediction.get('expected_unused_hand_income',0)
    return log((reference+after)/(reference+before))


def interests(config,baseline):
    signature=configuration_version({**{k:config.get(k) for k in ('deck','jokers','hand_size','levels','money','_runtime')},
        'references':baseline.get('native_component_means',{})})
    old=config.get('_interests')
    if old and old['signature']==signature:return old
    deck=config['deck'];jokers=[joker(r,deck,config['raw'],fresh=r.get('_fresh',False)) for r in config['jokers']]
    effects={j.effect for j in jokers};required=4 if 'JOCKER_FOUR_FINGERS' in effects else 5
    available=dict((baseline.get('hand_formation') or {}).get('probabilities',{}))
    ranks=composition(deck,config['hand_size'],{},required_flush=required)
    available.update({h:p for h,p in ranks.items() if h in set(HANDS.values())})
    available['HIGH_CARD']=1.0
    counts=Counter(c.level for c in deck if c.enchant!='ENCHANT_STONE')
    available['STRAIGHT']=straight_probability([counts[r] for r in range(2,15)],len(deck),min(config['hand_size'],len(deck)),required,'JOCKER_SHORTCUT' in effects)
    if 'JOCKER_SMEARED' in effects:
        # Union of the two color counts is disjoint for h < 2*required;
        # for larger hands subtract their exact joint hypergeometric event.
        colors=[sum((c.nipe in (0,2))==red for c in deck if c.enchant!='ENCHANT_STONE') for red in (True,False)]
        if not any(c.enchant=='ENCHANT_WILD' for c in deck):
            n=len(deck);h=min(config['hand_size'],n);den=comb(n,h);p=0
            for a in range(min(colors[0],h)+1):
                for b in range(min(colors[1],h-a)+1):
                    other=h-a-b
                    if a>=required or b>=required:p+=comb(colors[0],a)*comb(colors[1],b)*(comb(n-sum(colors),other) if 0<=other<=n-sum(colors) else 0)/den
            available['FLUSH']=p
    weights=current(config)['hand_weights'];potential={}
    def contains(actual,wanted):
        if actual==wanted or wanted=='HIGH_CARD':return True
        full=actual in ('FULL_HOUSE','FLUSH_HOUSE');four=actual in ('FOUR_OF_A_KIND','FIVE_OF_A_KIND','FLUSH_FIVE')
        return ((wanted=='PAIR' and (actual in ('TWO_PAIR','THREE_OF_A_KIND') or full or four)) or
            (wanted=='THREE_OF_A_KIND' and (full or four)) or (wanted=='TWO_PAIR' and full) or
            (wanted=='FOUR_OF_A_KIND' and four) or (wanted=='FULL_HOUSE' and full) or
            (wanted=='FLUSH' and actual in ('STRAIGHT_FLUSH','FLUSH_HOUSE','FLUSH_FIVE')) or
            (wanted=='STRAIGHT' and actual=='STRAIGHT_FLUSH'))
    for hand,p in available.items():
        if hand not in HANDS.values() or hand=='ROYAL_FLUSH':continue
        # Compare capabilities at the game's common base level. Actual levels
        # enter the marginal log return below; investing in a hand must not
        # itself inflate demand and create a rich-get-richer feedback loop.
        base=d.hand_base_value(hand,1);affinity=1.0
        for j in jokers:
            if contains(hand,j.hand):
                if j.effect=='JOCKER_CONTAINS_XMULT':affinity*=max(1,j.xmult)
                elif j.effect in ('JOCKER_CONTAINS_MULT','JOCKER_CONTAINS_CHIPS','JOCKER_HAND_GROWTH','JOCKER_HAND_CHIP_GROWTH'):
                    unit='chips' if j.effect in ('JOCKER_CONTAINS_CHIPS','JOCKER_HAND_CHIP_GROWTH') else 'mult'
                    affinity*=1+max(0,j.amount)/max(1,baseline.get('native_component_means',{}).get(unit,1))
            if j.effect=='JOCKER_HALF_MULT' and hand in ('HIGH_CARD','PAIR','THREE_OF_A_KIND'):
                affinity*=1+max(0,j.amount)/max(1,baseline.get('native_component_means',{}).get('mult',1))
        potential[hand]=base*weights.get(hand,1)*affinity
    selection=rank_selection(ranks['rank_patterns'],potential)
    strengths={h:max(0,selection.get(h,available.get(h,0)))*v for h,v in potential.items()}
    total=sum(strengths.values()) or 1
    result=dict(signature=signature,availability=available,rank_selection=selection,
        reference_potential=potential,demand={h:v/total for h,v in strengths.items()},
        preferred_hands=current(config)['safety']['preferred_hands'],
        scope='disjoint rank-occupancy capability, common native base levels and build affinity; suit/straight features overlap; demand is utility exposure, not play/win probability')
    config['_interests']=result;return result


def strategic_config(config,baseline):
    i=interests(config,baseline)
    return dict(config,options={**config['options'],'growth_rounds':current(config)['growth']['horizon_blinds']},
        graph_hand_probabilities=i['availability'],graph_component_references=baseline.get('native_component_means',{}))


def growth_value(row,config,baseline):
    detail=intrinsic(row,strategic_config(config,baseline))
    value=detail['growth_strength']*current(config)['growth']['weight']
    if config['ante']>=config['options'].get('final_ante',8) and config['next_kind']=='Boss' and baseline.get('expected_hands_used_next_blind',config['hands'])<=1:
        value=0.0 # Current first-play growth is already in the native score.
    return dict(value=value,terms=detail['terms'],scope='declared activation moments; no future inventory or successor states')


def item_value(row,config,baseline):
    name=row.get('name');kind=str(row.get('kind',row.get('set',''))).lower()
    build=strategic_config(config,baseline);meta=mechanics(row);ctx=context(build)
    refs=baseline.get('native_component_means',{});value=0.0;supported=True;reason='declared component marginal'
    if kind=='planet':
        hand=CONSUMABLES.get(name,{}).get('pairplay',{}).get('item',{}).get('hand')
        if not hand:return dict(value=0,supported=False,reason='unknown Planet')
        level=config['levels'].get(hand,1)
        value=interests(config,baseline)['demand'].get(hand,0)*log(d.hand_base_value(hand,level+1)/d.hand_base_value(hand,level))
        reason='finite-deck hand demand times log native level gain'
    elif name=='Black Hole':
        value=sum(interests(config,baseline)['demand'].get(h,0)*log(d.hand_base_value(h,config['levels'].get(h,1)+1)/d.hand_base_value(h,config['levels'].get(h,1))) for h in interests(config,baseline)['demand'])
    elif name in ('The Hermit','Temperance'):
        cash=min(max(config['money'],0),20) if name=='The Hermit' else min(50,sum(j.get('sell_value',0) for j in config['jokers']))
        value=dollar_value(config,cash);reason='exact immediate cash reward'
    elif kind in ('tarot','spectral'):
        op=RULES['tarot_transforms'].get(name,{})
        if op.get('op')=='enhance':
            components=contributions({**meta,'progression':[]},ctx)
            raw=sum(log1p(max(0,v)/max(1,refs.get(u,ctx['normalizers'].get(u,1)))) for u,v in components.items() if u in ('chips','mult','xmult'))
            eligible=sum(c.enchant=='ENCHANT_NONE' and not c.debuffed for c in config['deck']);n=len(config['deck']);h=min(config['hand_size'],n)
            # E[min(targets, eligible in hand)] by exact hypergeometric tails.
            affected=sum(sum(comb(eligible,k)*comb(n-eligible,h-k)/comb(n,h) for k in range(t,min(eligible,h)+1) if 0<=h-k<=n-eligible)
                for t in range(1,min(op.get('count',1),h)+1))
            value=raw*affected*min(5,h)/max(1,n);reason='finite-population accessible enhancement targets; component estimate'
        elif op.get('op')=='suit':
            suit=op['value'];n=len(config['deck']);have=sum(c.nipe==suit for c in config['deck'])
            need=max(0,5-have);value=0 if need>op.get('count',3) else interests(config,baseline)['demand'].get('FLUSH',0)*need/max(1,n)
            reason='existing suit concentration and current Flush demand'
        elif op.get('op') in ('rank','copy','destroy'):
            supported=False;reason='target-dependent deck change requires the revealed current hand'
        else:
            supported=False;reason='unclassified random/target-dependent effect; no speculative gain credited'
    else:
        plain={**meta,'progression':[]}
        components=contributions(plain,ctx)
        value=sum(log1p(max(0,v)/max(1,refs.get(u,ctx['normalizers'].get(u,1)))) for u,v in components.items() if u in ('chips','mult','xmult'))
    edges=[]
    for owned in config['jokers']:
        strength,why,polarity=interaction(row,owned,build)
        if why:edges.append(dict(with_item=owned['name'],value=strength,polarity=polarity))
        value+=strength
    growth=growth_value(row,config,baseline)
    value+=growth['value']
    # Unsupported mechanics can still have a documented resource synergy,
    # but an unknown effect never becomes a fabricated scoring improvement.
    from .graph import base_value
    base=base_value(row,config)
    return dict(value=max(0,value)+base['value'],base_value=base,supported=supported,reason=reason,relations=edges,growth=growth)


def pack_forecast(config,evaluator,baseline,offer):
    from .market import generation,pack_spec,DATA,_showman,_catalog
    from .probability import item_distribution
    spec=pack_spec(offer)
    if spec['kind'] not in ('Arcana','Celestial','Spectral'):raise Unsupported('no direct uniform-name law for this pack category')
    cost=offer['cost']
    if spec['kind']=='Celestial' and any(j.get('name')=='Astronomer' and not j.get('debuffed') for j in config['jokers']):cost=0
    if config['money']-cost<config['cash_floor']:raise Unsupported('pack is unaffordable')
    paid=dict(config,money=config['money']-cost)
    from .connections import features
    sensitive=cost and any('money' in features(j) or j.get('engine') for j in config['jokers'])
    before_calls=evaluator.budget[0] if evaluator.budget else 0
    reference=evaluator.evaluate(paid,formation=False) if sensitive else baseline
    gen=generation(config);showman=_showman(config);vouchers={r.get('id') for r in config['raw'].get('vouchers',[])}
    categories=[('Planet',1)] if spec['kind']=='Celestial' else [('Spectral',1)] if spec['kind']=='Spectral' else [('Tarot',1)]
    if spec['kind']=='Arcana' and 'v_omen_globe' in vouchers:categories=[('Tarot',1-DATA['omen_globe_spectral_probability']),('Spectral',DATA['omen_globe_spectral_probability'])]
    specials=gen.get('special_allowed');known_specials=isinstance(specials,dict);specials=specials or {'The Soul':True,'Black Hole':True}
    owned=[r.get('name') for r in config['jokers']+config['raw'].get('consumables',[])]
    specials={name:bool(specials.get(name)) and (showman or name not in owned) for name in ('The Soul','Black Hole')}
    special_values=[item_value({'name':n,'kind':'Spectral'},paid,baseline)['value'] if known_specials and specials.get(n) else 0 for n in ('The Soul','Black Hole')]
    forced=None;forced_name=None
    if spec['kind']=='Celestial' and 'v_telescope' in vouchers and gen.get('telescope_hand'):
        hand=HANDS.get(gen['telescope_hand'],gen['telescope_hand'])
        forced_name=next((n for n,r in CONSUMABLES.items() if r.get('pairplay',{}).get('item',{}).get('hand')==hand),None)
        if forced_name:forced=item_value({'name':forced_name,'kind':'Planet'},paid,baseline)['value']
    groups=[];classified=[];names_by_value={}
    for category,weight in categories:
        source={**gen,'weights':{category:1}}
        dist=item_distribution(_catalog(),source,mechanism={'Tarot':'tarot_effect','Planet':'planet_effect','Spectral':'spectral_effect'}[category],
            owned=owned,displayed=[forced_name] if forced_name else [],showman=showman,played_hands=[HANDS.get(h,h) for h in config['analysis'].get('played_hand_types',[])])
        probabilities=dist.get('individual',{});names=sorted(probabilities)
        if names and max(probabilities.values())-min(probabilities.values())>1e-10:raise Unsupported('nonuniform name category needs its conditional generator')
        values=[]
        for name in names:
            detail=item_value({'name':name,'kind':category,'cost':0},paid,baseline);value=detail['value']
            values.append(value);names_by_value.setdefault(value,set()).add(name)
            classified.append(dict(name=name,kind=category,utility=value,tier='essential' if value>=current(config)['packs']['essential_utility'] else 'useful' if value>0 else 'irrelevant' if detail['supported'] else 'unclassified',**detail))
        fallback=gen.get('fallbacks',DATA['fallbacks']).get(category)
        fallback_value=item_value({'name':fallback,'kind':category},paid,baseline)['value'] if fallback else 0
        if not names and not fallback:raise Unsupported('empty eligible category without a public fallback')
        groups.append(dict(values=values,weight=weight,fallback=fallback_value,
            soul=.003 if category in ('Tarot','Spectral') and specials.get('The Soul') else 0,
            hole=.003 if category in ('Planet','Spectral') and specials.get('Black Hole') else 0))
    if forced_name:names_by_value.setdefault(forced,set()).add(forced_name)
    for n,v in zip(('The Soul','Black Hole'),special_values):names_by_value.setdefault(v,set()).add(n)
    law=pack_value(groups,spec['size']-int(forced is not None),spec['choose'],showman=showman,special=special_values,forced=forced)
    cost_utility=-dollar_value(config,-cost)
    from .graph import base_value
    net=law['expected_utility']-cost_utility+base_value(offer,config)['value']
    prediction=deepcopy(reference)
    prediction.update(cash_after_purchase=paid['money'],next_interest=__import__('Buyer.evaluate',fromlist=['interest']).interest(paid['money'],paid['economy']),
        terminal_cash=reference['terminal_cash']-(0 if sensitive else cost),terminal_liquidation_wealth=reference['terminal_liquidation_wealth']-(0 if sensitive else cost),
        graph_expected_gain=law['expected_utility'],strategic_net_utility=net,offer_scenarios=0,offer_distribution_exact=known_specials,
        forecast_scope='exact order statistics of declared marginal utilities; unchanged native score is the pre-reveal reference, not a prediction of pack outcomes')
    selected={};ties=[];tails=law['tail_choice_expectations']
    for i,level in enumerate(law['levels']):
        count=tails[i]-(tails[i+1] if i+1<len(tails) else 0);names=sorted(names_by_value.get(level,()))
        if len(names)==1:selected[names[0]]=count
        elif count:ties.append(dict(names=names,expected_choices=count))
    if hasattr(evaluator,'suppressed'):
        evaluator.suppressed['pack_layouts_eliminated']+=1
        evaluator.suppressed['hypothetical_item_evaluations_avoided']+=len(classified)
    return dict(status='evaluated',model='direct-order-statistics',cost=cost,slots=spec['size'],choices=spec['choose'],prediction=prediction,
        favorable_encounter=dict(probability=law['probability_interesting'],exact_for_declared_utilities=True,generation_exact=known_specials),
        probability_any_purchase=law['probability_interesting'],expected_choices_used=law['expected_choices_used'],
        expected_total_spend=cost,expected_net_spend=cost,expected_sale_income=0,selected_items_expected_count=selected,tied_choice_groups=ties,
        classified_item_cache=classified,graph_expected_gain=law['expected_utility'],strategic_net_utility=net,cost_utility=cost_utility,
        eligible=net>current(config)['packs']['minimum_net_utility'],count_classes=law['count_classes'],
        simulated_layouts=0,simulated_hands=0,native_calls=(evaluator.budget[0] if evaluator.budget else 0)-before_calls,
        information_scope='public eligible categories, name exclusions, Showman, Telescope, Omen Globe and conditional special replacements',
        limitations=['Utilities are strategic estimates, not native score gains.','Unclassified/unknown special gains are not credited.','Multiple choices use additive marginal utilities; complement chains and duplicate-upgrade curvature are not projected.'])


def voucher_window(row,config):
    info=config['raw'].get('voucher_availability',{}).get(row['id'],{})
    natural=row.get('shop_voucher') is True or info.get('natural') is True
    same_ante=info.get('expires_ante',config['ante'])==config['ante']
    shops={'Small':2,'Big':1,'Boss':0}.get(config['next_kind'],0)
    return dict(natural_confirmed=natural,can_defer=natural and same_ante and shops>0,
        shops_remaining=shops,expires_ante=config['ante'],scope='natural Voucher expires when the Ante changes; extra/tag Voucher persistence needs explicit public metadata')


def voucher_plan(config,baseline=None):
    settings=current(config)['vouchers'];rows=[];reserve=0
    for row in config['offers']:
        if row.get('kind')!='Voucher':continue
        priority=settings['priorities'].get(row.get('name'),0);window=voucher_window(row,config)
        rows.append(dict(id=row['id'],name=row.get('name'),cost=row['cost'],priority=priority,**window))
        funded=row['cost']<=max(0,config['money']-config['cash_floor'])
        safe_now=baseline is not None and baseline.get('model_clear_probability_interval',[0])[0]>=1
        if settings['reserve'] and priority>=settings['minimum_priority'] and (funded or window['can_defer'] and safe_now):reserve=max(reserve,row['cost'])
    return dict(reserve=min(max(0,config['money']-config['cash_floor']),reserve),vouchers=rows,
        scope='one same-Ante reserve; no invented future income; unknown persistence means buy now or reject, never assume indefinite availability')
