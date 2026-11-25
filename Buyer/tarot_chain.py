"""Count law for legal consumable use; no card draws, shop futures or RNG.

Exact for the declared supported-use policy and fixed public target-hand
conditions. Blocked/unsupported Tarots occupy space. Infinite generator loops
are retained as explicit tail mass with a certified expectation interval.
"""
from collections import Counter
from functools import lru_cache
from .model import RULES,CONSUMABLES,Unsupported
E='The Emperor';F='The Fool';HP='The High Priestess';PLANET='@usable Planet'

@lru_cache(maxsize=512)
def draws(pool,held,count,showman):
    mass={tuple(sorted(held)):1.0}
    for _ in range(count):
        nxt=Counter()
        for current,p in mass.items():
            available=[name for name in pool if showman or name not in current]
            if not available:raise Unsupported('empty Tarot generator pool is not represented')
            for name in available:nxt[tuple(sorted((*current,name)))]+=p/len(available)
        mass=dict(nxt)
    return tuple(mass.items())

@lru_cache(maxsize=256)
def count_law(pool,capacity,held,last,usable,showman=False,editionless=0,normal=1.0,max_uses=48,aggregate=True):
    if not 1<=capacity<=8 or len(held)>capacity or max_uses<1:raise Unsupported('invalid Tarot count-law capacity')
    if not pool or len(pool)!=len(set(pool)):raise Unsupported('invalid ordinary Tarot pool')
    usable=set(usable);known=set(CONSUMABLES)|set(pool)|{PLANET,E,F};pmf=Counter()
    special={E,F,HP,PLANET,'The Wheel of Fortune'}
    groups=[tuple(sorted(n for n in pool if n not in special and (n in usable)==allowed)) for allowed in (False,True)]
    @lru_cache(maxsize=16384)
    def canonical(hand,previous,editions):
        if not aggregate:return tuple(sorted(hand)),previous,editions
        # Exchangeable names are merged by multiplicity, with the Fool target
        # distinguished. This preserves exact without-replacement weights and
        # copy identity; it does not collapse copies into independent draws.
        counts=Counter(hand);mapping={}
        for group in groups:
            order=([previous] if previous in group else [])+sorted((n for n in counts if n in group and n!=previous),key=lambda n:(-counts[n],n))
            mapping.update(zip(order,group))
        return tuple(sorted(mapping.get(n,n) for n in hand)),mapping.get(previous,previous),editions
    states={canonical(held,last,editionless):1.0}
    @lru_cache(maxsize=8192)
    def step(hand,previous,editions):
        # A copy of Emperor is secured before using another Tarot. Other
        # usable cards then free slots before the next generator is opened.
        name=F if F in hand and previous==E else PLANET if PLANET in hand else next((n for n in sorted(hand,key=lambda n:(n in pool,-hand.count(n),n!=previous,n)) if n in usable and n not in (E,F,HP,'The Wheel of Fortune')),None)
        if name is None and HP in hand:name=HP
        if name is None and 'The Wheel of Fortune' in hand and editions:name='The Wheel of Fortune'
        if name is None and E in hand:name=E
        if name is None and F in hand and previous in known and previous!=F:name=F
        if name is None and 'The Wheel of Fortune' in hand and editions:name='The Wheel of Fortune'
        if name is None:return None
        rest=list(hand);rest.remove(name);reward=0 if name==PLANET else 1
        target=previous if name==F else name
        if name==PLANET:return step(tuple(sorted(rest)),PLANET,editions) # zero-reward closure
        if name==E:return reward,tuple(((cards,E,editions),p) for cards,p in draws(pool,tuple(rest),min(2,capacity-len(rest)),showman))
        if name==HP:
            # Planet identities are exchangeable for Tarot USE COUNTS: all
            # supported Planets can be used, update Fool's target, add no Tarot.
            rest.extend([PLANET]*min(2,capacity-len(rest)))
        elif name==F:
            if len(rest)>=capacity:return None
            rest.append(target)
        elif name=='The Wheel of Fortune':
            chance=min(1,normal/4)
            return reward,(((tuple(sorted(rest)),name,editions-1),chance),((tuple(sorted(rest)),name,editions),1-chance))
        return reward,(((tuple(sorted(rest)),name,editions),1.0),)
    @lru_cache(maxsize=8192)
    def coefficients(hand,previous,editions):
        result=step(hand,previous,editions)
        if result is None or not aggregate:return result
        reward,transitions=result;combined=Counter()
        for target,p in transitions:combined[canonical(*target)]+=p
        return reward,tuple(combined.items())
    consumed=0.0
    for used in range(max_uses):
        nxt=Counter()
        for state,p in states.items():
            result=coefficients(*state)
            if result is None:pmf[used]+=p;continue
            reward,transitions=result
            if reward!=1:raise AssertionError('count law failed to close zero-use actions')
            consumed+=p
            for target,weight in transitions:nxt[target]+=p*weight
        states=dict(nxt)
        if not states:break
    tail=0.0
    for state,p in states.items():
        if coefficients(*state) is None:pmf[max_uses]+=p
        else:tail+=p
    # Uniform drift bound: Emperor has <=2 children; generator identity mass
    # <=2/(N-capacity). Value b=3/(1-2p) for E and b+1 for Fool bounds all
    # future USES. This proves the unexpanded tail is small, not zero.
    p=min(1,2/max(1,len(pool)-capacity));bound=(3/(1-2*p)+1)*capacity if 2*p<1 else None
    return {'probabilities':dict(sorted(pmf.items())),'tail_probability':tail,'uses_resolved_through':max_uses,
            'expected_uses_interval':[consumed,None if bound is None else consumed+tail*bound],
            'interval_scope':'analytical unresolved-tail interval; floating-point PMF/control comparison uses 1e-12 tolerance',
            'states_cached':step.cache_info().currsize,'exchangeable_name_aggregation':aggregate,
            'policy':'copy Emperor with Fool first; use Planets, supported ordinary Tarots by multiplicity, High Priestess, Wheel, Emperor, then other legal Fool copies; blocked items remain',
            'scope':'exact use-count law under declared public eligibility and ordinary generator pool; explicit unresolved tail; no generated identity is assumed owned'}

