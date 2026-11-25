# Buyer: marginal shop analysis

Default: **graph-v3**. See [compiled graph, current-card order, controls and limits](../docs/buyer-graph.md). [Exact acceleration with unchanged decisions](../docs/buyer-fast-graph.md). The observed Buyer/Skip is archived under `legacy/Buyer/2026-10-28-connections-v2`. Build with `make buyer-graph all`; reload the API and reopen Balatro before testing the new scoring order.

[Window / Leaf fixes and recorded regressions](../docs/window-leaf.md) preserve the Buyer graph and add terminal debuff redraws plus native in-blind Joker sales.


[Visual purchase and Skip graph X-ray](../human_data/buyer/GRAPH-EDITOR.md) · start with `make graph-editor`.
[Português](README.pt-BR.md) · [Mathematics](../docs/buyer-math.md) · [Audit/coverage](../docs/buyer-audit.pt-BR.md)

`make_buylist(state)` now returns ranked **legal purchase plans plus SAVE**, with absolute/relative score gains, substitutions, cost, uncertainty and projected resources. `analyze_shop(state)` also returns the baseline, Pareto frontier, exclusions, generation probabilities, performance history and budgets. The previous function was an unfinished keyword scan with no return; there was no existing list-output schema to replace.

All scoring, poker classification, card order, Joker copies and immediate play/discard choices use the existing C engine. The Buyer orchestrates bounded hypothetical public-deck deals; it does not replace the blind strategy or place orders. In particular, a ×3 factor has no fixed category bonus. Its marginal value is measured in the current configuration.

## Run

From the Derisor root, Python 3.10+ and the standard library are sufficient:

```sh
make
python3 -m Buyer --state tests/fixtures/buyer-shop.json
python3 -m Buyer --endpoint http://127.0.0.1:8765
python3 -m pairplay --live --stop-at-shop --shop-advice
```

The first command is reproducible offline. The second reads one snapshot without dispatching actions. `--shop-advice` prints advice if the orchestrator observes a ready SHOP. `--stop-at-shop` still stops at ROUND_EVAL; collect the payout manually and run again in the shop. Purchases, cashing out and transitions remain manual. For automatic execution of its plans and blind play in one process, use `venv/bin/python -u -m pairplay --live --auto-buy` with a connected Bridge and an already-started run. See [Pairplay](../pairplay/README.md#automatic-shopping-and-play) for supported actions and transaction limits.

The game-side `derisor-bridge/bridge.lua` must be updated and loaded by restarting Balatro to publish `state.shop_analysis`. Old snapshots without the full public deck produce `insufficient_state` with a SAVE result. No missing card identities, prices, growth counters or future bosses are guessed. HTTP connection failures remain explicit errors.

## Contracts and boundaries

Input is either the existing `{schema_version, state, ...}` Bridge envelope or an explicit state object. Required facts are `money`, `jokers`, full run `full_deck` (or `shop_analysis.full_deck`), observed `offers`/`shop` and a next target. Options live under `buyer`. See the complete synthetic example fixture. Owned/current Joker accumulators are loaded through existing `pairplay.api_fields` and explicit Buyer profiles. Shop prices and sale values are actual observed dollars.

The updated Lua extractor publishes an unordered multiset of **all owned playing cards**, including enhancements, editions, seals and permanent Chips, separately from the available draw multiset. It exports no instance IDs, draw order, RNG, internal seed, save state, or future boss identity. The available multiset is withheld when a held card is face down, preventing subtraction from revealing its identity. Buyer next-round deals are newly generated public-composition scenarios, never the real next draw.

`formation_probabilities(available, held=..., draws=...)` also supports a current held-hand analysis. It never confuses the full run deck with the remaining pool. `compare_deck_transform(state, operation, targets)` requires `editable_card_ids`; in a shop, targeted Tarot purchases instead use a declared native policy on simulated future held cards. They do not assume arbitrary deck-wide targeting.

Each plan contains ordered `items`, `sell_ids`, `net_cost`, `delta_score`, `score_gain_ratio`, `delta_hand_probability`, `prediction` and `dominated`. This is advice against this snapshot, not an executable authorization: reread IDs/prices/legal API actions before a future purchase executor. The opt-in pairplay executor validates the current API revision and legal actions; rerolls and pack purchases use the joint market model. Blind selection uses the separate visible-reward Skip evaluator described below.

## Components

| File | Responsibility |
| --- | --- |
| `purchase.py` | Stable entry point, candidate bounds, Pareto/lexicographic selection, report |
| `model.py` | Validation, observed Joker fields, legal copies of configurations, typed deck edits/events |
| `evaluate.py` | Coupled seeded draws; existing C decisions; horizon and economy scenarios |
| `probability.py` | Hypergeometric/encounter probabilities; exact or sampled formation; source-specific generation |
| `history.py` | Actual per-hand score deltas, persistent configuration windows, median/MAD |
| `human_data/buyer/*.json` | Verified constants, queryable synergy relationships, all-150-Joker coverage |

The native additions are a read-only `drs_available_hand_types` query and additive scoring metadata (guaranteed money, scored rank processings and scored slots). They reuse existing classification and computed score data; no comparison priorities or scoring formula were changed. The Bridge fallback only marshals newly supported observed Joker values to those same C fields.

## Budgets and limitations

Legacy trajectory defaults: 8 scenario trials, 32 formation trials, at most 4 rounds through final Ante 8, 32 offers, 8 ordered two-item attempts, 20,000 native decision calls and 8 successive native reorders. Set `buyer.samples`, `formation_samples`, `max_rounds`, `final_ante`, `max_offers`, `max_pairs`, `max_native_calls`, `max_reorders`, `exact_limit` (128), `seed` (0), `gamma` (1), `confidence_alpha` (.05). `future_targets` accepts explicit positive score scenarios. Larger budgets improve sampling resolution at a real runtime cost. Exhaustion, omissions and unsupported items are reported.

The seed is a **local synthetic sampling seed**, unrelated to the game's seed. Intervals describe conditional model sampling error, not a calibrated run-win probability. Future boss rules, unmodelled growth and future shop purchases are not simulated. Effects lacking an accurate phase model are excluded, including Bloodstone, Vampire, Lucky Cat and Obelisk. See the exhaustive coverage file for the other unsupported entries and partial current-only mappings.

## Validate

```sh
make check-all
make sanitize
python3 -m unittest -v tests.test_buyer
python3 -m Buyer.benchmark --output /tmp/buyer-benchmark.json
# From derisor-bridge, against the intended engine root:
DERRISOR_ROOT="/path/to/Derisor" python3 -m unittest discover -s tests -v
```

The recorded benchmark separates time/RSS/reproducibility from mathematical controls; it does not establish improved live win rates. `Buyer/skips.py` now compares visible Skip rewards with lost shops and blind income. The shop report alone remains advice, while pairplay executes a legal Skip after a separate blind-menu evaluation. See [connections-v2](../docs/buyer-connections.md) for supported tags and approximation limits.

## Rerolls and packs

Buyer evaluates the whole renewed row, shared-budget joint purchases and available booster packs. There is no mandatory interest reserve or default two-reroll cap. Actual rates include owned vouchers. Packs are paid once and respect pick counts; rerolls replace only the upper row.

[Model, assumptions, costs and limitations](../docs/buyer-market.md).

[Contextual graph, redraws and limits](../docs/context-graph.md) · `python3 -m tests.context_graph_benchmark`
