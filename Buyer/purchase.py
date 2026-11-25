"""Contextual marginal purchase analysis. This module never buys an item."""
from copy import deepcopy
from math import log
import json

import derrisor as d
from .model import ROOT, RULES, JOKERS, CONSUMABLES, HANDS, Unsupported, normalize, candidate
from .evaluate import Evaluator
from .history import PerformanceHistory
from .probability import item_distribution, waiting_cost
from .shop_search import reinvestment_gain, reroll_search, reroll_distribution
from .pricing import price_table
from .market import DATA, forecast, projection_key, best_observed,progression_left
from .response import make_evaluator
from .connections import graph_report, priority, PriorityCache
from .priorities import identify, parameters, risk_budget, safe, survival_bounds, planet_preference
from .policies import current as policy, needs_graph, valuation_weight
from .strategy import interests, growth_value, voucher_plan,item_value,economic_value


def synergy_relations(source=None,target=None,relation=None):
    """Query rule relationships; records never add fixed score bonuses."""
    rows=json.loads((ROOT/"human_data/buyer/synergies.json").read_text())["relations"]
    return [r for r in rows if (source is None or r["source"]==source)
            and (target is None or r["target"]==target) and (relation is None or r["relation"]==relation)]


def _dominates(a,b):
    # Points are not exchanged for dollars. Pareto dimensions retain units.
    av=(a["clear_probability_interval"][0],a.get('model_clear_probability_interval',a['clear_probability_interval'])[0],a["discounted_clearance_utility"],a.get("surplus_reinvestment_gain",0),a["terminal_liquidation_wealth"],a["terminal_cash"],a.get("graph_strength",0),-a.get("expected_hands_used_next_blind",0),a.get("strategic_utility",0)+a.get("policy_base_value",0),a.get("policy_priority",0))
    bv=(b["clear_probability_interval"][0],b.get('model_clear_probability_interval',b['clear_probability_interval'])[0],b["discounted_clearance_utility"],b.get("surplus_reinvestment_gain",0),b["terminal_liquidation_wealth"],b["terminal_cash"],b.get("graph_strength",0),-b.get("expected_hands_used_next_blind",0),b.get("strategic_utility",0)+b.get("policy_base_value",0),b.get("policy_priority",0))
    return all(x>=y-1e-12 for x,y in zip(av,bv)) and any(x>y+1e-12 for x,y in zip(av,bv))


def _net_graph_value(plan):
    """Net strategic value after modeled economy, links and growth horizon."""
    prediction=plan['prediction']
    graph_value=plan.get('graph_value')
    if isinstance(graph_value,dict):
        structural=graph_value.get('total',0)
    else:
        synergy=plan.get('net_synergy_value',plan.get('graph_strength',0))
        structural=plan.get('strategic_utility',0)+plan.get('policy_base_value',0)+synergy
    return (structural+plan.get('economic_utility',0)+
            plan.get('reinvestment_weight',1)*prediction.get('surplus_reinvestment_gain',0))


def _key(plan):
    p=plan["prediction"]
    safety=plan.get('safety_policy',{})
    survival=survival_bounds(p,safety.get('probability_basis','confidence'))
    net_value=_net_graph_value(plan)
    ranked={'cash':p['terminal_cash'],'wealth':p['terminal_liquidation_wealth'],
            'score':p.get('mean_round_score',0),'clearance':p['discounted_clearance_utility'],
            'net_cost':-plan['net_cost'],'priority':plan.get('policy_priority',0),
            'growth':plan.get('strategic_utility',0),'synergy':plan.get('net_synergy_value',0)}
    extra=tuple(ranked[field] for field in plan.get('ranking_criteria',[]))
    common=(plan.get('policy_priority',0),p['discounted_clearance_utility'],
            -p.get('expected_hands_used_next_blind',0),p.get('surplus_reinvestment_gain',0),
            p['terminal_liquidation_wealth'],p['terminal_cash'],-plan['net_cost'],
            -len(plan['items']),plan.get('planet_preference',0),plan['plan_id'])
    if safety.get('ranking_mode')=='net_graph':
        # Once SAVE is above the floor, eligible options are compared by their
        # net long-term graph value. A small survival gain cannot win by itself.
        return (*extra,net_value,*survival,*common)
    return (*survival,*extra,net_value,*common)


