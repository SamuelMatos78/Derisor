# Buyer mathematical model

[Português](buyer-math.pt-BR.md) · [Architecture](../Buyer/README.md)

These are conditional **public-composition projections** under the existing C policy. They are not estimates of the game's actual next cards, hidden bosses, future store ownership or calibrated probability of winning a run. Numerical game rules come from installed Balatro **1.0.1o-FULL** Lua (`globals.lua`, `game.lua`, `card.lua`, `functions/*`); provenance records the executable SHA. Model parameters and computational budgets are identified separately below.

## 1. Ordered score and marginal gain

For an action `a` and a dealt public-composition scenario `ω`, use `S(a,ω)=S_C(a,ω)`, the existing native score. The illustrative product `S=C M ∏X_j` applies only when all additions precede those multiplications. The implementation instead uses C's ordered card/Joker operations, retriggers, conditional effects and native stochastic score distribution. Copies use each candidate native order; pair swaps are not a global ordering optimizer.

For a configuration `x`, a legal purchase plan `i`, `n` scenario trials and the same synthetic trial seeds:

\[
\mu(x)=n^{-1}\sum_{r=1}^n T_r(x),\quad
\Delta_i=\mu(x_i)-\mu(x),\quad
G_i=\frac{\mu(x_i)}{\max(\mu(x),10^{-12})}.
\]

`T_r` is the **expected awarded total of hands played in the next simulated round**, in points, stopping when accumulated conservative points clear target `B` or resources run out. It is not a single-hand sample. Native expected values are reported, never committed as realized observations. The epsilon prevents division by zero; it has no ranking weight. `Δ` is points and `G` dimensionless. Stopping can make overshoot and `Δ` non-monotone even for a stronger individual hand. Both values and survival bounds are reported.

A manual regression fixes `C=100,M=20,X=3`: base 6000; +100 Chips gives 12000; +5 Mult gives 7500. Other regressions reverse the ranking of +20 Mult and ×3 as existing Mult changes. Two Family Jokers activate on the **same** four-of-a-kind event: average the combined scenario scores, never multiply independent activation means. The differential `dS/S≈dC/C+dM/M+dX/X` is explanatory only and is not a selection formula.

## 2. Hands from a finite deck

For `N` available cards, `K` of a desired rank, `n` draws without replacement and `k` hits:

\[
P(X=k)=\frac{\binom Kk\binom{N-K}{n-k}}{\binom Nn}.
\]

Integers describe **instances**, so duplicate ranks, enhanced copies and nonstandard decks are allowed. Invalid population/draw sizes are rejected. No replacement or uniform-52 assumption is made.

For a held hand `h` and an unordered sampled subset `D` of the explicitly available pool, define

\[
A_t(h,D)=1\{\exists A\subseteq h\cup D,1\le|A|\le5:
\operatorname{classify}_C(A)=t\},\qquad
\hat p_t=n^{-1}\sum_r A_t(h,D_r).
\]

C classifies every allowed selected subset, including Stone/Wild, Four Fingers, Shortcut and Smeared. Thus a selectable Full House in 8 cards is counted without requiring the entire 8-card set to be a Full House. Exact-type events overlap: Pair and Full House can both be selectable, and probabilities need not sum to one. Royal Flush is merged into Straight Flush for formation reporting. Complexity per deal is `Σ(k=1..5) binom(hand_size,k)`, with native hand limit 16 for this query.

Enumerate all `binom(N,draws)` deals when under `exact_limit`; otherwise draw independent synthetic subsets using a local fixed PRNG seed. On large cases report method, trial count and

\[
\epsilon(n,\alpha)=\min\left(1,\sqrt{\frac{\log(2/\alpha)}{2n}}\right).
\]

