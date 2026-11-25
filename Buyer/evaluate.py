"""Bounded, reproducible public-deck scenarios scored exclusively in C."""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from itertools import combinations
from math import comb, floor
import random
from threading import Lock
from statistics import mean, median

import derrisor as d
from .model import (RULES, CONSUMABLES, Unsupported, joker, evolve, transform, hand_shift, shift_round_resources)
from .probability import dkw_error, formation_probabilities

_NATIVE_BUDGET_LOCK=Lock()
from .history import configuration_version


def interest(cash,economy):
    """Dollars/round: rate * floor(min(max(cash,0), cap)/5)."""
    if economy.get("no_interest"):return 0
    cap=economy.get("interest_cap",25);rate=economy.get("interest_amount",1)
    if cap<0 or rate<0:raise ValueError("invalid interest parameters")
    return rate*floor(min(max(0,cash),cap)/5)


def horizon(config):
    """A bounded list of score-only Blind scenarios, not hidden future bosses."""
    options=config["options"];given=options.get("future_targets")
    if given is not None:
        if not given or any(v<=0 for v in given):raise ValueError("future_targets must be positive")
        return list(given[:options.get("max_rounds",24)]),"explicit_score_scenarios"
    kind=config["next_kind"]
    if kind not in ("Small","Big","Boss"):
        return [config["target"]],"only_observed_next_target; subsequent kind unknown"
    final=options.get("final_ante",8);ante=config["ante"]
    if final<ante:return [config["target"]],"current_round_only_after_final_ante"
    if options.get('model','graph-v3') in ('graph-v3','graph-fast'):
        from .graph import load_graph
        graph=load_graph()
        if graph is None:raise Unsupported('compiled Buyer graph unavailable; run make buyer-graph all')
        tables=graph['ante_targets']
    else:tables=RULES['base_blinds']
    table=tables.get(str(config["analysis"].get("scaling",1)))
    if table is None:return [config["target"]],"unsupported_score_scaling"
    targets=[config["target"]];index=("Small","Big","Boss").index(kind)
    remaining=(final-ante)*3+3-index
    for step in range(1,min(remaining,options.get("max_rounds",24))):
        a=ante+(index+step)//3;i=(index+step)%3
        if a>len(table):break
        score_ante=a+config["analysis"].get("score_ante",ante)-ante
        if score_ante>len(table):break
        targets.append((100 if score_ante<1 else table[score_ante-1])*(1,1.5,2)[i])
    return targets,"observed_next_target_then_standard_score_only_scenarios; boss rules unknown"


def _native(config,held,bag,hands,discards,target,*,preserve_order=False):
    j=[joker(row,config["deck"],config["raw"],fresh=row.get("_fresh",False)) for row in config["jokers"]]
    rule=config.get('visible_blind_rule',{})
    smeared=any(row.effect=='JOCKER_SMEARED' for row in j)
    pareidolia=any(row.effect=='JOCKER_PAREIDOLIA' for row in j)
    def observed_debuff(c):
        wanted=rule.get('suit')
        suit_match=False
        if wanted is not None:
            suit_match=c.enchant!='ENCHANT_STONE' and (c.enchant=='ENCHANT_WILD' or
                ((c.nipe in (0,2))==(wanted in (0,2)) if smeared else c.nipe==wanted))
        face_match=rule.get('faces') and (pareidolia or c.enchant!='ENCHANT_STONE' and 11<=c.level<=13)
        matches=suit_match or face_match
        return replace(c,debuffed=True) if matches else c
    held=[observed_debuff(c) for c in held]
    if not preserve_order:held=sorted(held,key=lambda c:(-c.level,c.nipe,c.id))
    bag=[observed_debuff(c) for c in bag]
    state=d.GameState(max(0,target),held,money=int(config["money"]),hands=hands,discard=discards,
                      cards_in_hands_regular=config["hand_size"],deck=sorted(bag,key=lambda c:c.id),
                      jockers=j,poker_hands=config["levels"],tarot_usage=config["tarot_usage"],
                      max_jokers=max(1,config["joker_limit"]),lucky_money_denominator=15,
                      required_play_count=rule.get('required_play_count',0),
                      halve_hand_base=rule.get('halve_hand_base',False),expose_activation_counts=True)
    return state


