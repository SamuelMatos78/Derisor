# Playing with face-down cards

The Bridge publishes `visibility.schema_version=1`. Pairplay observes the native Rank or Suit order, then asks C for one action under a public model of the current hand. The existing scorer and lexicographic comparator remain responsible for scoring and selection. Ordinary fully visible hands keep their original native policy.

```sh
venv/bin/python -u -m pairplay --live --auto-buy --hidden-sort rank
# Condition on Suit instead:
venv/bin/python -u -m pairplay --live --auto-buy --hidden-sort suit
```

The Lua update must be loaded by reopening Balatro. The HTTP `sort_hand` action accepts `mode: rank|suit`, invokes `G.FUNCS.sort_hand_value` or `G.FUNCS.sort_hand_suit`, and returns public card order. It spends no hand/discard. The observer invalidates its verification when order, membership or blind scope changes. Manual order is never assumed to be sorted. This version uses the latest verified ordering, without combining multiple historical sort observations.

## Information boundary

The pool is the anonymous full owned-deck multiset minus currently visible hand cards and cards observed face up in hand/play that subsequently became unavailable in this blind. Observation starts at SELECTING_HAND, preventing leftover faces from a prior blind from becoming identity knowledge after a shuffle. Played faces are collected every update; covered discard cards are not inspected. Remembered facts are grouped without IDs. The identity of a current back is never recovered from its ID or past identity.

No remaining-draw histogram, draw order, seed, RNG state or actual hidden rank/suit/property enters the model. Pool identities are public card types, not instance-to-area mappings. Sampling uses a separate synthetic PRNG. The `stay_flipped` observer calls the original exactly once and records only the public cause, preserving the game's random-call stream.

## Conditional probabilities

For card type `c`, `P(c | back) ∝ count(c) × P(back | c)`, followed by the verified order constraints. Assignments are joint draws without replacement. A deck with one Ace cannot put two Aces into two unknown slots.

| Blind | Per-card rule |
| --- | --- |
| The House | First deal stays down while both played-hand and discard-use counters are zero. Draws after play/discard are face up. |
| The Wheel | `min(1, normal_probability / 7)` from the public probability multiplier. The multiplier cancels from rank inference once a back is already observed. |
| The Mark | Figures; Pareidolia makes every card a face. A face-only constraint is used only when the draw cause was observed and remains valid. |
| The Fish | Draws after play stay down; `drawn_to_hand` clears that condition, so discard replacements are face up. |

Draw-time Mark constraints retain the public Pareidolia context; removing the Joker later does not turn an unrestricted back into a figure deduction. A changed public composition invalidates old constraints conservatively. If an origin/category of unavailable cards is ambiguous, the next-draw numeric probability is null. The retained public model can be broader than all information a human remembered; its probabilities are not calibrated run-win rates.

Rank/Suit keys follow the installed vanilla game's nominal/suit rules, including Stone ordering. Private original-suit/unique-value tie breakers are not read. They are treated as exchangeable: exact enumeration weights a tied group by `known! / total!` up to a constant; sampling corrects interleaving with known ties by `1 / C(total, hidden)`. This prevents sorting duplicates from changing the two-Aces-and-a-2 Pair control from 1/3 to an incorrect 1/2. Tiebreak exchangeability is an explicit model assumption, not access to private creation history.

## Fixed actions and native priorities

For one fixed action `a`, C aggregates native scores over compatible current identities: `E[S(a) | observations] = Σ w_h S_C(a,h)`. It then applies the existing order: current-play clearance probability, optional fewest-card tie break for certainty, permanent Mult, money, awarded points. It never averages separately optimized world outcomes. The two-back Ace/2 one-card control returns 50%, not the clairvoyant 100%.

All legal 1..5-card current subsets are evaluated, respecting required count. Up to eight native world-local proposals add supported preparations/reorders; every proposal is then reevaluated fixed across all hypotheses. Targeted consumables on unresolved cards are excluded because their remembered transformations would require additional constraints. Zero-target preparations and observed-card targets remain eligible. This is bounded candidate coverage, not global optimality over preparations/orders.

The new path chooses current plays/preparations/reorders. It does not plan a discard under hidden identities; the original guarded discard policy resumes when the hand is fully visible. No successor search or future card sequence is expanded. Each sampled state is an alternative identity of the same current hand.

## Exact support, estimates and records

`human_data/visibility/rules.json` contains samples (128), attempts (1,000,000), aggregate-evaluation budget (1,000,000), exact-assignment limit (1024) and synthetic seed (0). Pool limit: 1024 cards; current-hand limit: 12. Exhausted budgets and contradictory data stop without returning a partial optimum.

Small assignment spaces are enumerated with multiplicity/tie weights; larger ones use independent compatible samples. `exact_over_public_model` means enumeration under this declared model, not knowledge of the actual hidden card. Sample extrema are recorded separately. For sampling, `minimum_score=0` is conservative and `maximum_score=null`; sampled wins never trigger a claim of a guaranteed win or the certainty-only fewest-card rule.

A simultaneous conditional probability error uses Hoeffding: `ε = sqrt(log(2M/.05)/(2n))`, capped at one. `M` bounds the complete fixed-action universe, including native proposals that depend on samples. This bounds Monte Carlo error under the public model; it does not cover missing observations/model assumptions. Chips and Mult components are conditional means; their product is not the expected score.

`--record FILE.jsonl` retains public snapshots, posteriors, decisions and actions. Per-slot rank/suit/scoring probabilities and method/budget diagnostics are in `uncertainty`. Actual played type comes from public `last_hand_played`, replacing the unresolved forecast label in score history. OCR, screenshots and mouse automation remain outside the active path.

Validation checkpoint: [records and limitations](../tests/results/hidden-2026-10-28/README.md). The live run verified sorting and visible scoring; no hidden hand was played before the Mouth limitation.
