"""Finite-deck probabilities and source-specific item generation models."""
from collections import Counter
from dataclasses import replace
from itertools import combinations
from math import comb, exp, log, sqrt
import random

import derrisor as d


def hypergeometric(population, successes, draws, hits):
    """P(X=hits), sampling draws cards without replacement from population."""
    if any(type(x) is not int for x in (population, successes, draws, hits)):
        raise ValueError("hypergeometric arguments must be integers")
    if not 0 <= successes <= population or not 0 <= draws <= population:
        raise ValueError("invalid population or draw size")
    if hits < 0 or hits > successes or draws-hits < 0 or draws-hits > population-successes:
        return 0.0
    return comb(successes,hits)*comb(population-successes,draws-hits)/comb(population,draws)


def encounter_probability(probabilities, opportunities=None):
    """P(at least one encounter); exact only for stated independent draws."""
    ps = [probabilities]*opportunities if isinstance(probabilities,(int,float)) else list(probabilities)
    if any(not 0 <= p <= 1 for p in ps):
        raise ValueError("probabilities must lie in [0,1]")
    miss=1.0
    for p in ps:miss *= 1-p
    return 1-miss


def dkw_error(samples, alpha=.05):
    """Uniform empirical-CDF error at confidence 1-alpha for IID trials."""
    if samples <= 0 or not 0 < alpha < 1:raise ValueError("invalid confidence inputs")
    return min(1.0,sqrt(log(2/alpha)/(2*samples)))


def formation_probabilities(deck, hand_size=8, *, jokers=(), held=(), draws=None,
                            samples=128, seed=0, exact_limit=4096):
    """Probability each exact type is selectable, using C classification.

    deck is ONLY the available draw pool; held cards are separate. Different
    events overlap, so probabilities need not sum to one. Wild/Stone/rules and
    duplicated ranks are classified by the existing native engine.
    """
    deck=list(deck);held=list(held)
    if type(samples) is not int or samples<1:raise ValueError("samples must be positive")
    n=min(len(deck),max(0,hand_size-len(held)) if draws is None else draws)
    if n < 0 or len(held)+n > 16:raise ValueError("invalid formation draw size")
    total=comb(len(deck),n)
    exact=total <= exact_limit
    rng=random.Random(seed)
    deals=(combinations(range(len(deck)),n) if exact else
           (rng.sample(range(len(deck)),n) for _ in range(samples)))
    counts=Counter();trials=0
    for indices in deals:
        cards=held+[deck[i] for i in indices]
        if not cards:continue
        cards=[replace(c,id=f"formation-{i}") for i,c in enumerate(cards)]
        state=d.GameState(0,cards,jockers=list(jokers))
        types={"STRAIGHT_FLUSH" if h=="ROYAL_FLUSH" else h for h in d.available_hand_types(state)}
        counts.update(types);trials+=1
    return {"probabilities":{h:n/trials for h,n in sorted(counts.items())} if trials else {},
            "samples":trials,"exact":exact,"cdf_error":0 if exact else dkw_error(trials),
            "scope":"selectable_type_after_stated_draw; no discards or survival implied",
            "method":"exhaustive_combinations" if exact else "fixed_seed_iid_draws","seed":seed}


