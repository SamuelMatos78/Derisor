# Integration and mathematical audit — 2026-10-24

The detailed findings, formulas, limitations, and reproduction commands are in
the [Portuguese report](integration-math-audit.pt-BR.md).

An actual public API hand was sorted by rank, grouped by suit, and restored.
Identity, modifiers, and resources remained stable. The old engine evaluated a
220-point Straight but discarded three cards against a 300-point blind with
four hands remaining. The saved fixture now requires the 220-point play in all
observed orders. This tests resource pacing, not future-round win probability.

Corrections cover native positional Blueprint/Brainstorm resolution and live
reordering; available consumables versus used-item history and action targets;
multiplicative Seeing Double, Triboulet, and Stencil; accumulated Runner/Wee
Chips and growth; Raised Fist nominal value and held-card order; stacking Oops;
Misprint's independent uniform 0..23 distribution; Business Card income;
permanent card Chips; overlapping poker patterns; and fewest-card tie behavior.
The native API remains version 1 with additive symbols and audit fields.

The installed game's calculate_joker function is also executed with controlled
Lua fixtures as an independent rule check. No game source is committed, and no
active run RNG, seed, draw sequence, or hidden card identity is used.

The public deck adapter accepts only unordered rank/suit counts, including a
Stone count, and validates their total against the observed draw-pile size.
Missing information stays unknown. Rank-completion probability is the exact
hypergeometric event 1 - C(N-K,d)/C(N,d); it is not improvement or winning
probability. The discard policy requires known data, preserves held effects,
uses remaining-hands pacing, and applies an explicit 0.5 rank-event floor.
This policy is conservative and is not claimed to be optimal.

The historical expected_score remains the unrounded expectation.
expected_awarded_score computes E[floor(score)] and is used for score ties.
win_probability means the probability of closing the blind with this current
play, not with a sequence of future hands. Minimum/maximum scores are awarded
point bounds. Random bonuses are aggregated by distribution, not by expanding
successor game states.

Coverage remains explicit. Reordering tests pair swaps rather than all global
permutations; the engine does not plan entire rounds or several preparations.
Interleaved Lucky/card multipliers and some money/score joint distributions
remain unsupported. Unrepresented active bosses, Plasma scoring, Hook with
held effects, and Observatory with held planets fail with a specific cause.
Cerulean Bell still needs a native mandatory-card constraint for full coverage.

The Lua histogram and hidden-card filtering require the running game to reload
the updated module, usually at the next restart. Until then, missing histograms
prevent distribution-based automatic discards. The optional legacy BalatroBot
transport retains its documented observation limitations.
