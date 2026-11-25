"""Bounded surplus reinvestment; native scoring, public shop pools only."""
from copy import deepcopy
from math import isfinite

import derrisor as d
from .model import CONSUMABLES, HANDS, JOKERS, RULES, Unsupported, candidate
from .probability import item_distribution


def reserve(config):
    """Keep the observed balance needed for maximum interest, in dollars."""
    economy = config["economy"]
    return max(0, economy.get("interest_cap", 25)) if not economy.get("no_interest") else 0


def remaining_shops(config):
    kind = config["next_kind"]
    if kind not in ("Small", "Big", "Boss"):
        return None
    return max(1, 3 * (config["options"].get("final_ante", 8) - config["ante"])
               + 3 - ("Small", "Big", "Boss").index(kind))


def reinvestment_gain(config, projection, baseline):
    enabled = config["options"].get("reinvest_surplus", RULES["shop_policy"]["reinvest_surplus"])
    if (not enabled or remaining_shops(config) in (None, 1)
            or config["money"] < reserve(config)):
        return 0
    return max(0, projection["mean_round_score"] - baseline["mean_round_score"])


def planet_search(config, evaluator, baseline):
    """One reroll proposal; new offers are always reobserved before buying.

    This is a declared exploration policy, not an optimal stopping theorem.
    Only Planet benefits are valued. Other outcomes retain the paid baseline.
    No unseen Joker price, edition, sticker or resource benefit is assumed.
    """
    options = config["options"]
    cost = config["analysis"].get("reroll_cost")
    result = {"recommended": False, "coverage": "Planet search only; other offers unvalued",
              "scope": "conditional ordinary shop generation; changing pools/tags limit estimates"}
    if not options.get("reinvest_surplus", RULES["shop_policy"]["reinvest_surplus"]):
        return {**result, "reason": "surplus reinvestment disabled"}
    if options.get("rerolls_used", 0) >= options.get("max_rerolls_per_shop", RULES["shop_policy"]["max_rerolls_per_shop"]):
        return {**result, "reason": "shop reroll limit reached"}
    shops = remaining_shops(config)
    if shops is None or type(cost) is not int or cost < 0:
        return {**result, "reason": "missing public reroll cost or remaining progression"}
    surplus = max(0, config["money"] - reserve(config))
    budget = max(0, surplus / shops - options.get("reroll_spent", 0))
    result.update(cost=cost, reserve=reserve(config), surplus=surplus,
                  remaining_shop_opportunities=shops, budget_remaining=budget)
    if cost > budget or config["money"] - cost < reserve(config):
        return {**result, "reason": "reroll exceeds allocated surplus"}
    if config["economy"].get("inflation"):
        return {**result, "reason": "inflation prices are not modelled"}
    generation = deepcopy(config["raw"].get("generation", config["analysis"].get("generation", {})))
    if not isinstance(generation.get("eligible"), dict):
        return {**result, "reason": "eligible generation pool is unavailable"}
    # Reroll removes the old shop_jokers first. Restore those names to the
    # denominator, without assuming that the old displayed set stays excluded.
    for row in config["offers"]:
        if row.get("shop_area") == "jokers" or "offers" in config["raw"]:
            kind = row.get("kind")
            if kind in generation["eligible"]:
                pool = generation["eligible"][kind]
                if row["name"] not in pool:
                    pool.append(row["name"])
    catalog = {**JOKERS, **CONSUMABLES}
    for name, hand in (("Eris", "FLUSH_FIVE"), ("Ceres", "FLUSH_HOUSE"), ("Planet X", "FIVE_OF_A_KIND")):
        if name in catalog:
            catalog[name] = dict(catalog[name], secret_hand=hand)
    distribution = item_distribution(catalog, generation,
        owned=[r.get("name") for r in config["jokers"] + config["raw"].get("consumables", [])],
        showman=any(r.get("name") == "Showman" and not r.get("debuffed") for r in config["jokers"]),
        played_hands=[HANDS.get(h, h) for h in config["analysis"].get("played_hand_types", [])])
    paid = deepcopy(config)
    paid["money"] -= cost
    try:
        paid_projection = evaluator.evaluate(paid)
    except (Unsupported, d.Error, ValueError) as error:
        return {**result, "reason": str(error)}
    useful = []
    expected = {key: paid_projection[key] for key in
                ("mean_round_score", "discounted_clearance_utility")}
    expected_clear = paid_projection["clear_probability_interval"][0]
    for name, probability in sorted(distribution.get("individual", {}).items()):
        spec = CONSUMABLES.get(name, {}).get("pairplay", {}).get("item", {})
        if probability <= 0 or spec.get("effect") != "ITEM_PLANET":
            continue
        offer = {"id": "search:" + name, "name": name, "kind": "Planet",
                 "cost": RULES["shop_policy"]["planet_base_cost"]}
        try:
            changed = candidate(paid, offer)
            if changed["money"] < reserve(config):
                continue
            prediction = evaluator.evaluate(changed)
        except (Unsupported, d.Error, ValueError):
            continue
        gain = prediction["mean_round_score"] - paid_projection["mean_round_score"]
        if (gain <= 1e-9 or prediction["clear_probability_interval"][0] < expected_clear
                or prediction["discounted_clearance_utility"] < paid_projection["discounted_clearance_utility"]):
            continue
        useful.append({"name": name, "probability_per_slot": probability,
                       "delta_score_after_purchase": gain})
        for key in expected:
            expected[key] += probability * (prediction[key] - paid_projection[key])
    result.update(targets=useful, probability_useful_first_slot=sum(r["probability_per_slot"] for r in useful),
                  projected_first_slot_score=expected["mean_round_score"],
                  probability_scope="first slot only; no independent-slot or run-win assumption")
    # Money-sensitive Joker losses from paying the reroll and the Planet are
    # already present in native projections. Do not exchange dollars for Chips.
    result["recommended"] = bool(useful and expected_clear >= baseline["clear_probability_interval"][0]
        and expected["discounted_clearance_utility"] >= baseline["discounted_clearance_utility"]
        and isfinite(expected["mean_round_score"])
        and expected["mean_round_score"] > baseline["mean_round_score"] + 1e-9)
    result["reason"] = "bounded surplus exploration" if result["recommended"] else "no supported net benefit"
    return result
