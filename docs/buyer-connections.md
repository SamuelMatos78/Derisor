# Buyer: connections, probabilities and Skips

The active model is [graph-v3](buyer-graph.md). The connections-v2 formulas below remain the comparison reference.

The default is now `connections-v2`. The previous Buyer was frozen in `legacy/Buyer/2026-10-28-joint-market-v1`, including source, JSON, tests and fingerprints. The original `Buyer/results/d0000000-d0000019` series is preserved. Strategic C algorithms and `derrisor.py` remain unchanged. Only `derrisor_api.c/.h` gain optional numeric-array queries for current-action classification/scoring. These call the existing C functions and execute no actions. ABI 1 and existing scalar queries remain compatible.

## Evaluation, priority and suppression

`Buyer/connections.py` links items, hand patterns and public resources: Baron/Mime/Kings, Blueprint/neighbors, Constellation/Planets, Hologram/added cards, Chips/Mult and declared relationships. Connections schedule native evaluations and observed pairs. They do not add arbitrary score bonuses.

`Buyer/response.py` scores synthetic current public-deck deals in C and reuses equivalent native inputs. Cash remains relevant for money-dependent effects. An added card is integrated with inclusion probability `h/(N+1)`, using conditional deals with and without it. Paid offer layouts reuse these responses rather than repeatedly simulating complete blind trajectories.

Final priority is lexicographic: conditional survival, blind utility, score per hand growth while progression remains, wealth and cash. No arbitrary Chips/dollars conversion is introduced. All observed upper slots, shared purchasing money and actual voucher-modified rates are used. Rerolls retain packs and vouchers.

Suppression reuses equivalent native inputs and current deals. Native classification groups selections sharing type, scored cards, played-card count and retained special-card inputs, restricted to an audited set of effects. Held-card and unrepresented pattern dependencies keep all selections. `buyer.selection_suppression=false` disables this grouping; `buyer.batch_transport=false` uses the earlier scalar transport. A per-type Pareto frontier is shared only in the deterministic constant Chips/Mult family, excluding card effects that add Mult or introduce luck. Chips, Mult and guaranteed-money coordinates retain monotonicity in this family. Held, rank, suit, copy and other dependencies score **all current selections**. An ablation exposed Raised Fist underestimation in the preliminary three-actions-per-type version; that reduction was removed. Controls can set `buyer.response_portfolio=false`, `buyer.response_cache=false` or `buyer.connection_priority=false`. No mathematical novelty or changes to the independent HS project are claimed.

The fast path scores current deals/actions in C and validates current IDs, prices and advertised API permissions before execution. Optional `buyer.verify_native=true` checks up to three finalists with the earlier multi-hand/discard estimator. It defaults to false because it reintroduces trajectory cost; it does not prove global optimality or validate an unseen reroll. Revealed pack choices are evaluated after opening, with actual visible targets and limits. Scoring contexts retain remaining deck size (`N-h`) and available discards for Blue Joker, Banner and Mystic Summit.

## Favorable encounters

Reports separate integrated purchase probability from `favorable_encounter`: the analytic chance of at least one classified favorable affordable singleton, without selling. Unclassified probability mass remains explicit. This is not run-win probability; combinations can be useful even when neither singleton is useful alone.

Uniform name pools without replacement use elementary symmetric means of item miss probabilities, combined with fixed category/rarity rates. The IID `1-(1-p)^n` formula is not applied to dependent draws. Showman permits the replacement formula when its assumptions hold. Small pools with fallbacks and unmodelled variants retain conditional offer integration instead of a false exact claim.

Round clearance convolves an empirical distribution of current-deal scores. **Successive hands are approximated as IID**; no successor deck states are expanded. Discards, moment-based growth/decay and unrepresented boss restrictions remain structural approximation errors. Optional native finalist validation uses the earlier trajectory policy. Sampling intervals do not bound these structural errors; dependent weighted strata use conservative uncertainty.

## Unused-hand income

Vanilla pays `$1 × unused hands`, subject to observed modifiers in `shop_analysis.economy.dollars_per_unused_hand`. Both evaluators expose `expected_unused_hand_income`; the earlier evaluator already included it in terminal cash. The response model also reports expected used/unused hands. Bonuses are projected only on winning outcomes and never become current purchase funds. The C play policy was not changed.

## Skips

Buying/selling Troubadour and Merry Andy updates hand size and future hand/discard resources from `human_data/buyer/rules.json`. A fresh Throwback uses the observed public Skip count instead of assuming zero; owned Throwback retains its observed xMult.

`Buyer/skips.py` compares playing and receiving its shop with skipping and having to clear the next blind before shopping. Lua publishes `skip_context` only from visible blind-menu boxes and tags. It creates no tags, reads no RNG and exports no undisplayed future bosses.

Plans may consider one or two visible optional blinds, but execute one advertised legal Skip and re-evaluate. Boss Skip is never invented. Confirmation requires a changed offered blind or entry into the reward pack; a revision change alone is insufficient.

The model accounts for lost rewards, unused-hand income, declared growth, reaching the next shop and the upper-row shop opportunity. Two lost shops are approximated by pooled rows with shared money and advance access: an optimistic PLAY approximation. Unknown future packs/vouchers are omitted. Between-blind growth uses approximate moments/integer counters, not guaranteed observations.

Economy, Skip, Handy, Garbage, Investment, Orbital, Juggle, Double and five free-pack types have models. Investment is credited only after a projected boss victory. Extra duplicated free packs are explicitly uncredited. Shop creation/modification tags, Top-up and unknown rewards remain unpriced; the agent selects the blind normally if it cannot justify Skip. Audited constants live in `human_data/buyer/skips.json`, overridden by visible dynamic fields.

Supported boss projections cover The Club/Goad/Window/Head/Plant/Psychic/Manacle/Needle/Water/Wall and Violet Vessel. Other boss rules do not receive invented favorable forecasts; ordinary native play remains available.

## Running and controls

Save and reopen Balatro to load the updated Lua observation, then run:

```sh
python -u -m pairplay --live --auto-buy
```

Use `--no-skips` for a Skip ablation and `--buyer-model legacy` for the earlier trajectory estimator. Start the revised seed series in its own directory:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-connections-v2
```

The manifest records model, Skip policy, fingerprints and parameters. Old results cannot resume under changed code as if they were the same experiment. Logs distinguish decisions, projections and real outcomes. Offline speed improvements do not establish better purchases or higher win rate.