def _plan(config,items,sales,projection,baseline,identifier):
    from .graph import purchase_base_value
    base_trace=purchase_base_value(items,sales,config);base=base_trace['value']
    projection=deepcopy(projection)
    projection["policy_base_value"]=base
    projection["surplus_reinvestment_gain"]=reinvestment_gain(config,projection,baseline)
    delta=projection["mean_round_score"]-baseline["mean_round_score"]
    old_p=(baseline.get("hand_formation") or {}).get("probabilities",{});new_p=(projection.get("hand_formation") or {}).get("probabilities")
    return {"plan_id":identifier,"action":"save" if not items else "buy",
            "items":[{"id":r["id"],"name":r.get("name"),"kind":r.get("kind"),"cost":config.get("prices_paid",{}).get(r["id"],r["cost"])} for r in items],
            "sell_ids":list(sales),"net_cost":baseline["cash_after_purchase"]-config["money"],
            "delta_score":delta,"score_gain_ratio":projection["mean_round_score"]/max(baseline["mean_round_score"],1e-12),
            "delta_clearance_utility":projection["discounted_clearance_utility"]-baseline["discounted_clearance_utility"],
            "interest_lost_next_round":baseline["next_interest"]-projection["next_interest"],
            "delta_hand_probability":({h:new_p.get(h,0)-old_p.get(h,0) for h in sorted(set(new_p)|set(old_p))} if new_p is not None else None),
            "prediction":projection,"dominated":False,
            "economic_utility":economic_value(config,projection,baseline),
            "policy_base_value":base,"policy_base_trace":base_trace,
            "safety_policy":risk_budget(config,baseline),
            "ranking_criteria":policy(config).get('ranking',{}).get(risk_budget(config,baseline)['ranking_mode'],[]),
            "reinvestment_weight":valuation_weight(config,'reinvestment_weight'),
            "target_policy":"native C preparation on simulated held cards" if config.get("transform") else None,
            "coverage":"modelled scoring and declared progression; see report limitations"}