def _prune(config):
    removed=[r for r in config["jokers"] if r.get("_expired")]
    for row in removed:shift_round_resources(config,row,-1)
    config["joker_limit"]-=sum(str(r.get("edition_key","")).removeprefix("e_")=="negative" for r in removed)
    config["hand_size"]-=sum(hand_shift(r) for r in removed)
    config["cash_floor"]+=20*sum(r.get("name")=="Credit Card" and not r.get("debuffed") for r in removed)
    config["jokers"]=[r for r in config["jokers"] if not r.get("_expired")]


def _before_round(config,kind,rng):
    for row in list(config["jokers"]):
        if row.get("debuffed"):continue
        profile=RULES["joker_profiles"].get(row.get("name"),{})
        if profile.get("madness") and kind=="unknown":raise Unsupported("Madness requires the next Blind kind")
        if profile.get("madness") and kind!="Boss":
            value=joker(row,config["deck"],config["raw"],fresh=row.get("_fresh",False)).xmult
            row.setdefault("_values",{})["xmult"]=(value or 1)+profile["madness"]
            choices=[r for r in config["jokers"] if r is not row and not r.get("eternal")]
            if choices:rng.choice(choices)["_expired"]=True
    _prune(config)


def _call(state,budget,**kwargs):
    if budget is not None:
        with _NATIVE_BUDGET_LOCK:
            if budget[0]>=budget[1]:raise Unsupported("native evaluation budget exhausted")
            budget[0]+=1
    return d.decide_blind(state,**kwargs)


def _one_deferred_tarot(config,held,bag,budget,target_cache=None):
    pending=config.get("transform")
    if not pending:return held,bag,None
    op=pending["operation"];name=pending["name"]
    count=min(op.get("count",0),len(held))
    if not count or (op["op"]=="copy" and count<2):return held,bag,"Tarot held: insufficient targets"
    item_spec=CONSUMABLES.get(name,{}).get("pairplay",{}).get("item")
    targets=[]
    if item_spec:
        state=_native(config,held,bag,config["hands"],config["discards"],config["target"],preserve_order=True)
        state.items=[d.Item("prospective-tarot",**item_spec)]
        cache_key=None
        if target_cache is not None:
            from dataclasses import asdict
            fields=asdict(state)
            for group in ('cards_in_hand','jockers','deck','items'):
                for value in fields[group]:value.pop('id',None)
            if not any('MONEY' in j.effect for j in state.jockers):fields['money']=0
            fields['deck']=[{'count':len(state.deck)}] if any(j.effect=='JOCKER_DECK_CHIPS' for j in state.jockers) else []
            cache_key=configuration_version(fields)
        cached=target_cache.get(cache_key) if target_cache is not None else None
        if cached is None:
            decision=_call(state,budget,allow_discard=False)
            if target_cache is not None:target_cache[cache_key]=(decision['action']['type'],[r['slot'] for r in decision['action'].get('targets',[])])
        else:
            kind,slots=cached
            decision={'action':{'type':kind,'targets':[{'id':state.cards_in_hand[i].id,'slot':i} for i in slots]}}
        if decision["action"]["type"] not in ("USE_CONSUMABLE","USE_PLANET"):
            return held,bag,"Tarot held: native immediate policy did not use it"
        targets=[t["id"] for t in decision["action"].get("targets",[])]
        if op["op"]=="copy":targets.reverse()
    elif op["op"]=="destroy":
        # Compare every eligible removal up to the explicit target budget.
        best=None
        for ids in combinations([c.id for c in held],count):
            remaining=[c for c in held if c.id not in ids]
            if not remaining:continue
            score=_call(_native(config,remaining,bag,config["hands"],config["discards"],config["target"]),budget,
                                 allow_discard=False)["evaluation"]["expected_awarded_score"]
            candidate=(score,tuple(ids))
            if best is None or candidate>best:best=candidate
        if best is not None:targets=list(best[1])
    if not targets:return held,bag,"no modelled legal Tarot targets"
    old={c.id:c for c in config["deck"]}
    config["deck"]=transform(config["deck"],op,targets)
    glass_removed=sum(old[i].enchant=="ENCHANT_GLASS" for i in targets) if op["op"]=="destroy" else 0
    evolve(config,"glass_destroyed",glass_removed)
    mapping={c.id:c for c in config["deck"]}
    held=[mapping[c.id] for c in held if c.id in mapping]
    bag=[mapping[c.id] for c in bag if c.id in mapping]
    config["tarot_usage"]+=1;config["transform"]=None
    return held,bag,"Tarot applied to simulated held cards using native target policy"