def item_distribution(catalog, generation, *, mechanism="shop", owned=(), displayed=(),
                      showman=False, played_hands=()):
    """Per-slot generation mass, conditioned on explicitly observed pools.

    No future seed, RNG state, or preselected offer is consulted. Missing
    eligibility leaves individual probabilities unknown rather than assuming
    every card is unlocked. Merchant/Tycoon effects must be in actual weights.
    """
    if mechanism not in ("shop","tarot_pack","planet_pack","joker_pack","spectral_pack","tarot_effect","planet_effect","spectral_effect"):
        return {"status":"unsupported_mechanism","mechanism":mechanism}
    rates=dict(generation.get("weights",{}))
    if mechanism=="shop" and not rates:
        return {"status":"missing_shop_weights","individual":{},"assumption":None}
    if mechanism!="shop":
        category={"tarot_pack":"Tarot","planet_pack":"Planet","joker_pack":"Joker","spectral_pack":"Spectral",
                  "tarot_effect":"Tarot","planet_effect":"Planet","spectral_effect":"Spectral"}[mechanism]
        rates={category:1}
    if any(type(v) not in (int,float) or v<0 for v in rates.values()):raise ValueError("invalid generation weights")
    total=sum(rates.values())
    if total<=0:return {"status":"empty_generation","individual":{}}
    categories={k:v/total for k,v in rates.items()}
    rarity=dict(generation.get("rarity_probabilities",{"common":.7,"uncommon":.25,"rare":.05,"legendary":0}))
    if generation.get("forced_rarity"):
        rarity={key:float(key==generation["forced_rarity"]) for key in rarity}
    if any(v<0 for v in rarity.values()) or abs(sum(rarity.values())-1)>1e-10:
        raise ValueError("rarity probabilities must sum to one")
    pools=generation.get("eligible")
    report={"status":"complete" if isinstance(pools,dict) else "individual_pool_unknown",
            "category":categories,"joker_rarity":{r:categories.get("Joker",0)*p for r,p in rarity.items()},
            "individual":{},"mechanism":mechanism,"pool_sizes":{}}
    if not isinstance(pools,dict):return report
    exclusions=set() if showman else set(owned)|set(displayed)
    for category,p_cat in categories.items():
        names=list(dict.fromkeys(pools.get(category,[])))
        eligible=[]
        for name in names:
            row=catalog.get(name)
            if row is None or name in exclusions:continue
            secret=row.get("secret_hand") or {"Five of a Kind":"FIVE_OF_A_KIND","Flush House":"FLUSH_HOUSE","Flush Five":"FLUSH_FIVE"}.get(row.get("poker_hand"))
            if secret and secret not in played_hands:continue
            eligible.append(name)
        if category=="Joker":
            for rare,p_rare in rarity.items():
                group=[name for name in eligible if catalog[name].get("rarity")==rare]
                report["pool_sizes"][rare]=len(group)
                for name in group:report["individual"][name]=p_cat*p_rare/len(group)
                if p_cat*p_rare and not group:
                    fallback=generation.get("fallbacks",{}).get("Joker")
                    if fallback:report["individual"][fallback]=report["individual"].get(fallback,0)+p_cat*p_rare
                    else:report["status"]="empty_rarity_pool_without_fallback"
        elif category=='Playing Card':
            report['pool_sizes'][category]=52
            report['playing_cards']={'probability_per_slot':p_cat,
                'fronts':'uniform vanilla 52-card fronts',
                'modifiers':'owned Illusion; see public market generation model'}
        else:
            report["pool_sizes"][category]=len(eligible)
            for name in eligible:report["individual"][name]=p_cat/len(eligible)
            if p_cat and not eligible:
                fallback=generation.get("fallbacks",{}).get(category)
                if fallback:report["individual"][fallback]=report["individual"].get(fallback,0)+p_cat
                else:
                    report["status"]="unresolved_category_pool"
                    report.setdefault("unresolved_category_mass",{})[category]=p_cat
    if mechanism in ("planet_pack","tarot_pack","spectral_pack"):
        allowed=generation.get("special_allowed")
        if isinstance(allowed,dict):
            soul=.003 if mechanism in ("tarot_pack","spectral_pack") and allowed.get("The Soul") else 0
            hole=.003 if mechanism in ("planet_pack","spectral_pack") and allowed.get("Black Hole") else 0
            report["special_replacements"]={"The Soul":soul*(1-hole),"Black Hole":hole}
            report["special_replacement_probability"]=soul+hole-soul*hole
            report["unconditional_individual"]={name:p*(1-soul)*(1-hole) for name,p in report["individual"].items()}
            report["unconditional_individual"].update(report["special_replacements"])
        else:report["special_replacement_probability"]=None
        report["status"]="conditional_non_special_pool"
    if mechanism=="planet_pack" and generation.get("telescope_hand"):
        report["guaranteed_first_hand"]=generation["telescope_hand"]
        report["status"]="telescope_first_card_plus_random_remaining"
    return report


def waiting_cost(probability, opportunities, reroll_cost=0, *, independent=True, slots_per_reroll=1):
    """Encounter over m rerolls of q slots and their ordinary $1 cost ramp."""
    if opportunities<0 or reroll_cost<0:raise ValueError("negative opportunities or cost")
    if type(slots_per_reroll) is not int or slots_per_reroll<1:raise ValueError("invalid reroll slot count")
    return {"encounter_probability":encounter_probability(probability,opportunities*slots_per_reroll),
            "rerolls":opportunities,"draw_slots":opportunities*slots_per_reroll,
            "reroll_cost":opportunities*reroll_cost+opportunities*(opportunities-1)/2,
            "assumption":"constant independent eligible pool" if independent else "approximation: changing pools",
            "survival_probability":None}