def public_last(config):
    row=config['raw'].get('last_consumable')
    if not isinstance(row,dict) or row.get('kind') not in ('Tarot','Planet') or row.get('name')==F:return None
    return row['name'] if row['kind']=='Tarot' else PLANET

def legal_names(config,*,future=False):
    held=config['hand_size'] if future else len([c for c in config['raw'].get('hand',[]) if not c.get('face_down') and not c.get('hidden')])
    result={HP,'The Hermit','Temperance'}
    for name,op in RULES['tarot_transforms'].items():
        if not CONSUMABLES.get(name,{}).get('pairplay',{}).get('item'):continue
        if op.get('op') in ('enhance','rank_increment','suit') and held>=1:result.add(name)
        if op.get('op')=='copy' and held>=2:result.add(name)
    return tuple(sorted(result))

def ordinary_pool(config,row=None,*,future=False):
    from .market import generation
    source=generation(config)
    pool=set(source['eligible'].get('Tarot',[]))
    # The API pool excludes currently owned/displayed identities. Once USED,
    # those public identities become eligible again. draws() excludes only
    # the consumables still occupying slots in each count-law coefficient.
    known=list(config['raw'].get('consumables',[]))
    if row:known.append(row)
    if future:known.extend(config.get('offers',[]))
    for item in known:
        name=item.get('name')
        if CONSUMABLES.get(name,{}).get('type')=='Tarot':pool.add(name)
    if not future:
        # Other displayed copies remain unavailable until the public context
        # changes. Consuming one instance does not remove those copies.
        displayed={x['name'] for x in config.get('offers',[]) if x.get('id')!=(row or {}).get('id')
                   and CONSUMABLES.get(x.get('name'),{}).get('type')=='Tarot'}
        pool.difference_update(displayed)
    return source,tuple(sorted(pool))


