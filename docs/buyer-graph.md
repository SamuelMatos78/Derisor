# Buyer: compiled graph, ante and scoring order

The default model is `graph-v3`. The observed connections-v2 Buyer/Skip, source, public data, bridge and native library are archived under `legacy/Buyer/2026-10-28-connections-v2`. Existing benchmark results remain untouched; use a new output directory for this model.

`python -m Buyer.build_graph` compiles 202 item nodes, 4,026 directed dependencies, ante target tables, declared event formulas and 19,437 multinomial count monomials from the public dataset. It generates `human_data/buyer/generated/graph.json` and `rounds.h`. `make` builds `.build/libbuyergraph.so`; source fingerprints and a matching library ID reject stale artifacts.

Runtime substitutes observed inputs and native score distributions. Static connections prioritize candidates; current native scoring and the existing final lexicographic objective determine value. Growth uses observed counters plus declared increments times expected activations. Ante coverage is native expected points times available hands divided by the target. No fixed early/late strength tiers or arbitrary synergy bonuses are introduced. Projection still uses the bounded configurable horizon.

For at most ten score bins and six hands, the compiled graph evaluates the **existing IID model** exactly through multinomial counts: `P(S_k ≥ T) = Σ k!/∏n_i! × ∏p_i^n_i`, for successful count vectors. Nonnegative scores imply expected unused hands `Σ(k=1..H−1)P(S_k ≥ T)` and expected used hands `H − unused`. Larger dimensions retain the prior empirical convolution, explicitly counted. No probability mass is discarded. Real successive hands, deck depletion, discards and within-blind growth are not thereby independent; these remain structural approximation errors. Native C scoring still depends on the actual public cards, so complex shops can remain expensive.

Skip uses visible rewards, the forgone shop, income and the same compiled current-score aggregation. `compiled-visible-reward-and-lost-shop-v2` replaces the prior forgone-blind discard trajectory estimate with this IID aggregation. `connections-v2` retains that estimator as a control. Unknown tags do not justify a Skip, and no Boss Skip is invented. See [supported tags and opportunity-cost limits](buyer-connections.md#skips).

The C classifier already recognizes straights without rank ordering. Current-action selection now optimizes scoring order for the same physical cards. Affine deterministic card operations use adjacent-exchange dominance; first-card roles are compared separately. Photograph/Four Fingers and other excluded cases retain relevant current-card permutations. Scoring formulas and lexicographic priorities are preserved. The Lua bridge applies the target order to the played cards' existing positions before the native position-sorting callback, keeping held-card positions fixed. Existing ordered evaluation endpoints retain their semantics; new optional `drs_evaluate_best`/`drs_evaluate_best_many` expose native order optimization.

The D0000000 failure came from premature purchase confirmation: Throwback was attached before its queued $6 debit. The executor now awaits both ownership and the expected wallet; sales also await their credit. Public recorded revisions 127/128 are retained in `tests/fixtures/purchase-delayed-debit.json`.

Build and run from the root:

```sh
make buyer-graph all
python -u -m pairplay --live --auto-buy --record Buyer/results/graph-debug/events.jsonl
```

Save/reopen Balatro to load the new Lua; the API process must load the new native library. Controls: `--buyer-model connections-v2`, `--buyer-model legacy`, `--no-skips`. For a fresh Red Deck D0000000…D0000019 series from the main menu:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-graph-v3
```

`make check-all` includes exhaustive current-card order controls, independently weighted IID paths, former convolution comparisons and the recorded purchase timing regression. New benchmark fingerprints include the graph, its native library and probability source. Faster offline evaluation does not establish better purchases or increased win rate.
