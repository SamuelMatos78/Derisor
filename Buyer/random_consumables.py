"""Public random-consumable moments. Never materialize a generated card/RNG."""
from .model import RULES,CONSUMABLES,HANDS,Unsupported

def operation(row):
    from .market import DATA
    return RULES['tarot_transforms'].get(row['name'],DATA['pack_direct_effects'].get(row['name'],{}))

def validate_use(config,row):
    op=operation(row)
    if op.get('op')=='random_deck_addition':
        held=config['raw'].get('editable_hand_cards',[])
        if len(held)<=op['destroy']:raise Unsupported('Spectral creation requires enough publicly visible held cards')
        return held
    if op.get('op')=='copy_consumable':
        from .tarot_chain import public_last
        if public_last(config) is None:raise Unsupported('Fool needs a public non-Fool Tarot/Planet copy target')
        free=config['raw'].get('consumable_limit',2)-len(config['raw'].get('consumables',[]))+int(bool(row.get('_held_use')))
        if free<1:raise Unsupported('Fool has no room for its copied consumable')
        return 1
    if op.get('op')=='generate_consumables':
        free=config['raw'].get('consumable_limit',2)-len(config['raw'].get('consumables',[]))+int(bool(row.get('_held_use')))
        if free<=0:raise Unsupported('no room for generated consumables')
        return min(op['count'],free)
    if op.get('op')=='random_edition':
        eligible=[r for r in config['jokers'] if str(r.get('edition_key','base')).removeprefix('e_') in ('base','', 'None')]
        if not eligible:raise Unsupported('Wheel needs an editionless Joker')
        return eligible
    return 0

def value(graph,row):
    from .market import generation,_catalog,_showman
    from .probability import item_distribution
    op=operation(row)
    if op.get('op')=='random_deck_addition':return deck_addition_value(graph,row,op)
    if op.get('op')=='copy_consumable':
        validate_use(graph.config,row)
        from .tarot_chain import distribution
        law=distribution(graph.config,row,future=True)
        return {'gain':0,'resource':1,'use_count_distribution':law,'scope':'public deterministic Fool target; future uses conditional on declared supported-use policy'}
    if op.get('op') not in ('generate_consumables','random_edition','copy_consumable'):return {'gain':0,'resource':0}
    opportunity=validate_use(graph.config,row)
    if op['op']=='random_edition':
        factor=1
        for owned in graph.config['jokers']:
            factor*=graph.meta(owned).get('probability_factor',1)
        from math import isfinite
        observed=graph.config['raw'].get('visibility',{}).get('normal_probability')
        if type(observed) in (int,float) and isfinite(observed) and observed>=0:
            original=1
            for owned in graph.config['raw'].get('jokers',[]):original*=graph.meta(owned).get('probability_factor',1)
            factor=observed*factor/original
        chance=min(1,factor/op['denominator']);gain=0
        for owned in opportunity:
            if owned.get('debuffed'):continue
            before=graph.standalone(owned)
            gain+=sum(p*max(0,graph.standalone({**owned,'edition_key':edition})-before) for edition,p in op['editions'].items())/len(opportunity)
        return {'gain':chance*gain,'resource':chance,'success_probability':chance,'edition_weights':op['editions'],
                'eligible_jokers':len(opportunity),'scope':'public editionless targets; public probability multiplier, adjusted for current direct-factor changes; native score excludes random result'}
    category=op['category']
    try:
        source=generation(graph.config);source['weights']={category:1}
        # create_card(..., soulable=nil): neither pack specials nor Telescope apply.
        dist=item_distribution(_catalog(),source,owned=[r['name'] for r in graph.config['jokers']+graph.config['raw'].get('consumables',[]) if not (row.get('_held_use') and r.get('id')==row.get('id'))],
            showman=_showman(graph.config),played_hands=[HANDS.get(h,h) for h in graph.config['analysis'].get('played_hand_types',[])])
    except (ValueError,Unsupported):return {'gain':0,'resource':opportunity,'scope':'generation pool unavailable; no score credited'}
    expected=classified=0
    for name,p in dist['individual'].items():
        item={'name':name,'kind':category,'cost':0}
        nested=RULES['tarot_transforms'].get(name,{}).get('op') in ('generate_consumables','random_edition','copy_consumable')
        if not CONSUMABLES.get(name,{}).get('pairplay',{}).get('item') or nested:continue
        gain=graph.standalone(item)+sum(graph.edge(item,owned)[0] for owned in graph.config['jokers'])
        expected+=p*max(0,gain);classified+=p
    chain={}
    if row['name']=='The Emperor':
        from .tarot_chain import distribution
        try:chain={'use_count_distribution':distribution(graph.config,row,future=True)}
        except (Unsupported,ValueError):pass
    return {**chain,'gain':opportunity*expected,'resource':opportunity,'generated_category':category,'classified_mass':classified,
            'scope':'ordinary public pool immediate-item expectation; separate finite-capacity Tarot-use law; no hidden draws or imagined ownership'}