def distribution(config,row,*,future=False):
    from .market import generation,_showman
    source,pool=ordinary_pool(config,row)
    held=[]
    for item in config['raw'].get('consumables',[]):
        if row.get('_held_use') and item.get('id')==row.get('id'):continue
        held.append(item['name'] if item.get('kind',item.get('set'))!='Planet' else PLANET)
    held.append(row['name']);capacity=config['raw'].get('consumable_limit',2)
    return count_law(pool,capacity,tuple(sorted(held)),public_last(config),legal_names(config,future=future),_showman(config),
                     sum(str(j.get('edition_key','')).removeprefix('e_') in ('','base','None') for j in config['jokers']),
                     config['raw'].get('visibility',{}).get('normal_probability',1))

@lru_cache(maxsize=64)
def future_multiplier(pool,capacity,usable,showman=False,editionless=0,normal=1.0):
    law=count_law(pool,capacity,(E,),None,usable,showman,editionless,normal)
    usable=set(usable)
    # A purchased Fool has no assumed copy target. Its standalone future
    # value is zero unless actual public history supplies one separately.
    mean=sum(law['expected_uses_interval'][0] if n==E else 1 if n in usable or n==HP or n=='The Wheel of Fortune' and editionless else 0 for n in pool)/len(pool)
    return {'uses_per_encounter':mean,'emperor':law,'scope':'conditional supported-use opportunities, not guaranteed purchases or arbitrary +6'}

@lru_cache(maxsize=128)
def best_pack_use(pool_values,size,showman=False):
    """Expected best SINGLE choice: finite uniform names, no future-state tree.

    Mega's second choice is deliberately omitted. Descendant count laws are
    conditional on the supported target-hand scenario, not pack score value.
    """
    from math import comb
    n=len(pool_values)
    if not n:return 0.0
    size=min(size,n) if not showman else size
    result=previous=0.0
    for value in sorted(set(pool_values)):
        below=sum(v<value for v in pool_values)
        miss=(below/n)**size if showman else (comb(below,size)/comb(n,size) if below>=size else 0)
        result+=(value-previous)*(1-miss);previous=value
    return result


