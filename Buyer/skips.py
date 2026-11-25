"""Visible Skip rewards versus a paid blind and its shop opportunity.

The result is conditional on the same public-deck C models as Buyer. No seed,
future offer, future draw or undisclosed boss is consulted. One advertised
Skip is valued, then the newly observed menu is evaluated again.
"""
from copy import deepcopy
import json
import derrisor as d

from .model import ROOT, normalize, evolve, HANDS, Unsupported, number
from .response import ResponseEvaluator
from .market import DATA as MARKET

POLICY='direct-reward-and-opportunity-v4'
DATA=json.loads((ROOT/'human_data/buyer/skips.json').read_text())
PACKS={key:(MARKET['packs'][value]['kind'],MARKET['packs'][value]['size'],MARKET['packs'][value]['choose'])
       for key,value in DATA['pack_rewards'].items()}


def _tag(config,tag,context,*,copies=1):
    """Apply only visible deterministic rewards; deferred rewards stay deferred."""
    key=tag.get('key');values={**config.get('_skip_data',DATA)['tags'].get(key,{}),**tag.get('config',{})};money=0;pending=[];packs=[]
    for field,value in values.items():
        if field in ('dollars','max','dollars_per_hand','dollars_per_discard','skip_bonus','h_size','levels'):
            number(value,'tag '+field,integer=field in ('h_size','levels'),minimum=0)
    for _ in range(copies):
        from .graph import reward
        compiled=reward(key,{**values,**context,'money':config['money']}) if config['options'].get('model','graph-v3') in ('graph-v3','graph-fast') else None
        if compiled is not None:money=compiled
        elif key=='tag_economy':money=min(values['max'],max(0,config['money']))
        elif key=='tag_skip':money=(context['skips']+1)*values['skip_bonus']
        elif key=='tag_handy':money=context['hands_played']*values['dollars_per_hand']
        elif key=='tag_garbage':money=context['unused_discards']*values['dollars_per_discard']
        elif key=='tag_investment':pending.append({'when':'Boss','dollars':values['dollars']})
        elif key in DATA.get('shop_rewards',{}):pending.append({'when':'Shop','tag':key})
        elif key=='tag_orbital':
            hand=HANDS.get(tag.get('orbital_hand'),tag.get('orbital_hand'))
            if hand not in set(HANDS.values()):raise Unsupported('visible Orbital hand is unavailable')
            config['levels'][hand]=config['levels'].get(hand,1)+values['levels']
            if hand=='STRAIGHT_FLUSH':config['levels']['ROYAL_FLUSH']=config['levels'][hand]
        elif key=='tag_juggle':config['hand_size']+=values['h_size']
        elif key=='tag_double':context['double_tags']=context.get('double_tags',0)+1
        elif key in PACKS:packs.append(PACKS[key])
        else:raise Unsupported('Skip reward not yet modelled: '+str(key))
        config['money']+=money
    return pending,packs


def _config(snapshot,blind,options,profile=None):
    source=deepcopy(snapshot);source['buyer']={**source.get('buyer',{}),**options,'max_rounds':1}
    analysis=source['state']['shop_analysis']
    analysis['next_blind']={**analysis['next_blind'],'kind':blind['kind'],'score':blind['score']}
    analysis['economy']['reward_by_kind'][blind['kind']]=blind['reward']
    config=normalize(source,profile=profile)
    if blind['kind']=='Boss':
        name=blind.get('name')
        if name not in config['_skip_data']['boss_rules']:raise Unsupported('Skip projection does not represent visible boss rule: '+str(name))
        rule=config['_skip_data']['boss_rules'][name]
        config['visible_blind_rule']={k:v for k,v in rule.items() if k in ('suit','faces','required_play_count','halve_hand_base')}
        config['hand_size']=max(1,config['hand_size']+rule.get('hand_size_delta',0))
        config['hands']=rule.get('hands',config['hands']);config['discards']=rule.get('discards',config['discards'])
    return config