This is the DKW empirical-CDF bound (also the two-sided Hoeffding form for a bounded-event mean). Default `α=.05` is a statistical configuration choice; default small trial budgets yield wide intervals. It assumes IID draws from the **declared model**, not the game's deterministic RNG. It excludes model error, applies per reported comparison, and is not a family-wide guarantee after choosing the best offer. Formation error currently uses `.05` independently of the forecast's configurable alpha. Exact enumeration gives zero draw-sampling error; random future hazards and incomplete effect models are not thereby exact.

## 3. Source-specific item availability

For an actual observed category weight `w_c`, `P(c)=w_c/Σw`. Standard values are Joker 20, Tarot 4, Planet 4 (Spectral/playing cards zero). Joker rarity probabilities are `.70,.25,.05,0`; for eligible pool size `N_r`:

\[
P(j)=P(\text{Joker})\,P(r\mid\text{Joker})/N_r.
\]

For another uniform eligible category, `P(i)=P(c)/N_c`. Rarity/pool predicates follow the installed game: unlocks, owned/displayed duplicates, Showman, secret-hand play history, enhancement gates, banned keys and public pool flags. Empty pools use the game's explicit fallback. Missing eligibility remains unknown. The catalog has 61 common Jokers: in a fully eligible unmodified standard shop each has probability `.5/61`, before exclusions. This is not a universal per-run probability.

Actual voucher rates in the installed build are Merchant **9.6**, Tycoon **32**, playing-card generation **4** and Ghost Spectral **2**. Use observed weights, not blindly doubling/quadrupling the base weight. Shop, Joker/Tarot/Planet/Spectral packs and effect generation are distinct mechanisms. Pack ordinary `individual` masses are conditional on no special replacement. For eligible soulable packs, `s=.003` Soul (Tarot/Spectral), `b=.003` Black Hole (Planet/Spectral):

\[
P(\text{Soul})=s(1-b),\quad P(\text{BH})=b,\quad
P(\text{ordinary }i)=P(i\mid\text{ordinary})(1-s)(1-b).
\]

Black Hole is checked after Soul in a Spectral pack. These replacements are not applied to conventional shop/effect draws. Telescope reports its forced first most-played visible hand separately (native `G.handlist` tie order); later cards retain their own random-pool model. Playing-card generation under Illusion has unresolved individual mass; the evaluator does not fabricate a fully resolved edition/enhancement pool. The 22 Tarot entries all participate in availability when eligible; only the explicit transformations in rules have purchase valuation.

For stated opportunities with probabilities `p_o`, the encounter formula and standard reroll expenditure are:

\[
P(\text{encounter})=1-\prod_o(1-p_o)=1-(1-p)^{mq},\quad
R(m,c)=mc+\frac{m(m-1)}2.
\]

`m` counts rerolls, `q` is the observed draw-slot capacity per reroll, and `c` is current observed dollars per reroll. The report requires observed `slots_per_reroll` before combining slot probability and reroll expenditure. Pool changes, duplicate blocking, free rerolls and voucher purchases require a refreshed distribution/cost. This is a constant-pool/no-additional-free-reroll approximation, not an automatic reroll recommendation. Encounter probability never implies survival, affordability or free ownership.

## 4. Event growth, deck edits and horizon

Typed persistent events use `v'=v+δ N_event` in Chips, additive Mult, xMult, or dollars as declared. Examples verified in game Lua:

| Effect | Event and rule |
| --- | --- |
| Runner | +15 Chips before each Straight scoring; C supplies current-hand gain, Python carries it forward |
| Spare Trousers | +2 Mult before each qualifying Two Pair-containing hand; current C result is not added twice |
| Wee | +8 Chips per scored 2 processing; native retrigger counts persist |
| Ramen | −.01 xMult per discarded card, destroyed at ≤1 |
| Popcorn / Ice Cream | −4 Mult/end round; −5 Chips/played hand, destroyed at ≤0 |
| Hologram / Constellation | +.25 xMult/added card; +.1/used Planet |
| Glass Joker / Campfire | +.75/shattered or destroyed Glass; +.25/card sold, reset to 1 after a boss |
| Madness | +.5 before nonboss and one other non-eternal Joker destroyed if present |
| Steel / Stone Joker | `1+.2*N_steel` xMult; `25*N_stone` Chips from the full owned deck |
| Driver's License | ×3 only at ≥16 enhanced cards in that deck |
| Egg | +$3 resale value/end round |