def _deferred_tarot(config,held,bag,budget,target_cache=None):
    """Use purchased target Tarots sequentially through the existing C policy."""
    reasons=[]
    while config.get('transform'):
        held,bag,reason=_one_deferred_tarot(config,held,bag,budget,target_cache)
        if reason:reasons.append(reason)
        if config.get('transform'):break
        if config.get('transform_queue'):config['transform']=config['transform_queue'].pop(0)
    return held,bag,'; '.join(reasons) if reasons else None


def _growth_after_hand(config,state,decision):
    hand=decision["evaluation"]["hand"]
    for row in config["jokers"]:
        current=joker(row,config["deck"],config["raw"],fresh=row.get("_fresh",False))
        values=row.setdefault("_values",{})
        if current.effect=="JOCKER_HAND_GROWTH" and current.hand=="TWO_PAIR" and hand in ("Two Pair","Full House","Flush House"):
            values["mult"]=current.mult+current.amount
        if current.effect=="JOCKER_HAND_CHIP_GROWTH" and hand in ("Straight","Straight Flush","Royal Flush"):
            values["chips"]=current.chips+current.amount
        if current.effect=="JOCKER_WEE_CHIPS":
            count=decision["evaluation"].get("scored_rank_processings",{}).get("2",0)
            values["chips"]=current.chips+current.amount*count
    evolve(config,"hands")
    _prune(config)