def decide_skip(snapshot,*,options=None,profile=None):
    game=snapshot['state'];context=game.get('skip_context');options=dict(options or {})
    from .profiles import snapshot as profile_snapshot
    if profile is None:
        profile=profile_snapshot(options.get('profile',snapshot.get('buyer',{}).get('profile')))
    options={**profile['policies'].get('evaluation',{}),**options}
    select=[a for a in snapshot.get('actions_available',[]) if a.get('type')=='select_blind']
    if len(select)!=1:raise Unsupported('exactly one currently offered Blind is required')
    kind=select[0].get('parameters',{}).get('blind');action={'type':'select_blind','blind':kind}
    report={'policy':POLICY,'action':action,'alternatives':[],'limitations':[]}
    report['profile']={key:profile[key] for key in ('name','revision','hash')}
    report['model']=options.get('model','graph-v3')
    if report['model'] in ('graph-v3','graph-fast'):
        from .graph import load_graph
        graph=load_graph()
        if graph is None:raise Unsupported('compiled Buyer graph unavailable; run make buyer-graph all')
        report['policy']=POLICY
        report['graph_id']=graph['graph_id']
    legal=any(a.get('type')=='skip_blind' and a.get('parameters',{}).get('blind')==kind
              for a in snapshot.get('actions_available',[]))
    if not legal:
        report['reason']='the game does not advertise Skip for this blind';return report
    if options.get('skip_policy','enabled')=='disabled' or not profile['policies']['skips'].get('enabled',True):
        report['reason']='Skip disabled by user';return report
    if not isinstance(context,dict) or context.get('schema_version')!=1:
        report['reason']='reopen Balatro to load visible Skip rewards; selecting normally';return report
    blinds=context.get('blinds',[])
    if not isinstance(blinds,list) or any(not isinstance(b,dict) for b in blinds):
        report['reason']='visible blind metadata is invalid';return report
    if any(type(b.get('score')) not in (int,float) or b['score']<=0 or type(b.get('reward')) not in (int,float) or b['reward']<0 for b in blinds):
        report['reason']='visible Blind score/reward is incomplete';return report
    current=next((b for b in blinds if b.get('current') and b.get('kind')==kind),None)
    if not current or not current.get('tag'):
        report['reason']='the current visible Skip reward is incomplete';return report
    index=('Small','Big','Boss').index(kind)
    # Execute one Skip, then reobserve the next advertised tag. Combining
    # multiple optional blinds here adds future decisions without new facts.
    after=next((b for b in blinds if b.get('kind')==('Small','Big','Boss')[index+1]),None) if index<2 else None
    if after is None:return report
    entry=dict(skipped=[kind],next_blind=after['name'],shops_forgone=1,blind_rewards_forgone=current['reward'])
    report['alternatives']=[entry]
    try:
        from .strategy import dollar_value,item_value,pack_forecast,strategic_config
        from .policies import current as policy
        from .connections import features
        from .context_graph import intrinsic
        from .market import generation,_options
        engine=ResponseEvaluator()
        common=_config(snapshot,after,options,profile)
        config=_config(snapshot,current,options,profile)
        report['profile']=config['_profile']
        rules=policy(config)['skips']
        matched=[]
        for index, rule in enumerate(rules.get('rules',[])):
            values={'tag':current['tag']['key'],'blind':kind,'deck':game.get('deck_key'),'stake':game.get('stake')}
            if any(key in rule and rule[key]!=value for key,value in values.items()):continue
            if not rule.get('min_ante',1)<=config['ante']<=rule.get('max_ante',float('inf')):continue
            if 'min_cash' in rule and config['money']<rule['min_cash']:continue
            if 'owned' in rule and rule['owned'] not in {joker['name'] for joker in config['jokers']}:continue
            matched.append((index,rule))
        entry['matched_rules']=[index for index,_ in matched]
        if any(rule.get('allow') is False for _,rule in matched):
            entry.update(status='blocked',reason='configured skip veto')
            report['reason']=entry['reason']
            return report
        first=engine.evaluate(config,formation=False)
        base=engine.evaluate(common,formation=False)
        changed=deepcopy(common)
        double=sum(t.get('key')=='tag_double' and not t.get('triggered') for t in context.get('owned_tags',[]))
        local_context={**context,'double_tags':double}
        pending,packs=_tag(changed,current['tag'],local_context,copies=1 if current['tag']['key']=='tag_double' else 1+double)
        evolve(changed,'skips')
        same_shape=all(changed[k]==common[k] for k in ('deck','jokers','levels','hand_size','hands','discards'))
        sensitive=any('money' in features(j) or j.get('engine') for j in common['jokers'])
        if same_shape and not sensitive:
            skip=deepcopy(base);delta=changed['money']-common['money']
            skip['cash_after_purchase']+=delta
            skip['terminal_cash']+=delta;skip['terminal_liquidation_wealth']+=delta
        else:skip=engine.evaluate(changed,formation=False)
        p_current=first['model_clear_probability_interval'][0]
        p_after=base['model_clear_probability_interval'][0]
        p_skip=skip['model_clear_probability_interval'][0]
        play_probability=p_current*p_after
        reward_cash=changed['money']-common['money'];reward_utility=0.0;pack_reports=[]
        for pack_kind,size,choose in packs:
            pack={'id':'tag-pack','name':'Tag reward','kind':'Booster','cost':0,'pack':{'kind':pack_kind,'size':size,'choose':choose}}
            if pack_kind not in ('Arcana','Celestial','Spectral'):
                entry.setdefault('uncredited_rewards',[]).append(dict(kind=pack_kind,reason='requires item-specific replacement/card utilities'))
                continue
            value=pack_forecast(changed,engine,base,pack);pack_reports.append(value)
            reward_utility+=value['graph_expected_gain']
        if pack_reports:entry['reward_pack']=pack_reports[0]
        for deferred in pending:
            if deferred['when']=='Boss':
                boss=next((b for b in blinds if b['kind']=='Boss'),None)
                if boss is None:raise Unsupported('Investment requires the publicly announced Boss')
                boss_p=p_skip if after['kind']=='Boss' else engine.evaluate(_config(snapshot,boss,options,profile),formation=False)['model_clear_probability_interval'][0]*p_skip
                entry['investment_boss_projection']=dict(name=boss['name'],conditional_clear_probability=boss_p)
                amount=deferred['dollars']*boss_p;reward_cash+=amount
                skip['terminal_cash']+=amount;skip['terminal_liquidation_wealth']+=amount
                entry.setdefault('deferred_reward_values',[]).append({**deferred,'model_payment_probability':boss_p,'expected_dollars':amount})
            elif deferred['when']=='Shop':
                tag=changed['_skip_data']['shop_rewards'][deferred['tag']]
                source=generation(common);slots=source.get('slots_per_reroll',0)
                options_mass=_options(common,source,[])
                if tag.get('all_free'):
                    reward_cash+=p_skip*slots*sum(p*r['cost'] for r,p in options_mass if r)
                else:
                    rate=source.get('weights',{});p_joker=rate.get('Joker',0)/max(1e-12,sum(rate.values()))
                    edition=tag.get('edition');components={'foil':('chips',50),'holo':('mult',10),'polychrome':('xmult',.5)}
                    if edition in components:
                        unit,amount=components[edition];ref=base.get('native_component_means',{}).get(unit,1)
                        # Requires a base-edition eligible Joker. Its unknown
                        # availability is not guaranteed by the category rate.
                        entry.setdefault('conditional_tag_values',[]).append(dict(tag=deferred['tag'],upper_probability=1-(1-p_joker)**slots,
                            upper_utility=__import__('math').log1p(amount/max(1,ref)),credited=0))
        lost_cash=first['terminal_cash']-config['money']
        # Bound the classified opportunity by its first moment, not layouts.
        # No extra strength is credited to either route from unseen purchases.
        shop_upper=0.0;shop_reason=None;item_evaluations=0
        try:
            source=generation(config);slots=source.get('slots_per_reroll',0)
            funded=dict(config,money=max(config['cash_floor'],int(config['money']+lost_cash)))
            gap=max(0,1-min(1,base['minimum_modelled_round_score']/common['target']))
            for row,p in _options(funded,source,[]):
                if row is None:continue
                if row['cost']>funded['money']-funded['cash_floor']:continue
                detail=item_value(row,funded,base);item_evaluations+=1
                cash_item=row.get('name') in ('The Hermit','Temperance')
                utility=detail['value'] if cash_item else detail['growth']['value']+gap*max(0,detail['value']-detail['growth']['value'])
                shop_upper+=slots*p*max(0,utility+dollar_value(funded,-row['cost']))
        except (Unsupported,ValueError,KeyError) as error:shop_reason=str(error)
        build=strategic_config(config,first)
        build['options']={**build['options'],'growth_rounds':1}
        growth_loss=sum(intrinsic(j,build)['strength'] for j in config['jokers'])*policy(config)['growth']['weight']
        net=dollar_value(config,reward_cash)-dollar_value(config,lost_cash)+reward_utility-rules['shop_opportunity_weight']*shop_upper-rules['growth_loss_weight']*growth_loss
        if 'utility_formula' in rules:
            from .expressions import evaluate
            from .policies import facts
            context_values=facts({'cost':0},config,dict(skip_probability=p_skip,play_probability=play_probability,
                reward_cash=reward_cash,lost_cash=lost_cash,reward_utility=reward_utility,
                shop_loss=shop_upper,growth_loss=growth_loss,default_utility=net))
            utility=evaluate(rules['utility_formula'],policy(config)['formulas'],context_values)
            entry['utility_formula']={'name':rules['utility_formula'],'value':utility}
            if utility is not None:net=utility
        net+=rules['exceptions'].get(current['tag']['key'],0)+sum(rule.get('bias',0) for _,rule in matched)
        safe=p_skip+rules['maximum_clearance_loss']>=play_probability
        # An unavailable public shop distribution is uncertainty, not proof
        # that a shop has no value. Monetary skips must beat a known cost.
        rescue=rules.get('rescue',True) and p_current<=0 and p_skip>0
        immediate_survival_gain=rules.get('prefer_survival',True) and p_skip>p_after and p_skip>play_probability
        usable=shop_reason is None or options.get('model')=='legacy' or rescue
        preferred=safe and usable and (rescue or immediate_survival_gain or net>rules['minimum_net_utility'])
        entry.update(status='evaluated',preferred=preferred,skip_prediction=skip,play_prediction=base,
            play_reach_probability=p_current,skip_clear_probability=p_skip,play_clear_probability=play_probability,
            lost_payout_projection=lost_cash,unused_hand_payout_forgone_model=first.get('expected_unused_hand_income',0),
            unused_hand_payout_forgone_upper=max(0,config['hands']-1)*config['economy'].get('dollars_per_unused_hand',1),
            future_shop=dict(model='direct-first-moment-bound',graph_expected_gain=shop_upper,reason=shop_reason),
            shop_opportunity_upper_bound=shop_upper,growth_opportunity_lost=growth_loss,reward_utility=reward_utility,
            reward_cash=reward_cash,net_utility=net,native_calls=engine.budget[0],item_evaluations=item_evaluations,
            rescue=rescue,immediate_survival_gain=immediate_survival_gain,
            simulated_layouts=0,simulated_trajectories=0,comparable_endpoint=after['kind'],
            selection_order=['conditional current-response survival','reward minus payout, shop and growth opportunity'])
        if preferred:
            report['action']={'type':'skip_blind','blind':kind};report['reason']='direct reward value exceeds foregone payout, shop opportunity and growth under the survival guard'
        else:report['reason']='direct reward does not cover opportunity cost or survival is lower'
    except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:
        entry.update(status='unavailable',reason=str(error));report['reason']='Skip calculation unavailable; select the blind'
    report['limitations']=['Native response estimates are conditional on public current deals, not full-run survival.',
        'Shop opportunity bounds only classified positive utilities; unmodelled benefits remain uncertain, and no layouts are generated.',
        'Edition tags without known compatible offers have no guaranteed credited gain.',
        'Exactly one advertised Skip is selected; later tags are reconsidered after observation.']
    return report
