"""Contextual marginal purchase analysis. This module never buys an item."""
from copy import deepcopy
import json

import derrisor as d
from .model import ROOT, RULES, JOKERS, CONSUMABLES, HANDS, Unsupported, normalize, candidate
from .evaluate import Evaluator
from .history import PerformanceHistory
from .probability import item_distribution, waiting_cost
from .shop_search import reinvestment_gain, planet_search, reserve


def synergy_relations(source=None,target=None,relation=None):
    """Query rule relationships; records never add fixed score bonuses."""
    rows=json.loads((ROOT/"human_data/buyer/synergies.json").read_text())["relations"]
    return [r for r in rows if (source is None or r["source"]==source)
            and (target is None or r["target"]==target) and (relation is None or r["relation"]==relation)]


def _dominates(a,b):
    # Points are not exchanged for dollars. Pareto dimensions retain units.
    av=(a["clear_probability_interval"][0],a["discounted_clearance_utility"],a.get("surplus_reinvestment_gain",0),a["terminal_liquidation_wealth"],a["terminal_cash"])
    bv=(b["clear_probability_interval"][0],b["discounted_clearance_utility"],b.get("surplus_reinvestment_gain",0),b["terminal_liquidation_wealth"],b["terminal_cash"])
    return all(x>=y-1e-12 for x,y in zip(av,bv)) and any(x>y+1e-12 for x,y in zip(av,bv))


def _key(plan):
    p=plan["prediction"]
    return (p["clear_probability_interval"][0],p["discounted_clearance_utility"],p.get("surplus_reinvestment_gain",0),p["terminal_liquidation_wealth"],p["terminal_cash"],
            -plan["net_cost"],-len(plan["items"]),plan["plan_id"])


def _plan(config,items,sales,projection,baseline,identifier):
    projection=deepcopy(projection)
    projection["surplus_reinvestment_gain"]=reinvestment_gain(config,projection,baseline)
    delta=projection["mean_round_score"]-baseline["mean_round_score"]
    old_p=baseline["hand_formation"]["probabilities"];new_p=projection["hand_formation"]["probabilities"]
    return {"plan_id":identifier,"action":"save" if not items else "buy",
            "items":[{"id":r["id"],"name":r.get("name"),"kind":r.get("kind"),"cost":config.get("prices_paid",{}).get(r["id"],r["cost"])} for r in items],
            "sell_ids":list(sales),"net_cost":baseline["cash_after_purchase"]-config["money"],
            "delta_score":delta,"score_gain_ratio":projection["mean_round_score"]/max(baseline["mean_round_score"],1e-12),
            "delta_clearance_utility":projection["discounted_clearance_utility"]-baseline["discounted_clearance_utility"],
            "interest_lost_next_round":baseline["next_interest"]-projection["next_interest"],
            "delta_hand_probability":{h:new_p.get(h,0)-old_p.get(h,0) for h in sorted(set(new_p)|set(old_p))},
            "prediction":projection,"dominated":False,
            "target_policy":"native C preparation on simulated held cards" if config.get("transform") else None,
            "coverage":"modelled scoring and declared progression; see report limitations"}


