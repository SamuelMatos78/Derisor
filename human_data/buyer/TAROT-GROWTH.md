# Fortune Teller, suit activations and conditional growth

`Buyer/tarot_chain.py` counts legal consumable uses. It does not draw the real deck, consult RNG, insert imagined generated cards into the C snapshot or choose successor game states. The observed `tarot_usage` remains the only current Fortune Teller counter sent to C.

For hand t, Fortune Teller contributes `U(t)` Mult, where U is the number of Tarots actually used so far. Its permanent increase is `ΔU = number of additional legal Tarot uses`. Gluttonous contributes `3 S_clubs(t)`, where S is the number of scored Clubs processings, including applicable retriggers. Those are different units: a permanent counter versus a repeated conditional activation. Thirteen original Clubs do not cap activations over a run.

For five uniformly drawn cards, **if all five score once**, `E[S_clubs] = 5 × 13/52` and expected Gluttonous Mult is 3.75. Five scored Clubs give +15 before retriggers. Actual hand selection, discards, enhancements, Wild/Smeared, debuffs and retriggers change that expectation. The native response supplies actual scored-suit processings when available; the deck fraction is not substituted for the played-hand distribution.

## Emperor and Fool

The count law conditions on the public ordinary Tarot pool, capacity, occupied consumables, last-used Tarot/Planet, supported target-hand eligibility, Showman and Wheel eligibility/probability. Emperor is consumed before creating up to two Tarots. Generated but unusable Tarots occupy slots and do not count as uses. Consumed identities return to eligibility; other displayed copies remain excluded in the fixed public context.

Fool copies the last eligible Tarot/Planet, never Fool itself. Using Fool updates the public last-used key **to Fool**. The API exports `state.last_consumable`; Python waits for both the actual generated copy and the updated last-use event before another decision. C secures a known Emperor copy before another Tarot can replace that target. If an ordinary native preparation frees a needed slot, it precedes the next Emperor.

With capacity two, a possible six-use sequence is Emperor → Fool (copies Emperor) → the original other Tarot → copied Emperor → its two generated usable Tarots. Opening the copied Emperor before consuming the original other Tarot only leaves room for one generated card. This is a possible branch, not an automatic +6. High Priestess itself counts as one Tarot; using its generated Planets adds **zero** Fortune Teller Mult.

The declared count policy secures an Emperor copy first, then uses Planets, supported ordinary Tarots by multiplicity, High Priestess, eligible Wheel, Emperor, then other legal Fool copies. It is a conditional use-count policy, not a claim that every random effect is safe or that this policy optimizes the whole run. Target-hand eligibility is fixed for the calculation; game execution always reobserves actual results.

## Distribution and mathematical suppression

The output is a PMF `P(N=n)`, explicit residual mass beyond 48 uses and an expectation interval. Generator loops are not discarded or renormalized away. For pool size M and capacity C, let `p ≤ min(1, 2/(M-C))`. If `2p < 1`, the remaining-use potential per Emperor is bounded by `b=3/(1-2p)` and per Fool by `b+1`. Residual expected uses are at most `tail_probability × C × (b+1)`. When this bound is unavailable, the upper expectation remains unknown.

Names that have identical use-count behavior are grouped by multiplicity, with the current Fool target distinguished. Without-replacement weights and duplicate identities are preserved. A literal identity-enumeration control checks the same PMF, including occupied duplicates, Showman, Wheel, and capacities one through three. This reduces redundant coefficient calculations, rather than truncating the actual action set.

## Horizon and sources

The graph projects remaining Blind opportunities through the configured final Ante. It includes upper-row Tarot rates, verified vanilla Arcana pack weights/prices, Emperor descendants, and current sources. Each observed purchase subtracts its cost from the future budget. Direct Tarot and Arcana purchases share one cash budget; price discounts and inflation use the existing price functions. The Arcana calculation takes one best supported choice, including in Mega packs, and omits special-replacement branches. Current pool/unlock data comes from the API.

Cartomancer and eligible Hallucination opportunities have explicit slot caps. Vagabond, 8 Ball, Superposition and Purple seals have source conditions and upper opportunity bounds. Their future activation-policy mean is **zero when no supporting policy frequency is available**. Purple fraction in the deck is not silently treated as the chance the bot discards a Purple card. Producer Jokers without direct scoring effects use native NONE only for current scoring; generated consumables must be observed before use. Copies of future producer triggers are not projected.

This is a **conditional response potential**, not a calibrated run-win probability: survival, projected income, a supported target hand and released inventory between future opportunities are assumptions. The mean timing approximation uses half the end-horizon growth for average exposure. It does not guarantee every future purchase or preserve Fortune Teller at any survival cost. Native current-score checks and the existing lexicographic purchase priority remain active. Current Tarot-count projections count Fool once, not twice.

## Verification

`tests/test_series35.py` contains independent count-law and activation controls, six recorded public-snapshot replays, Hook removal enumeration, Flush suit-occupancy enumeration and native order controls. `make check-python`, `make check`, `make sanitize` and the Bridge tests cover the transport and execution boundary. Historical benchmark results are preserved; replaying an error snapshot does not establish that its original run would win.

PMF calculations use double precision; the analytical interval bounds the unresolved generator tail, not floating-point roundoff. Literal/aggregate controls use tolerance 1e-12.