def simulate(config,seed,targets,*,initial=None,budget=None):
    """One coupled card-draw scenario; C outcome ranges bound unresolved luck.

    Future native-policy targets use conservative accumulated points. Expected
    points/money are reported, never committed as realized game observations.
    """
    config=deepcopy(config);rng=random.Random(seed);rounds=[];played=Counter();steps=0
    alive_low=alive_high=True;utility=0;gamma=config["options"].get("gamma",1);first_order=None
    assumptions=[]
    for t,target in enumerate(targets):
        rng=random.Random(f"{seed}:{t}:events")
        kind=("Small","Big","Boss")[(max(0,("Small","Big","Boss").index(config["next_kind"]))+t)%3] if config["next_kind"] in ("Small","Big","Boss") else "unknown"
        _before_round(config,kind,rng)
        # Separate public synthetic draw randomness from effect events so
        # adding a Joker does not gratuitously change the paired card deals.
        draw_rng=random.Random(f"{seed}:{t}:cards")
        bag=list(config["deck"]);draw_rng.shuffle(bag)
        if initial is not None and t==0:
            ids=set(initial);front=[c for c in bag if c.id in ids];bag=[c for c in bag if c.id not in ids]
            held=front
        else:held=bag[:config["hand_size"]];bag=bag[config["hand_size"]:]
        held,bag,assumption=_deferred_tarot(config,held,bag,budget)
        if assumption:assumptions.append(assumption)
        hands=config["hands"];discards=config["discards"]
        if t>0:
            hands=config["analysis"].get("next_blind",{}).get("base_hands",hands)
            discards=config["analysis"].get("next_blind",{}).get("base_discards",discards)
        lo=hi=expected=0.0;used=0;discarded_cards=0;single_p=None;last_hand=None
        orders=set()
        while held and hands>0:
            state=_native(config,held,bag,hands,discards,target-lo)
            decision=_call(state,budget,allow_discard=config["options"].get("allow_discard",True))
            action=decision["action"];kind_action=action["type"];steps+=1
            if kind_action=="REORDER_JOKERS":
                ids=tuple(r["id"] for r in action["order"])
                if ids in orders:raise Unsupported("native Joker-order cycle")
                orders.add(ids);rows={r["id"]:r for r in config["jokers"]}
                config["jokers"]=[rows[i] for i in ids]
                if len(orders)>config["options"].get("max_reorders",8):raise Unsupported("Joker-order budget exceeded")
                continue
            ids={r["id"] for r in action.get("targets",[])}
            if not ids:raise Unsupported("no native played/discarded cards")
            if kind_action=="DISCARD_CARDS":
                if discards<=0:raise Unsupported("native discard without a charge")
                discards-=1;discarded_cards+=len(ids);evolve(config,"discarded_cards",len(ids));_prune(config)
            elif kind_action=="PLAY_CARDS":
                if first_order is None:first_order=[r["id"] for r in config["jokers"]]
                stats=decision["evaluation"];last_hand=stats["hand"]
                lo+=stats["minimum_score"];hi+=stats["maximum_score"];expected+=stats["expected_awarded_score"]
                single_p=stats["win_probability"] if config["hands"]==1 else None
                config["money"]+=stats.get("guaranteed_money",0)
                played[last_hand]+=1;used+=1;hands-=1
                _growth_after_hand(config,state,decision)
                factor=2**sum(joker(r,config["deck"],config["raw"],fresh=r.get("_fresh",False)).effect=="JOCKER_OOPS_ALL_6S" for r in config["jokers"])
                scored={state.cards_in_hand[i].id for i in stats["scored_card_slots"]}
                broken={c.id for c in held if c.id in scored and c.enchant=="ENCHANT_GLASS" and not c.debuffed and rng.random()<min(1,factor/4)}
                if broken:
                    config["deck"]=[c for c in config["deck"] if c.id not in broken]
                    evolve(config,"glass_destroyed",len(broken))
            else:raise Unsupported(f"unexpected scenario action {kind_action}")
            held=[c for c in held if c.id not in ids]
            n=min(len(bag),max(0,config["hand_size"]-len(held)))
            held+=bag[:n];bag=bag[n:]
            orders.clear()
            if lo>=target:break
        clear_low=float(lo>=target) if single_p is None else single_p
        clear_high=float(hi>=target) if single_p is None else single_p
        utility+=gamma**t*float(alive_low)*min(1,lo/target)
        rounds.append({"minimum_total":lo,"maximum_total":hi,"expected_total":expected,
                       "clear_low":clear_low,"clear_high":clear_high,"hands_used":used,"target":target,
                       "alive_before_low":float(alive_low),"alive_before_high":float(alive_high),"last_hand":last_hand,
                       'discarded_cards':discarded_cards})
        alive_low=alive_low and clear_low==1;alive_high=alive_high and clear_high>0
        rounds[-1]['unused_hand_income']=hands*config['economy'].get('dollars_per_unused_hand',1) if alive_low else 0
        # Rental/end-of-round effects happen before reward evaluation. Interest
        # uses the balance BEFORE rewards, unused-hand bonuses and Joker payouts.
        config["money"]-=config["economy"].get("rental_rate",3)*sum(bool(r.get("rental")) for r in config["jokers"])
        evolve(config,"rounds")
        factor=2**sum(joker(r,config["deck"],config["raw"],fresh=r.get("_fresh",False)).effect=="JOCKER_OOPS_ALL_6S" for r in config["jokers"])
        for row in config["jokers"]:
            hazard=RULES["hazards"].get(row.get("name"))
            if hazard and rng.random()<min(1,factor*hazard["probability"]):row["_expired"]=True
            if row.get("perishable") and not row.get("debuffed") and t+1>=row.get("perish_tally",5):
                config["hand_size"]-=hand_shift(row)
                shift_round_resources(config,row,-1)
                if row.get("name")=="Credit Card":config["cash_floor"]+=20
                row["debuffed"]=True
            profile=RULES["joker_profiles"].get(row.get("name"),{})
            if kind=="Boss" and profile.get("reset_boss"):row.setdefault("_values",{})[profile["reset_boss"]]=1
        _prune(config)
        if alive_low:
            reward=config["economy"].get("reward_by_kind",{}).get(kind,config["economy"].get("round_reward",0))
            income=sum(RULES["joker_profiles"].get(row.get("name"),{}).get("income_per_round",0)
                       for row in config["jokers"] if not row.get("debuffed"))
            paid_interest=interest(config["money"],config["economy"])
            config["money"]+=(reward+hands*config["economy"].get("dollars_per_unused_hand",1)
                              +discards*config["economy"].get("dollars_per_unused_discard",0)+income+paid_interest)
        # The game applies end-of-round Joker/rental effects before GAME_OVER,
        # then stops. Never award growth or charge rentals in imaginary rounds.
        if not alive_high:break
    resale=sum(joker(r,config["deck"],config["raw"],fresh=r.get("_fresh",False)).sell_value for r in config["jokers"] if not r.get("eternal"))
    return {"rounds":rounds,"utility":utility,"terminal_cash":config["money"],"terminal_wealth":config["money"]+resale,"played":dict(played),
            "steps":steps,"assumptions":sorted(set(assumptions)),"order":first_order or []}