def analyze_shop(state, *, on_progress=None, profile=None):
    """Guard legal plans against SAVE, then rank by risk zone and net graph value.

    Buying edits copied configurations. C scores all ordered card/Joker
    effects. Unknown offers are exclusions, never zero-valued pseudo-models.
    No dollars-to-Chips weight or actual game command is used.
    """
    def emit_progress(event):
        if on_progress is not None:
            try:
                on_progress(event)
            except Exception:
                # A read-only debug monitor must never abort a purchase decision.
                pass
    def progress(stage, **values):
        emit_progress({'stage':stage,**values})
    def checked(plan):
        if on_progress is None:
            return
        progress('candidate',plan=plan,rank=list(_key(plan)),
                 statistics=evaluator.diagnostics() if hasattr(evaluator,'diagnostics') else None)
    progress('normalizing')
    excluded=[]
    try:config=normalize(state) if profile is None else normalize(state,profile=profile)
    except (Unsupported,ValueError,TypeError,KeyError) as error:
        return {"schema_version":1,"status":"insufficient_state","reason":str(error),
                "buylist":[{"plan_id":"save","action":"save","items":[],"sell_ids":[],"reason":str(error)}],
                "excluded":[]}
    options=config["options"]
    if not policy(config)['packs'].get('open',True):
        config['offers']=[row for row in config['offers'] if row.get('kind')!='Booster']
    parameters(config)
    # The default evaluates the observed next blind. Explicit diagnostic
    # horizons/pair budgets remain supported by the existing evaluator.
    options.setdefault('max_rounds',1)
    options.setdefault('max_pairs',0)
    options.setdefault('future_tarot_growth',False)
    if not 0<options.get("gamma",1)<=1:raise ValueError("gamma must lie in (0,1]")
    if not 1<=options.get("max_rounds",24)<=24:raise ValueError("max_rounds must be in 1..24")
    evaluator=make_evaluator(config)
    if on_progress is not None and hasattr(evaluator,'on_progress'):
        evaluator.on_progress=emit_progress
    progress('baseline',ante=config['ante'],money=config['money'])
    try:baseline=evaluator.evaluate(config)
    except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:
        return {"schema_version":1,"status":"unsupported_baseline","reason":str(error),
                "buylist":[{"plan_id":"save","action":"save","items":[],"sell_ids":[],"reason":str(error)}],
                "excluded":[]}
    config["graph_component_references"]=baseline.get("native_component_means",{})
    config["graph_hand_probabilities"]=(baseline.get("hand_formation") or {}).get("probabilities",{})
    build_interests=interests(config,baseline)
    config['graph_hand_probabilities']=build_interests['availability']
    config['options']['growth_rounds']=policy(config)['growth']['horizon_blinds']
    voucher_budget=voucher_plan(config,baseline)
    plans=[_plan(config,[],[],baseline,baseline,"save")]
    checked(plans[0])
    plan_configs={'save':config}
    market_evaluator=evaluator
    market_evaluator.budget[1]=options.get('max_market_native_calls',
        DATA['computation'].get('response_native_calls',300000) if options.get('model','graph-v3') in ('connections-v2','graph-v3') else DATA['computation']['max_market_native_calls'])
    pack_reports=[]
    schedule=PriorityCache()
    evaluated=[];policy_decisions={r['id']:decision for r in config['offers']
        if (decision:=identify(r,config)) is not None};score_checks_avoided=0
    max_offers=options.get("max_offers",32)
    if type(max_offers) is not int or max_offers<1:raise ValueError("max_offers must be positive")
    def offer_priority(row):
        decision=policy_decisions.get(row['id'])
        return (row.get('kind')!='Booster',decision['priority'] if decision else 0,
                (0,0) if decision and decision['definitive'] and not needs_graph(row,config) else schedule.priority(row,config)[0])
    offers=(sorted(config['offers'],key=offer_priority,reverse=True)
            if options.get('connection_priority',True) else config['offers'])[:max_offers]
    progress('priority_cache',priority_cache=schedule.snapshot())
    if on_progress is not None:
        from .context_graph import build_report
        progress('connections',graph=build_report(config,offers))
    for offer in offers:
        if offer.get('kind')=='Booster':continue
        decision=policy_decisions.get(offer['id'])
        if decision and decision['definitive'] and not decision['buy'] and not needs_graph(offer,config):
            excluded.append({'id':offer['id'],'name':offer.get('name'),'reasons':[decision['reason']]})
            continue
        graph_skipped=bool(decision and decision['definitive'] and not needs_graph(offer,config))
        graph_value,edges,resources=(((0,0),[],[]) if graph_skipped else schedule.priority(offer,config))
        if needs_graph(offer,config):
            decision=identify(offer,config,extra=dict(graph_strength=graph_value[0],growth_strength=growth_value(offer,config,baseline)['value']))
            if decision:policy_decisions[offer['id']]=decision
            if decision and decision['definitive'] and not decision['buy']:
                excluded.append({'id':offer['id'],'name':offer.get('name'),'reasons':[decision['reason']]});continue
        legal=False;errors=[]
        # Negative user values explicitly permit retirement with a free slot;
        # ordinary replacements still require capacity or funding pressure.
        replacement=(len(config['jokers'])>=config['joker_limit'] or config['money']-offer['cost']<config['cash_floor'])
        inventory=policy(config).get('inventory',{})
        from .graph import base_value
        alternatives=[None]+[r["id"] for r in config["jokers"] if not r.get("eternal")
                            and r['name'] not in inventory.get('preserve',[])
                            and (replacement or r['name'] in inventory.get('replace',[])
                                 or base_value(r,config)['value']<0)]
        for sell in alternatives:
            if sell is not None and offer.get("kind")!="Joker" and config["money"]>=offer["cost"]:continue
            progress('evaluating',offer={k:offer.get(k) for k in ('id','name','kind','cost')},sell=sell)
            try:
                changed=candidate(config,offer,sell=sell)
                # Pure cash effects leave the score law unchanged unless an
                # owned mechanic consumes money/Tarot usage. Reuse the native
                # surface then; otherwise use its exact changed-cash evaluation.
                from .connections import features
                cash_sensitive=any('money' in features(r) or 'Tarot' in features(r) or
                    r.get('name') in ('Bootstraps','Bull','Fortune Teller','Vampire') or r.get('engine')
                    for r in config['jokers'])
                direct=(decision and not decision.get('score_check',True) and not cash_sensitive
                    and offer.get('kind')=='Tarot'
                    and RULES['tarot_transforms'].get(offer.get('name'),{}).get('op') in ('cash_double','sell_total'))
                if direct:
                    prediction=deepcopy(baseline)
                    delta=changed['money']-config['money']
                    for key in ('terminal_cash','terminal_liquidation_wealth','cash_after_purchase'):
                        prediction[key]+=delta
                    from .evaluate import interest
                    prediction['next_interest']=interest(changed['money'],changed['economy'])
                    prediction['cash_projection_scope']='immediate cash delta; additional horizon interest not credited'
                    score_checks_avoided+=1
                else:prediction=evaluator.evaluate(changed,formation=False)
                allowed,reason=safe(config,changed,prediction,baseline)
                if not allowed:raise Unsupported(reason)
                configured_priority=policy(config)['item_priorities'].get(offer.get('name'),0)
                clearance_gain=prediction.get('model_clear_probability_interval',prediction['clear_probability_interval'])[0]>baseline.get('model_clear_probability_interval',baseline['clear_probability_interval'])[0]
                if (offer.get('kind')!='Voucher' and changed['money']<config['money'] and changed['money']-changed['cash_floor']<voucher_budget['reserve']
                        and configured_priority<policy(config)['vouchers']['minimum_priority'] and not clearance_gain):
                    raise Unsupported('reserved for an important offered Voucher; no immediate survival improvement')
                identifier=str(offer["id"])+(":"+str(sell) if sell is not None else "")
                plan=_plan(changed,[offer],[] if sell is None else [sell],prediction,baseline,identifier)
                plan['graph_strength']=graph_value[0]
                plan['prediction']['graph_strength']=graph_value[0]
                plan['relations']={'edges':edges,'resources':resources,'potential':graph_value[0]}
                growth=growth_value(offer,config,baseline)
                marginal=(item_value(offer,config,baseline)['value'] if offer.get('kind')=='Planet' else
                    log(max(1,prediction['mean_score_per_played_hand'])/max(1,baseline['mean_score_per_played_hand']))+growth['value'])
                if offer.get('kind')=='Planet':marginal-=plan['policy_base_trace']['acquired_total']
                if not progression_left(config):marginal=0
                plan['growth']=growth;plan['strategic_utility']=marginal+(decision or {}).get('strategic_value',0)
                plan['policy_priority']=configured_priority
                # Planet item-value already includes its pair relations.
                synergy=0 if offer.get('kind')=='Planet' else sum(edge['strength'] for edge in edges)
                if sell is not None and not graph_skipped:
                    kept={**config,'jokers':[row for row in config['jokers'] if row['id']!=sell]}
                    sold=next(row for row in config['jokers'] if row['id']==sell)
                    _,lost,_=schedule.priority(sold,kept)
                    if offer.get('kind')=='Planet':
                        plan['strategic_utility']+=item_value(offer,kept,baseline)['value']-item_value(offer,config,baseline)['value']
                    else:
                        _,retained,_=schedule.priority(offer,kept)
                        synergy=sum(edge['strength'] for edge in retained)
                    synergy-=sum(edge['strength'] for edge in lost)
                plan['net_synergy_value']=synergy
                if decision:plan['policy']=decision;plan['policy_priority']=max(configured_priority,decision['priority'])
                if offer.get('kind')=='Voucher':
                    window=next((r for r in voucher_budget['vouchers'] if r['id']==offer['id']),{})
                    plan['voucher_window']=window
                    # Below the important-Voucher threshold, ordinary
                    # economic value must justify the spend. A higher
                    # interest ceiling with no current yield cannot outrank
                    # a useful observed action solely by its catalog label.
                    if window.get('priority',0)>=policy(config)['vouchers']['minimum_priority']:
                        plan['policy_priority']=max(plan['policy_priority'],window['priority'])
                    from .evaluate import interest
                    if (window.get('can_defer') and policy(config)['vouchers']['defer_when_safe'] and not clearance_gain
                        and interest(config['money'],config['economy'])>interest(changed['money'],changed['economy'])):
                        plan.update(native_eligible=False,deferred=True,safety_block='Voucher remains this Ante; preserve interest and expiring offers until the last shop')
                plan['prediction']['strategic_utility']=plan['strategic_utility']
                plan['prediction']['policy_priority']=plan.get('policy_priority',0)
                plan['planet_preference']=planet_preference(offer,config) if offer.get('kind')=='Planet' else 0
                plans.append(plan);plan_configs[identifier]=changed
                if not (decision and decision['definitive']):evaluated.append((plan,changed,offer))
                legal=True
                checked(plan)
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:errors.append(str(error))
        if not legal:
            excluded.append({"id":offer["id"],"name":offer.get("name"),"reasons":sorted(set(errors))})
            progress('excluded',offer=excluded[-1])
    # Observed complement pairs share one cash budget. Include a Booster
    # when an actual producer/consumer connection justifies its extra forecast.
    pair_budget=options.get("max_pairs",8);pairs=0;seen=set();jobs=[]
    for first,changed,offer in (evaluated if pair_budget else []):
        for other in offers:
            if other['id']==offer['id']:continue
            strength=schedule.pair(offer,other,changed)
            if other.get('kind')=='Booster' and strength<=0:continue
            jobs.append((strength,first,changed,offer,other))
    if options.get('connection_priority',True):
        jobs.sort(key=lambda job:(job[0],_key(job[1])),reverse=True)
    progress('priority_cache',priority_cache=schedule.snapshot())
    for strength,first,changed,offer,other in jobs:
        if pairs>=pair_budget:break
        progress('pair',items=[offer.get('name'),other.get('name')],connection_potential=strength)
        ids=(str(offer['id']),str(other['id']),tuple(first['sell_ids']))
        if ids in seen:continue
        seen.add(ids);pairs+=1
        try:
            if other.get('kind')=='Booster':
                pack=forecast(changed,market_evaluator,first['prediction'],offer=other)
                projection={**pack['prediction'],'hand_formation':None}
                combined=dict(changed,money=changed['money']-pack['cost'])
                combined['prices_paid']={**changed.get('prices_paid',{}),other['id']:pack['cost']}
                plan=_plan(combined,[offer,other],first['sell_ids'],projection,baseline,'pair:'+':'.join(ids[:2])+(':'+','.join(ids[2]) if ids[2] else ''))
                plan['pack_continuation']=pack
                plan['connection_potential']=strength
                if 'strategic_net_utility' in pack:
                    plan['strategic_utility']=first.get('strategic_utility',0)+pack['graph_expected_gain']
                    plan['graph_strength']=strength
                    plan['net_synergy_value']=strength
                    plan['prediction']['strategic_utility']=plan['strategic_utility']
                plan['native_eligible']=pack.get('eligible',True)
            else:
                combined=candidate(changed,other)
                projection=evaluator.evaluate(combined,formation=False)
                plan=_plan(combined,[offer,other],first['sell_ids'],projection,baseline,'pair:'+':'.join(ids[:2])+(':'+','.join(ids[2]) if ids[2] else ''))
                plan['strategic_utility']=log(max(1,projection['mean_score_per_played_hand'])/max(1,baseline['mean_score_per_played_hand']))+first.get('growth',{}).get('value',0)+growth_value(other,changed,first['prediction'])['value']
                plan['graph_strength']=strength
                plan['net_synergy_value']=strength
                plan['prediction']['strategic_utility']=plan['strategic_utility']
                second=next((r[0] for r in evaluated if r[2]['id']==other['id'] and not r[0]['sell_ids']),None)
                plan['interaction_delta_score']=(plan['delta_score']-first['delta_score']-second['delta_score']) if second else None
            plans.append(plan);plan_configs[plan['plan_id']]=combined
            checked(plan)
        except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:
            excluded.append({'id':'pair:'+':'.join(ids[:2]),'reasons':[str(error)]})
    # Compare a regenerated row against the SAME feasible joint planner on
    # its already observed counterpart. Otherwise rolling can be preferred
    # forever just because the forecast buys two cards while live buys one.
    upper=[r for r in offers if r.get('shop_area')=='jokers' or
           ('offers' in config['raw'] and r['kind'] not in ('Booster','Voucher'))]
    source=config['raw'].get('generation',config['analysis'].get('generation',{}))
    if options.get('max_pairs',0)>0 and len(upper)>1 and source.get('slots_per_reroll'):
        try:
            changed,projection,steps=best_observed(config,upper,market_evaluator,baseline)
            if steps:
                items=[step['row'] for step in steps];sales=[step['sell'] for step in steps if step['sell']]
                identifier='joint:'+':'.join(item['id'] for item in items)
                plan=_plan(changed,items,sales,projection,baseline,identifier)
                prices={item['id']:item['cost'] for item in plan['items']}
                ordered=[]
                for step in steps:
                    if step['sell']:ordered.append({'type':'sell_item','id':step['sell']})
                    row=step['row'];ordered.append({'type':'buy_item','id':row['id'],'name':row['name'],
                                                   'kind':row['kind'],'cost':prices[row['id']]})
                plan['execution_steps']=ordered;plans.append(plan);plan_configs[identifier]=changed
        except (Unsupported,d.Error,ValueError) as error:
            excluded.append({'id':'joint-observed-row','reasons':[str(error)]})
    for offer in [row for row in offers if row.get('kind')=='Booster']:
        progress('pack',offer={k:offer.get(k) for k in ('id','name','kind','cost')})
        try:
            report=forecast(config,market_evaluator,baseline,offer=offer)
            report['offer_id']=offer['id'];pack_reports.append(report)
            prediction={**report['prediction'],'hand_formation':None}
            paid=dict(config,money=config['money']-report['cost'],prices_paid={**config.get('prices_paid',{}),offer['id']:report['cost']})
            plan=_plan(paid,[offer],[],prediction,baseline,offer['id'])
            plan.update(action='open_pack',pack=report)
            if 'strategic_net_utility' in report:
                plan['strategic_utility']=report['graph_expected_gain']
                plan['prediction']['strategic_utility']=plan['strategic_utility']
                allowed,reason=safe(config,paid,prediction,baseline)
                plan['native_eligible']=allowed and report['eligible']
                if not plan['native_eligible']:plan['safety_block']=reason or 'pack marginal utility does not cover its opportunity cost'
                plan_configs[offer['id']]=paid
            plans.append(plan)
            checked(plan)
        except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:
            excluded.append({'id':offer['id'],'name':offer.get('name'),'reasons':[str(error)]})
    verification=None
    if options.get('live_execution') and options.get('model','graph-v3') in ('connections-v2','graph-v3') and options.get('verify_native',False):
        validator=Evaluator();native_base=validator.evaluate(config,formation=False)
        verification={'baseline':native_base,'plans':[],'scope':'existing native multi-hand/discard policy on public synthetic deals; observed finalists only'}
        finalists=sorted([p for p in plans if p['action']=='buy' and not p.get('pack_continuation')],key=_key,reverse=True)[:3]
        for plan in plans:
            if plan['action']=='buy' and not plan.get('pack_continuation'):plan['native_eligible']=False
        for plan in finalists:
            try:
                checked=validator.evaluate(plan_configs[plan['plan_id']],formation=False)
                valid=projection_key(config,checked,native_base)>=projection_key(config,native_base,native_base)
                plan['native_eligible']=valid
                verification['plans'].append({'plan_id':plan['plan_id'],'eligible':valid,'prediction':checked})
            except (Unsupported,d.Error,ValueError) as error:
                verification['plans'].append({'plan_id':plan['plan_id'],'eligible':False,'reason':str(error)})
        verification['native_calls']=validator.budget[0]
    for plan in plans:
        if plan['action']=='save':continue
        changed=plan_configs.get(plan['plan_id'])
        if changed is not None:
            allowed,reason=safe(config,changed,plan['prediction'],baseline)
            if not allowed:plan.update(native_eligible=False,safety_block=reason)
    eligible=[p for p in plans if p.get('native_eligible',True)]
    for plan in plans:plan['net_graph_value']=_net_graph_value(plan)
    safety=plans[0]['safety_policy']
    graph_first=safety['ranking_mode']=='net_graph' and safety['probability_basis']=='model'
    for plan in plans:
        plan["dominated"]=not plan.get('native_eligible',True) or any(
            _dominates(other['prediction'],plan['prediction']) for other in eligible if other is not plan
            and (not graph_first or other['net_graph_value']>=plan['net_graph_value']))
    plans.sort(key=lambda row:(row.get('native_eligible',True),graph_first or not row['dominated'],*_key(row)),reverse=True)
    progress('reroll',native_calls=market_evaluator.budget[0])
    reroll=(dict(recommended=False,reason='advantageous observed purchase; reobserve after execution',
                        slots=source.get('slots_per_reroll'),cost=config['analysis'].get('reroll_cost',0),mandatory_interest_reserve=0)
            if plans[0]['action']!='save' else reroll_search(config,market_evaluator,baseline,plans[0]['prediction']))
    progress('ranked',recommended=plans[0]['plan_id'],reroll=reroll,native_calls=market_evaluator.budget[0])
    recommended_action='reroll_shop' if reroll.get('recommended') else plans[0]['action']
    recent=PerformanceHistory(state.get("history",config["raw"].get("history",[]))).metrics(config["version"])
    recent["estimated_clearance_margin"]=(recent["median_hand_score"]*config["hands"]/config["target"]-1
                                          if recent["median_hand_score"] is not None else None)
    graph_trace=None
    if options.get('model','graph-v3')=='graph-v3':
        from .graph import value_trace
        graph_trace=value_trace(plan_configs.get(plans[0]['plan_id'],config),plans[0]['prediction'])
    catalog={**JOKERS,**CONSUMABLES}
    for name,hand in (("Eris","FLUSH_FIVE"),("Ceres","FLUSH_HOUSE"),("Planet X","FIVE_OF_A_KIND")):
        if name in catalog:catalog[name]=dict(catalog[name],secret_hand=hand)
    generation=config["raw"].get("generation",config["analysis"].get("generation",{}))
    distribution=item_distribution(catalog,generation,owned=[r.get("name") for r in config["jokers"]],
        displayed=[r.get("name") for r in offers],showman=any(r.get("name")=="Showman" and not r.get("debuffed") for r in config["jokers"]),
        played_hands=[HANDS.get(h,h) for h in config["analysis"].get("played_hand_types",[])])
    try:
        pricing=price_table(config,reroll_distribution(config))
    except (ValueError,TypeError,KeyError) as error:
        pricing={"status":"incomplete","reason":str(error)}
    wait=[]
    for name in options.get("wait_for",[]):
        probability=distribution.get("individual",{}).get(name)
        slots=generation.get("slots_per_reroll")
        wait.append({"name":name,"probability_per_slot":probability,
                     "availability":waiting_cost(probability,options.get("future_opportunities",2),
                         config["analysis"].get("reroll_cost",0),independent=False,slots_per_reroll=slots)
                         if probability is not None and slots is not None else None})
    limits=["Future targets after the observed next Blind are standard score-only scenarios, without unknown boss rules.",
            "Clearance intervals condition on this public-deck/native-discard policy; they are not calibrated run win rates.",
            "Observed affordability uses observed cash; horizon cash uses model moments and never authorizes a real purchase.",
            "Future shop items are not assumed owned or free; encounter estimates do not imply survival or affordability.",
            "Reordering uses native pair swaps, without a claim of global ordering optimality.",
            "Tarot targets are currently editable cards or the native policy on simulated future held cards.",
            "Growth outside the explicitly modelled event rules is frozen at its observed current value.",
            "Held Gold, Blue/Purple seals, random money/items and future shop benefits are not projected as guaranteed resources."]
    for row in config["jokers"]:
        spec=JOKERS.get(row.get("name"),{}).get("pairplay",{}).get("jocker",{})
        if spec.get("effect")=="JOCKER_NONE" and not (spec.get("mult") or spec.get("xmult") or row.get("name") in RULES["joker_profiles"] or row.get('name') in RULES.get('round_resources',{}) or row.get('name') in RULES['hand_size']):
            limits.append(f"{row.get('name')}: neutral current scoring; unmodelled resource/generation benefits omitted.")
    connections=graph_report(config,[row for row in offers
        if not policy_decisions.get(row['id'],{}).get('definitive')],cache=schedule)
    connections['specific_policies']=policy_decisions
    return {"schema_version":1,"status":"evaluated","buylist":plans,"recommended":plans[0]["plan_id"],
            'model':options.get('model','graph-v3'),'compiled_graph':graph_trace,
            'connections':connections,'priority_cache':schedule.snapshot(),'suppression':dict(getattr(evaluator,'suppressed',{})),
            'native_finalist_verification':verification,
            "recommended_action":recommended_action,"packs":pack_reports,
            "baseline":baseline,"pareto_frontier":[p["plan_id"] for p in plans if not p["dominated"]],
            "excluded":excluded,"configuration_version":config["version"],"recent_performance":recent,
            "generation":distribution,"pricing":pricing,"waiting":wait,"limitations":limits,"reroll":reroll,
            "shop_policy":{"mandatory_interest_reserve":0,"interest_cap_reference":config["economy"].get("interest_cap",25),
                           "reroll_limit":"explicit user option only; no default cap",
                           "priority":"survival lower bounds while below the floor; net graph value inside the safe zone",
                           "risk_budget":plans[0]['safety_policy']},
            "policies":policy_decisions,"policy_version":config['_runtime']['version'],"profile":config['_profile'],
            "strategic_interests":build_interests,"voucher_budget":voucher_budget,
            "coverage":{"score_checks_avoided":score_checks_avoided,"offers_evaluated":len(offers),"offers_omitted_by_budget":max(0,len(config["offers"])-len(offers)),
                        "two_item_sets_tried":pairs,"pair_budget":pair_budget,"native_scenario_calls":evaluator.calls,"cache_hits":evaluator.hits},
            "native_budget":{"used":evaluator.budget[0],"limit":evaluator.budget[1],"exhausted":evaluator.budget[0]>=evaluator.budget[1]},
            "market_native_budget":{"used":market_evaluator.budget[0],"limit":market_evaluator.budget[1]},
            "rules_source":"human_data/buyer/rules.json + installed Lua; scoring in existing C",
            "skip_interface":{"forecast":"baseline","economy":"prediction.terminal_cash","horizon":"horizon_targets","implemented_decision":False},
            }


def make_buylist(state):
    """Rank feasible purchase plans plus SAVE, without network or mutation.

    analyze_shop(state) additionally reports exclusions, coverage and diagnostics.
    """
    return analyze_shop(state)["buylist"]


def compare_deck_transform(state,operation,targets):
    """Quantify ΔP(selectable type) and Δscore for explicitly editable targets."""
    from .model import transform
    config=normalize(state)
    if not set(targets)<=set(config["raw"].get("editable_card_ids",[])):
        raise Unsupported("deck edit targets must be explicitly editable now")
    changed=deepcopy(config);changed["deck"]=transform(config["deck"],operation,targets)
    engine=Evaluator();before=engine.evaluate(config);after=engine.evaluate(changed)
    old=before["hand_formation"]["probabilities"];new=after["hand_formation"]["probabilities"]
    return {"before":before,"after":after,"delta_score":after["mean_round_score"]-before["mean_round_score"],
            "delta_hand_probability":{h:new.get(h,0)-old.get(h,0) for h in set(old)|set(new)}}
