# Buyer: joint rerolls and booster packs

The active model is [graph-v3](buyer-graph.md). The connections-v2 formulas below remain the comparison reference.

The active response model and its approximations are documented in [connections-v2](buyer-connections.md). Use `--buyer-model legacy` for the former trajectory estimator.

A reroll pays to reveal the whole upper row. There is no compulsory interest reserve, remaining-shop cash allocation or default two-reroll cap. Observed prices, shared cash/credit, capacity and future interest are evaluated in the resulting configurations. `max_rerolls_per_shop` applies only when explicitly supplied by the user.

## Joint offers and value

For public information I and q observed slots, `P(x | I) = product_j P(x_j | x_1,...,x_(j-1), I)`. Generation excludes duplicates, except verified Showman/fallback rules. API rates already include owned vouchers and are never multiplied again. Magic Trick/Illusion playing cards, eligible Tarots, Jokers, Planets and Spectrals enter the joint layout.

`F_R(s) = sum_x P(x | I) * F(π(x), pay_reroll(s))`. The policy π chooses legal transactions **after** revelation, with shared money, slots and replacement sales. The same joint planner evaluates the already visible row, preventing an unfair comparison of multiple future purchases with just one current purchase.

F retains the existing lexicographic objective: immediate clearance, horizon utility, points-per-hand growth while progression remains, terminal wealth and terminal cash. Dollars are not converted into poker points. A strategic improvement may spend money: expected gross spend, sale income, net spend, next interest and terminal cash remain separate. The legacy `surplus_reinvestment_gain` field no longer requires cash above the interest cap. These are conditional forecasts, not guarantees of profit or run victory.

One paid revelation and its supported purchases are forecast. Existing vouchers/packs are retained rather than regenerated. Supported fixed vouchers/consumables remain options; additional paid pack revelations are reconsidered from the next real snapshot. This is not an optimal policy for every future shop sequence. The C scorer/search/priorities are preserved.

## Packs

`F_pack(s) = sum_x P_pack(x | I) * F(π_m(x), pay_pack(s))`. Public metadata gives n visible candidates and at most m picks. Pack cost is paid once; picks are not separate purchases. Revealed decisions use visible cards and remaining choices. Immediate pack consumables do not require inventory storage slots.

All 32 vanilla prototypes are in `human_data/buyer/market.json`. Buffoon uses Joker rarity/edition/sticker pools; Celestial uses Planets and Telescope's first slot; Arcana uses Tarots and owned Omen Globe's mixture; Spectral uses its own ordinary/special pool; Standard has its own front/enhancement/edition/seal generation. No unopened contents or game RNG are inspected.

Prospective Arcana/Spectral target hands are synthetic public-composition draws. After opening, only actual visible hand cards are targets. Supported target choices reuse C; purchased target Tarots can be applied sequentially in simulations. The API applies target IDs before native legality checks and restores prior selection on rejection.

## Statistical and implementation limits

Small layout spaces are enumerated. Others use IID synthetic joint layouts, independent of the game RNG. Computation defaults are 32 offer samples, 512 enumeration nodes and 80,000 native calls; these are calculation limits, not financial rules. Exhaustion is reported unavailable without a partial-optimum claim.

The outer bounded-probability error is `epsilon = min(1, sqrt(log(2/alpha)/(2N)))`, default alpha .05. Enumerated layouts with sampled target hands use the weighted bound `epsilon = sqrt(log(2/alpha) * sum(w_i²)/2)` for normalized weights; one sample per stratum has no estimated score standard error. IID layouts use their score dispersion. These diagnostics do not cover omitted effects, unknown bosses or inner player-model error; inner conditional probability intervals are recorded separately.

Unmodelled choices are explicitly skippable exclusions, not zero-effect purchases. Some Tarot generators, Spectral effects and shop tags remain outside the projection. The policy may sell previously owned items but does not resell a freshly obtained item within the same plan. Inflation resale dynamics remain unsupported. Exact controls verify 10% targets across two independent slots (19%), shared affordability, the 16/52/108-point upgrade example (mean 23.4), and five-card packs limited to two free picks after one pack charge.

## Running

```sh
python -u -m pairplay --live --auto-buy --record Buyer/results/live.jsonl
```

Reopen Balatro to load updated pack targeting and `shop_analysis.market_schema_version=1`. Active I/O stays API-only. The active [Skip evaluator](buyer-connections.md#skips) compares visible rewards with the forgone shop and survival until the next shop; `--no-skips` disables it.