def forecast(config,ctx):
    """Conditional future Tarot-use moments, with one shared purchase budget.

    This schedules future opportunities; it never changes the C engine's
    observed tarot_usage. Unknown discard/play policies are bounds, not means.
    """
    from .context_graph import rules
    from .model import ROOT
    from .market import generation,_showman
    from .pricing import ordinary_cost,cost,context as pricing_context
    import json
    rounds=max(0,ctx['rounds']);capacity=config['raw'].get('consumable_limit',2)
    try:source,pool=ordinary_pool(config,future=True)
    except (Unsupported,ValueError):return {'expected_uses':0,'status':'missing public generation metadata','sources':[]}
    if not pool or not 1<=capacity<=8:return {'expected_uses':0,'status':'no representable Tarot pool/capacity','sources':[]}
    usable=legal_names(config,future=True);showman=_showman(config)
    editionless=sum(str(j.get('edition_key','')).removeprefix('e_') in ('','base','None') for j in config['jokers'])
    normal=config['raw'].get('visibility',{}).get('normal_probability',1)
    observed_factor=2**sum(j.get('name')=='Oops! All 6s' and not j.get('debuffed') for j in config['raw'].get('jokers',[]))
    projected_factor=2**sum(j.get('name')=='Oops! All 6s' and not j.get('debuffed') for j in config['jokers'])
    normal*=projected_factor/observed_factor
    # Existing unsupported consumables cannot be assumed to free their slots.
    blocked=sum(item.get('name') not in usable and item.get('name') not in (E,HP,F)
                and item.get('kind',item.get('set'))!='Planet' for item in config['raw'].get('consumables',[]))
    space=max(0,capacity-blocked)
    model=future_multiplier(pool,max(1,space),usable,showman,editionless,normal)
    usable=set(usable);values=[model['emperor']['expected_uses_interval'][0] if n==E and space else 0 if n in (E,F,HP) and not space else
        1 if n in usable or n=='The Wheel of Fortune' and editionless else 0 for n in pool]
    mean=sum(values)/len(pool)
    direct=ctx.get('tarots_available',0)
    # Weights are verified vanilla public pack rules, not a hidden shop order.
    market=json.loads((ROOT/'human_data/buyer/market.json').read_text())
    packs=market['packs'];weight=sum(p.get('weight',0) for p in packs.values())
    pack_rows=[]
    omen=market['omen_globe_spectral_probability'] if any(v.get('name')=='Omen Globe' or v.get('id')=='v_omen_globe' for v in config['raw'].get('vouchers',[])) else 0
    # Dropping all packs with a special replacement keeps that omitted branch
    # explicit. The ordinary-only conditional generator is what is evaluated.
    soul=.003 if source.get('special_allowed',{}).get('The Soul',True) else 0
    for key,p in packs.items():
        if p.get('kind')!='Arcana' or not weight:continue
        encounters=rounds*2*p.get('weight',0)/weight
        if encounters<=0:continue
        price=cost(p['base_cost'],pricing_context(config),kind='Booster')
        count=p.get('size',3);ordinary=(1-omen)**count*(1-soul)**count
        pack_rows.append({'name':key,'encounters':encounters,'cost':price,
            'ordinary_only_probability':ordinary,'uses_per_purchase':ordinary*best_pack_use(tuple(values),count,showman)})
    try:tarot_price=ordinary_cost(config,'The Hermit','Tarot')
    except ValueError:tarot_price=ctx.get('tarot_price',3)
    free='tarot' in ctx.get('free_categories',[])
    demand=(0 if free else direct*tarot_price)+sum(p['encounters']*p['cost'] for p in pack_rows)
    budget=max(0,ctx.get('spendable_cash',0));funding=min(1,budget/demand) if demand else 1
    direct_funded=direct if free else direct*funding
    sources=[{'source':'upper-row Tarot','opportunities':direct,'funded_opportunities':direct_funded,
              'expected_uses':direct_funded*mean,'cost':tarot_price}]
    for p in pack_rows:sources.append({**p,'source':'Arcana pack (one best choice)',
        'funded_opportunities':p['encounters']*funding,'expected_uses':p['encounters']*funding*p['uses_per_purchase']})
    generators=rules().get('tarot_sources',{})
    for row in config['jokers']:
        if row.get('debuffed') or row['name'] not in generators:continue
        name=row['name'];count=0.0;upper=rounds*ctx.get('hands',1)*space
        if name=='Cartomancer':count=rounds*min(1,space);upper=count
        elif name=='Hallucination':
            count=sum(p['encounters']*funding for p in pack_rows)*min(1,space)*min(1,normal/2);upper=count
        sources.append({'source':name,'expected_uses':count*mean,'opportunities':count,
            'conditional_opportunity_upper_bound':upper,'condition':generators[name]['event'],
            'scope':'known opportunities with slot cap' if count else 'unknown future activation policy; zero assigned mean, condition retained'})
    purple=sum(c.seal=='SEAL_PURPLE' and not c.debuffed for c in config.get('deck',[]))
    if purple:sources.append({'source':'Purple seals','expected_uses':0,'deck_count':purple,
        'conditional_opportunity_upper_bound':rounds*ctx.get('discards',0)*min(space,5,purple),
        'scope':'requires actual discarded Purple cards and space; deck fraction is NOT a discard-policy probability'})
    return {'expected_uses':sum(s['expected_uses'] for s in sources),'sources':sources,'emperor':model['emperor'],
        'tarot_name_values':dict(zip(pool,values)),'funding_fraction':funding,'shared_budget':budget,
        'expected_purchase_spending':demand*funding,'capacity':capacity,'available_capacity':space,'remaining_blinds':rounds,
        'scope':'conditional public-rate scenario through remaining Antes; survival/income, supported target-hand eligibility and released inventory between opportunities assumed; no future identities observed',
        'omitted':'Mega second choice, special replacement branches and unknown future discard/play-policy activations; no guaranteed +6'}