class Evaluator:
    """Per-analysis cache keyed by complete relevant configuration content."""
    def __init__(self):self.cache={};self.calls=0;self.hits=0;self.budget=None

    def evaluate(self,config,*,formation=True):
        # Editable pack-hand metadata restricts target selection, which is
        # performed before this evaluator. It does not change the forecast of
        # an unchanged resulting deck. Retain every scoring/economic input.
        inputs={k:v for k,v in config.items() if k not in ('offers','version','prices_paid')}
        inputs['raw']={k:v for k,v in config['raw'].items() if k not in ('editable_hand_cards','editable_card_ids')}
        key=configuration_version({'formation':formation,'config':inputs})
        if key in self.cache:self.hits+=1;return deepcopy(self.cache[key])
        targets,source=horizon(config)
        if self.budget is None:self.budget=[0,config["options"].get("max_native_calls",20000)]
        samples=config["options"].get("samples",8);seed=config["options"].get("seed",0)
        if type(samples) is not int or not 1<=samples<=4096:raise ValueError("samples must be in 1..4096")
        exact=(len(targets)==1 and config["hands"]==1 and config["discards"]==0 and
               not config.get("transform") and not any(RULES["joker_profiles"].get(r.get("name"),{}).get("madness") for r in config["jokers"]) and
               comb(len(config["deck"]),min(config["hand_size"],len(config["deck"])))<=config["options"].get("exact_limit",128))
        initial=(list(combinations([c.id for c in config["deck"]],min(config["hand_size"],len(config["deck"])))) if exact else [None]*samples)
        runs=[simulate(config,seed+i*104729,targets,initial=ids,budget=self.budget) for i,ids in enumerate(initial)]
        self.calls+=len(runs)
        err=0 if exact else dkw_error(len(runs),config["options"].get("confidence_alpha",.05))
        immediate=[r["rounds"][0] for r in runs]
        probabilities=formation_probabilities(config["deck"],config["hand_size"],
            jokers=[joker(r,config["deck"],config["raw"],fresh=r.get("_fresh",False)) for r in config["jokers"]],
            samples=config["options"].get("formation_samples",32),seed=seed,exact_limit=config["options"].get("exact_limit",128)) if formation else None
        lower=mean(r["clear_low"] for r in immediate);upper=mean(r["clear_high"] for r in immediate)
        points=[r["expected_total"] for r in immediate]
        results={"mean_round_score":mean(points),"median_round_score":median(points),
                 "mean_score_per_played_hand":mean(r["expected_total"]/max(1,r["hands_used"]) for r in immediate),
                 "minimum_modelled_round_score":min(r["minimum_total"] for r in immediate),
                 "maximum_modelled_round_score":max(r["maximum_total"] for r in immediate),
                 "clearance_margin":mean(r["minimum_total"] for r in immediate)/targets[0]-1,
                 "clear_probability_interval":[max(0,lower-err),min(1,upper+err)],
                 "model_clear_probability_interval":[lower,upper],"discounted_clearance_utility":mean(r["utility"] for r in runs),
                 "terminal_cash":mean(r["terminal_cash"] for r in runs),
                 "terminal_liquidation_wealth":mean(r["terminal_wealth"] for r in runs),
                 "expected_unused_hand_income":mean(sum(t['unused_hand_income'] for t in r['rounds']) for r in runs),
                 "expected_hands_used_next_blind":mean(r['rounds'][0]['hands_used'] for r in runs),
                 "expected_discarded_cards_next_blind":mean(r['rounds'][0]['discarded_cards'] for r in runs),
                 "cash_after_purchase":config["money"],"next_interest":interest(config["money"],config["economy"]),
                 "hand_formation":probabilities,"played_hand_frequency":dict(sum((Counter(r["played"]) for r in runs),Counter())),
                 "horizon_targets":targets,"horizon_source":source,"samples":len(runs),"exact":exact,
                 "sampling_cdf_error":err,"scenario_seed":seed,"simulation_steps":sum(r["steps"] for r in runs),
                 "assumptions":sorted({a for r in runs for a in r["assumptions"]}),
                 "scope":"conditional public-deck/native-policy model; ranges bound native luck, not unknown bosses",
                 "representative_joker_order":runs[0]["order"]}
        self.cache[key]=deepcopy(results);return results