Existing observed values override initial defaults; step sizes are game rules, not ranking weights. Destruction samples Gros Michel 1/6, Cavendish 1/1000 and scored Glass 1/4 with the native Oops odds factor; Glass checks only C-scored active cards. Copies do not create duplicate permanent event counters. Unrepresented growth, Space's realized level outcomes across rounds, seal-generated items, uncertain income and other future preparation remain omitted/frozen and are explicitly limitations.

A Tarot transformation is applied to a copied deck and all formation/score metrics are recomputed:

\[
\Delta P_t=P_t(D')-P_t(D),\quad
\Delta S=\mu(D')-\mu(D).
\]

Death copies source properties to the destination instance; Strength wraps Ace→2; enhancements replace the prior enhancement while preserving permanent Chips. Hanged Man removes up to two currently editable/held instances. Default deferred targets come from the existing C item policy; Hanged Man compares bounded current held-card removals by native immediate score. It is not a global future-deck optimizer. Planets permanently increment their hand level; base/upgrade Chips and Mult remain native values. Two-item interaction is `Δ_ij−Δ_i−Δ_j`, in points, using independent single-item controls when available. Ordered pairs are capped; no exhaustive shopping tree is searched.

The next known score is used first. Subsequent targets follow installed `get_blind_amount` Ante tables (scaling 1/2/3) and Small/Big/standard Boss multipliers `1,1.5,2`, only to final Ante 8 by default and at most four rounds. Unknown next kind yields a one-round forecast. Unknown boss abilities/multipliers remain unknown, even though a standard score scenario can be evaluated. Callers can provide explicit targets. Actual hands/discards reset from observed reset counters; one-round bonuses are not repeated in later scenarios.

## 5. Clearance objective and economics

For round `t`, native per-hand score bounds give accumulated `L_t,U_t`, actual model hands `H_t` and target `B_t`. For a single hand the native exact conditional win probability is used; otherwise conservative/optimistic events are `1{L_t≥B_t}` and `1{U_t≥B_t}`. Averaged events expanded by the sampling epsilon give the reported clearance interval. This bounds unresolved native luck conservatively; it does not convolve all sequential stochastic score/decision paths.

The finite-horizon objective is

\[
V(x)=E\left[\sum_{t=0}^{h-1}\gamma^t I_t\min(1,L_t/B_t)\right],
\]

where `I_t` is **1 only when all preceding model rounds clear conservatively**, otherwise zero. This is scenario gating, not an invented numerical survival probability. `γ=1` by default (no assumed time preference); `h` is the bounded remaining horizon. Utility is dimensionless. Immediate survival is the first ranking dimension; later growth cannot offset a lower immediate lower-bound clearance probability. If both immediate lower bounds are equal, this lexicographic policy can prefer future margin; it is a declared heuristic, not an optimum theorem.

Legal cash update at purchase is `m'=m+sale−price`, dollars, respecting observed bankruptcy floor, eternal/Negative slots, consumable capacity and actual resale value. Sold growth is removed. Astronomer makes subsequent Planet prices zero; buying it after a Planet does not refund that price. Credit Card changes the credit floor by $20. Hermit adds `min(20,max(0,m_after_price))`; Temperance adds `min(50,Σsell_value)`.

For standard caps that are multiples of $5:

\[
I(m)=a\left\lfloor\min(\max(m,0),c)/5\right\rfloor.
\]

`a` is observed dollars per interest unit, `c` is cap dollars (25,50,100); no-interest decks return zero. At every evaluated round end, apply rental charges and expiry first (the installed game also charges rentals on a loss); then calculate interest on the **pre-payout** balance, then add known blind reward, unused-hand/discard payouts and supported deterministic Joker income. Green Deck uses observed no-interest/$2 per unused hand/$1 per unused discard. Only guaranteed native scoring money is committed; Lucky/other expected income is omitted. Unknown future Boss reward is conservatively zero. Inflation purchases are excluded because their resale repricing is not yet implemented. Inflation baseline and other unknown economic interactions are partial. A round with no possible clearance stops the projection after its real end-of-round effects: later imaginary rounds cannot add Joker growth, rentals or income.

Economic dimensions are terminal cash and cash plus sellable-Joker liquidation value, in dollars. No Chip/dollar exchange rate exists. Remove dominated plans over `(immediate clearance lower bound, V, liquidation wealth, cash)`; rank the frontier lexicographically in that order, followed by lower net cost/fewer items/stable ID. SAVE is evaluated identically. Utility saturation at clearance lets economic savings decide when every modelled round is already safe. Partial sampling, budgets and missing effects limit this policy's quality.

## 6. Actual history and uncertainty

Only an observed increment of exactly one played-hand counter with a nondecreasing blind-score delta produces a sample `s_i=score_after−score_before`. A multi-hand observation gap is recorded without inventing individual samples. A counter change during HAND_PLAYED is not yet an awarded score: wait for SELECTING_HAND, ROUND_EVAL, SHOP or GAME_OVER. The final GAME_OVER delta can be confirmed even while the terminal UI is busy. A pending acknowledged action can be completed after restart. Blind/session changes are guarded. Configuration SHA includes full-deck composition, Joker properties/order/edition/accumulators/sale values, levels, capacities, modifiers and Tarot total; changes open a new window while retaining all events globally.

For this window:

\[
\tilde s=\operatorname{median}(s_i),\quad
\operatorname{MAD}=\operatorname{median}|s_i-\tilde s|,\quad
m_{recent}=\tilde s H/B-1.
\]

Median/MAD have units points/hand; `m_recent` is dimensionless. This last metric assumes repeatable hands and is a diagnostic, not a probability. Fewer than 3 samples gives `insufficient_history` (a declared reporting threshold). The evaluator still uses the public-deck model rather than fabricated history. Historical metrics are reported separately from the counterfactual objective; they do not silently calibrate it. Current Bull/Bootstraps cash effects are reflected in simulations, while history windows do not reset on every cash fluctuation: historical points therefore describe the observed configuration window, not identical cash contexts.

## 7. Complexity and reproducibility

At most `offers × (1+sellable_Jokers)` singles, then `max_pairs` ordered pairs are tried. Each uses at most the declared scenario/round/hand/discard/reorder budgets. A full-content cache includes cash, copied deck, Joker parameters/order, levels, options and resources. It is per analysis; no stale state is reused across observations. Native formation calls have a separate trial budget. Budget errors and unsupported candidates are exclusions, never artificial score zeroes.

Common seeded draw streams reduce comparison noise without equating draws after deck edits. Event streams are separate from synthetic shuffles. Fixed seeds and complete JSON reports permit exact reproduction on the same native build/Python PRNG. Benchmark RSS includes the process, native library and catalogs; timings do not claim superiority over a specialized alternative or improved live victory rate.

## Current market model

The compulsory reserve and one-slot estimate have been replaced. See [joint rerolls, packs, equations and limits](buyer-market.md).

| Item/variation | No discount | 25% discount | 50% discount |
| --- | ---: | ---: | ---: |
| Base Joker | $2 | $1 | $1 |
| Base Splash | $3 | $2 | $1 |
| Base Odd Todd | $4 | $3 | $2 |
| Base Blueprint | $10 | $7 | $5 |
| Foil Blueprint | $12 | $9 | $6 |
| Base Planet/Tarot | $3 | $2 | $1 |
| Base Spectral | $4 | $3 | $2 |

Vanilla values without inflation, rental, coupons or Astronomer. Tests verify all 150 Joker base prices and 52 consumables against the installed game and compare 480 modifier combinations directly with `Card:set_cost`.