def analyze_shop(state):
    """Rank legal plans and SAVE by survival evidence, margin, then dollars.

    Buying edits copied configurations. C scores all ordered card/Joker
    effects. Unknown offers are exclusions, never zero-valued pseudo-models.
    No dollars-to-Chips weight or actual game command is used.
    """
    excluded=[]
    try:config=normalize(state)
    except (Unsupported,ValueError,TypeError,KeyError) as error:
        return {"schema_version":1,"status":"insufficient_state","reason":str(error),
                "buylist":[{"plan_id":"save","action":"save","items":[],"sell_ids":[],"reason":str(error)}],
                "excluded":[]}
    options=config["options"]
    if not 0<options.get("gamma",1)<=1:raise ValueError("gamma must lie in (0,1]")
    if not 1<=options.get("max_rounds",4)<=24:raise ValueError("max_rounds must be in 1..24")
    evaluator=Evaluator()
    try:baseline=evaluator.evaluate(config)
    except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:
        return {"schema_version":1,"status":"unsupported_baseline","reason":str(error),
                "buylist":[{"plan_id":"save","action":"save","items":[],"sell_ids":[],"reason":str(error)}],
                "excluded":[]}
    plans=[_plan(config,[],[],baseline,baseline,"save")]
    evaluated=[];max_offers=options.get("max_offers",32)
    if type(max_offers) is not int or max_offers<1:raise ValueError("max_offers must be positive")
    offers=config["offers"][:max_offers]
    for offer in offers:
        legal=False;errors=[]
        alternatives=[None]+[r["id"] for r in config["jokers"] if not r.get("eternal")]
        for sell in alternatives:
            if sell is not None and offer.get("kind")!="Joker" and config["money"]>=offer["cost"]:continue
            try:
                changed=candidate(config,offer,sell=sell)
                prediction=evaluator.evaluate(changed)
                identifier=str(offer["id"])+(":"+str(sell) if sell is not None else "")
                plan=_plan(changed,[offer],[] if sell is None else [sell],prediction,baseline,identifier)
                plans.append(plan);evaluated.append((plan,changed,offer));legal=True
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:errors.append(str(error))
        if not legal:excluded.append({"id":offer["id"],"name":offer.get("name"),"reasons":sorted(set(errors))})
    # Two observed items only, with an explicit quadratic candidate budget.
    pair_budget=options.get("max_pairs",8);pairs=0;seen=set()
    for first,changed,offer in sorted(evaluated,key=lambda r:_key(r[0]),reverse=True):
        if pairs>=pair_budget:break
        for other in offers:
            if pairs>=pair_budget:break
            ids=(str(offer["id"]),str(other["id"]))
            if ids[0]==ids[1] or ids in seen:continue
            seen.add(ids);pairs+=1
            try:
                combined=candidate(changed,other)
                projection=evaluator.evaluate(combined)
                plan=_plan(combined,[offer,other],first["sell_ids"],projection,baseline,"pair:"+":".join(ids))
                second=next((r[0] for r in evaluated if r[2]["id"]==other["id"] and not r[0]["sell_ids"]),None)
                plan["interaction_delta_score"]=(plan["delta_score"]-first["delta_score"]-second["delta_score"]) if second else None
                plans.append(plan)
            except (Unsupported,d.Error,ValueError,TypeError,KeyError) as error:
                excluded.append({"id":"pair:"+":".join(ids),"reasons":[str(error)]})
    for plan in plans:
        plan["dominated"]=any(_dominates(other["prediction"],plan["prediction"]) for other in plans if other is not plan)
    plans.sort(key=lambda row:(not row["dominated"],*_key(row)),reverse=True)
    reroll=planet_search(config,evaluator,baseline) if plans[0]["action"]=="save" else {"recommended":False,"reason":"buy observed plan first"}
    recent=PerformanceHistory(state.get("history",config["raw"].get("history",[]))).metrics(config["version"])
    recent["estimated_clearance_margin"]=(recent["median_hand_score"]*config["hands"]/config["target"]-1
                                          if recent["median_hand_score"] is not None else None)
    catalog={**JOKERS,**CONSUMABLES}
    for name,hand in (("Eris","FLUSH_FIVE"),("Ceres","FLUSH_HOUSE"),("Planet X","FIVE_OF_A_KIND")):
        if name in catalog:catalog[name]=dict(catalog[name],secret_hand=hand)
    generation=config["raw"].get("generation",config["analysis"].get("generation",{}))
    distribution=item_distribution(catalog,generation,owned=[r.get("name") for r in config["jokers"]],
        displayed=[r.get("name") for r in offers],showman=any(r.get("name")=="Showman" and not r.get("debuffed") for r in config["jokers"]),
        played_hands=[HANDS.get(h,h) for h in config["analysis"].get("played_hand_types",[])])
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
            "Future expected scoring income is not committed as cash; only guaranteed income is projected.",
            "Future shop items are not assumed owned or free; encounter estimates do not imply survival or affordability.",
            "Reordering uses native pair swaps, without a claim of global ordering optimality.",
            "Tarot targets are currently editable cards or the native policy on simulated future held cards.",
            "Growth outside the explicitly modelled event rules is frozen at its observed current value.",
            "Held Gold, Blue/Purple seals, random money/items and future shop benefits are not projected as guaranteed resources."]
    for row in config["jokers"]:
        spec=JOKERS.get(row.get("name"),{}).get("pairplay",{}).get("jocker",{})
        if spec.get("effect")=="JOCKER_NONE" and not (spec.get("mult") or spec.get("xmult") or row.get("name") in RULES["joker_profiles"]):
            limits.append(f"{row.get('name')}: neutral current scoring; unmodelled resource/generation benefits omitted.")
    return {"schema_version":1,"status":"evaluated","buylist":plans,"recommended":plans[0]["plan_id"],
            "baseline":baseline,"pareto_frontier":[p["plan_id"] for p in plans if not p["dominated"]],
            "excluded":excluded,"configuration_version":config["version"],"recent_performance":recent,
            "generation":distribution,"waiting":wait,"limitations":limits,"reroll":reroll,
            "shop_policy":{"interest_reserve":reserve(config),"reinvestment":"positive score gain from surplus, after survival and horizon utility"},
            "coverage":{"offers_evaluated":len(offers),"offers_omitted_by_budget":max(0,len(config["offers"])-len(offers)),
                        "two_item_sets_tried":pairs,"pair_budget":pair_budget,"native_scenario_calls":evaluator.calls,"cache_hits":evaluator.hits},
            "native_budget":{"used":evaluator.budget[0],"limit":evaluator.budget[1],"exhausted":evaluator.budget[0]>=evaluator.budget[1]},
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