def deck_addition_value(graph,row,op):
    """Integrate unknown generated ranks/suits, and each possible public victim.

    Native score remains the pre-reveal response; this is a labelled graph
    moment with exact formation events and an activation-rate approximation.
    """
    from itertools import combinations
    from math import log,log1p
    from .hand_stats import composition
    from .market import DATA
    held=validate_use(graph.config,row);config=graph.config;deck=config['deck'];n=len(deck)
    rank_weights={rank:1/len(op['ranks']) for rank in op['ranks']};added=op['count']
    wild=sum(p for enchant,p in op['enhancements'].items() if DATA['enhancement_components'][enchant].get('wild'))
    before=composition(deck,config['hand_size'],config['levels']);after={k:0.0 for k in before if k!='scope'}
    victims=list(combinations(held,op['destroy']));signatures={c.id:c for c in deck};removed=[]
    for victim in victims:
        ids={c.id for c in victim}
        if not ids<=signatures.keys():raise Unsupported('Spectral victim is not in the public deck composition')
        surviving=[c for c in deck if c.id not in ids]
        law=composition(surviving,config['hand_size'],config['levels'],added=added,rank_weights=rank_weights,new_wild_probability=wild)
        for key in after:after[key]+=law[key]/len(victims)
        removed.extend((c,1/len(victims)) for c in victim)
    gain=log(max(after['rank_native_base_moment'],1e-12)/max(before['rank_native_base_moment'],1e-12))
    count=graph.ctx.get('expected_scored_cards',graph.ctx['scored_cards']);new_n=n+added-op['destroy']
    scored=count/new_n;held_rate=max(0,config['hand_size']-count)/new_n
    chips=mult=scored_log=held_log=0.0
    for enchant,p in op['enhancements'].items():
        effect=DATA['enhancement_components'][enchant]
        chips+=added*p*effect.get('chips',0);mult+=added*p*effect.get('mult',0)
        scored_log+=added*p*log(effect.get('xmult',1));held_log+=added*p*log(effect.get('held_xmult',1))
    for c,p in removed:
        effect=DATA['enhancement_components'].get(c.enchant,{})
        chips-=p*effect.get('chips',0);mult-=p*effect.get('mult',0)
        scored_log-=p*log(effect.get('xmult',1));held_log-=p*log(effect.get('held_xmult',1))
    # Native references keep Chips and Mult units distinct. Negative moments
    # stay negative; destroying good enhancements is not a free improvement.
    for delta,unit in ((scored*chips,'chips'),(scored*mult,'mult')):
        ref=max(graph.ctx['normalizers'].get(unit,1),1e-9)
        gain+=log(max(1e-9,1+delta/ref))
    gain+=scored*scored_log+held_rate*held_log
    known_growth=[]
    for owned in config['jokers']:
        spec=graph.meta(owned).get('native_spec',{})
        if owned.get('name')=='Hologram' and not owned.get('debuffed'):
            current=max(spec.get('xmult',1),1);delta=RULES['events'].get('Hologram',{}).get('cards_added',{}).get('delta',0)*added
            growth=log((current+delta)/current);gain+=growth;known_growth.append({'name':owned['name'],'delta_xmult':delta})
        if spec.get('effect') in ('JOCKER_CONTAINS_MULT','JOCKER_CONTAINS_CHIPS'):
            hand=spec.get('hand');delta=after.get(hand,0)-before.get(hand,0)
            unit='mult' if spec['effect']=='JOCKER_CONTAINS_MULT' else 'chips'
            gain+=delta*log1p(spec.get('amount',0)/max(graph.ctx['normalizers'].get(unit,1),1e-9))
    return {'gain':gain,'resource':added if gain>0 else 0,'destroyed_count':op['destroy'],'added_count':added,
        'rank_distribution':rank_weights,'new_wild_probability':wild,'formation_before':before,'formation_after':after,
        'known_counter_growth':known_growth,
        'scope':'exact rank/suit availability mixture over public victims and generated distributions; native base rank moment and uniform activation approximation; no generated identity or future score claimed'}
