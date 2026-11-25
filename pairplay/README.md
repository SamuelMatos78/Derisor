# Balatro paired play through Derisor Bridge

Default: **graph-v3**. See [compiled graph, current-card order, controls and limits](../docs/buyer-graph.md). The observed Buyer/Skip is archived under `legacy/Buyer/2026-10-28-connections-v2`. Build with `make buyer-graph all`; reload the API and reopen Balatro before testing the new scoring order.

[Window / Leaf fixes and recorded regressions](../docs/window-leaf.md) preserve the Buyer graph and add terminal debuff redraws plus native in-blind Joker sales.

The default live path uses the local Derisor Bridge API at `http://127.0.0.1:8765`. Pairplay reads the public game snapshot, requests a decision from the existing C engine through the bridge, and submits only the returned action with its current revision. Shopping, blind selection, pack choices, and cashing out remain manual. The process waits at those states and resumes after the player advances.

Run `./bridge/install.sh` once to install the mod, then `./bridge/start.sh` to start the API and launch Balatro through Steam. `--fewest-cards` and `--no-discard` are passed through as policy flags to the same C decision function. To use the older BalatroBot JSON-RPC adapter explicitly, install BalatroBot and select `--transport balatrobot` (endpoint `http://127.0.0.1:12346`).

```sh
make
# From this Derisor project, start the API and Balatro.
./bridge/start.sh
# Pairplay then reads and plays through that API.
venv/bin/python -u -m pairplay --observe
venv/bin/python -u -m pairplay --live --stop-at-shop
```

The first command reads one API snapshot and prints a proposed action without executing it. `--live` runs until stopped, the game ends, or `--stop-at-shop` reaches `ROUND_EVAL`/`SHOP`. Use `--max-actions 1` or `--max-plays 1` for a bounded run. Set a different endpoint with `--endpoint`; the default can also be set with `DERISOR_BRIDGE_URL`. For the legacy transport, use `--transport balatrobot` and `BALATROBOT_URL`. The Bridge checks action revisions and acknowledgements; errors stop the process without guessing or retrying.

```sh
# Execute one Bridge action, then stop:
venv/bin/python -u -m pairplay --live --max-actions 1
# Keep the C engine's normal score tie-break and disable discards:
venv/bin/python -u -m pairplay --live --no-discard
# The Bridge uses the Derisor catalogs for live Joker/card parameters.
# Existing per-card/per-Joker Pairplay overrides remain available on BalatroBot:
venv/bin/python -u -m pairplay --live --transport balatrobot --config pairplay/config.example.json
# Optional JSONL audit of filtered snapshots and actions:
venv/bin/python -u -m pairplay --live --record HS/scenarios/api-run
# Offline C-engine paths do not connect to either API:
venv/bin/python -m pairplay --state my-snapshot.json
venv/bin/python -m pairplay --replay HS/scenarios/live/<session>/case-0001.json
```

The Bridge exposes the current observed state and validates actions against the revision used for the decision. The C engine remains responsible for selection and scoring; Python only carries the action between the Bridge and engine. Only `SELECTING_HAND` is sent to C.

The Bridge accepts both public edition names (`foil`, `holo`, `polychrome`, `negative`) and their `e_` keys; Negative applies to Jokers and uses the observed capacity. Rejected snapshots print the API's detailed reason in the terminal so unsupported fields can be identified directly.

The fewest-card tie-break now applies only to guaranteed immediate wins. A play that cannot close the blind still compares its points. Live Joker swaps are selected in C and transported as complete ID permutations. See the [mathematical audit](../docs/integration-math-audit.md).

The Bridge exposes public unordered remaining-deck rank/suit counts, including Stone counts, without draw order, card IDs, seed, RNG state, or future blinds. It validates their total against deck_count. An older running Lua module may provide only the count; identities then remain unknown and distribution-based discards are disabled. Face-down identities are withheld; the limited visible-card path below may continue without identifying them.

The active path imports no OCR, screenshot, window, mouse, or click code. The previous visual adapter remains dormant in `pairplay/observer.py`, `pairplay/session.py`, `pairplay/vision.py`, and `view/`; it is not imported by `pairplay.__main__`. Those modules remain for historical tests and recordings. Live API use does not require OpenCV, Tesseract, X11, or a visible game window.

## Legacy BalatroBot transport gaps

Joker and consumable names/effects still come from `human_data/`. Unsupported consumables are omitted from the C snapshot and left for the player; an unmapped Joker or blind stops the decision. The API's `Card` schema gives rank, suit, enhancement, edition, seal, debuff, and a textual effect description, but it does not expose a numeric `ability.perma_bonus`/current chip total. The adapter derives ordinary rank chips and known enhancement behavior. If the description explicitly gives a permanent chip bonus it is included; otherwise use the existing one-based `config.cards` override for a known card or the engine can understate that card. Per-position overrides must be updated when the hand changes.

The API schema does not provide raw current fields such as `jokers.cards[].ability.mult` for Spare Trousers/Popcorn or `jokers.cards[].ability.extra.chips` for Ice Cream. The adapter reads a unique current number from the card's API-provided effect text when present; otherwise it requires the existing `config.jokers` value and stops if it is absent. API card sell values are used directly, including for Temperance. Blind rules currently mapped from the previous pair-play contract include The Psychic's five-card requirement, The Hook's held-effect safety check, and the supported suit/Plant debuffs; other blind names stop with the unsupported name.

The `GameState` ABI has no field for The Hook's random removed-card count. To preserve current scoring safety, the adapter rejects The Hook when held-card effects (including Steel/Gold and supported held-card Jokers) could change the score after its random removal.

## Verification

```sh
make check PYTHON=venv/bin/python
make check-python PYTHON=venv/bin/python
make check-pair PYTHON=venv/bin/python
```

`tests/test_derisor_bridge.py` covers Bridge policy propagation and revision-guarded action requests; Bridge's own tests cover its query validation and C-adapter boundary. `tests/test_balatrobot.py` remains for the optional legacy transport. The existing C and Python engine tests remain in their original targets. Older visual integration tests still run in `check-pair` as dormant-code regression tests; they are not imported by the live entry point.


## Current scoring and discard audit

The Idol uses the public current-round target rank and suit from `visible_properties.idol_target_rank_id` and `idol_target_suit_id`; C applies its XMult only to cards matching both. The Lua bridge must reload to publish these fields. Available consumables reach the C items list, and their card targets are preserved. Blueprint and Brainstorm resolve inside C for each candidate order. Dynamic values are loaded through pairplay.api_fields in human_data/jokers/jokers.json; missing current values are rejected.

The decision record includes `discard_pace_target` (remaining score divided by remaining hands), `current_play_pace_probability`, `redraw_pace_probability_lower_bound`, a lower bound on expected gain, and the discard reason. C compares blind-closure chance, chance of meeting the average score pace, and expected gain using public deck counts. When the current play meets that pace with probability 1, a merely positive chance of immediate closure does not spend the discard; only a redraw that guarantees the blind can override that already-safe pace. There is no fixed discard quota or 0.5 probability floor. For multi-card discards, pace probability is a lower bound based on single-card witnesses; combinations requiring two or more cards can make the true chance higher. `discard_rank_completion_probability` and its remaining-charges variant are separate rank statistics, not decision gates. The policy does not simulate successor hands or claim to optimize the whole blind.

expected_score preserves the historical unrounded expectation; expected_awarded_score accounts for the game's per-outcome floor and drives score ties. win_probability only covers closing the blind with the current play. See the audit for exact examples, verified rules, unsupported combinations and mechanical blind/deck limitations.

Space Joker uses the public `visible_properties.extra` denominator (normally 4). C aggregates the distribution of hand-level upgrade counts before scoring, including Blueprint/Brainstorm copies and Oops! All 6s. Each count shares its upgraded chips and Mult; Lucky/Misprint and flooring are evaluated conditionally before averaging. The selection criteria stay unchanged. `hand_level_upgrade_trials`, `expected_hand_level_upgrades` and `minimum_hand_level_upgrades` describe this distribution. `score_components_scope` marks chips/Mult as conditional on the smallest supported upgrade count; their product is not the overall expected score. The next API snapshot supplies the actual levels, never the expected upgrade.

Constellation reads its current `x_mult` and Planet increment `extra` through the catalog. Space upgrades do not count as Planet uses. The offline C `apply_choice` helper has no Space-outcome argument and rejects applying those unresolved outcomes without mutation; live API play re-observes the real result instead.

Castle maps its current `visible_properties.extra.chips` to the existing C flat-chip effect, including zero. `extra.chip_mod` is the discard increment and is not substituted for the accumulated bonus. The next snapshot supplies any actual growth. The current API snapshot does not expose Castle's target suit; the policy does not optimize discards for Castle growth or infer that suit. Blueprint can copy the current chip bonus; debuffs and occupied Joker slots retain their existing handling.

Fortune Teller uses the API's run-wide `tarot_usage`, sourced from `G.GAME.consumeable_usage_total.tarot`, with `tarot_usage_scope="run"`. The count includes Tarots used before buying the Joker; `ability.mult` and round counters are not substitutes. C adds one Mult per used Tarot and includes the extra Mult when the immediate preparation uses a Tarot. Planets and Spectrals do not increment this bonus. The catalog requires the scope marker so an older Lua module cannot silently supply zero. Reopen Balatro after installing the updated Lua module; the displayed Joker bonus should match the API count.

The optional legacy BalatroBot transport does not expose this counter and requires an explicit `config.state.tarot_usage` when Fortune Teller is present; it never substitutes zero for an unobserved total. The default Derisor Bridge transport reads the real count automatically.

## Temporary The Eye history in the orchestrator

The Eye uses a local record at `.build/pairplay-hand-history.json` (override with `--hand-history PATH`). It records types for the current blind, scoped by endpoint, API session and ante. Start Pairplay before playing the first hand of this boss. It writes a pending type before dispatch, marks the API acknowledgement, and confirms the type when public `hands_played` advances. A bounded run or process restart can resume that pending confirmation. Rejected actions, discards, consumables, and Joker swaps do not add played types.

Only this boss uses local C decisions instead of the API's `/decision`: the orchestrator reuses the Bridge Python converter read-only, then passes `GameState.forbidden_hands` to C. C excludes exact classified types before the existing comparison; a used Pair does not exclude Two Pair or Full House. Royal Flush and Straight Flush share the game's Straight Flush category. The API, its Lua module, and the game remain unchanged; no restart is required. `DERISOR_BRIDGE_PROJECT` can override the local Bridge project path, otherwise it uses this repository's `bridge/` directory. The converter's old Eye guard is bypassed only during local conversion because its rule is enforced in C; actual snapshots and the boss remain intact.

Keep the history file during the blind. Missing history after hands were played, unrecorded manual plays, ambiguous dispatches, or no legal current C action pause execution. This temporary path does not optimize future distinct-hand schedules or add a discard strategy when every current type is forbidden. API `health.diagnostics.last_error` may retain its earlier `/decision` rejection while this local path runs; `eye_history` and `orchestrator_rules` in the terminal identify the active path. Other blinds continue using `/decision` normally. `make check-all` and `make sanitize` include the Eye regressions.

## Shop analysis and actual score history

`--shop-advice` prints the [Buyer report](../Buyer/README.md) when a ready SHOP is observed; it never buys. `--stop-at-shop` still stops at ROUND_EVAL: collect the payout manually and run again in SHOP. For one read-only shop query use `python3 -m Buyer --endpoint http://127.0.0.1:8765`. The updated Lua publisher must be loaded by restarting Balatro.

Actual hand-score deltas and configuration windows persist at `Buyer/results/performance.json`; override with `--performance-history PATH`. A pending play is stored before dispatch and only a confirmed single-hand counter increment becomes a sample. Gaps are not divided into fabricated hand scores. The history survives `make clean`. Median/MAD remain diagnostics; shop advice also works without sufficient history.

## Automatic shopping and play

For the read-only Buyer monitor, add `--buyer-debug` (optional `--buyer-debug-port 8767`) to the `--live --auto-buy` command. It is available only with the Derisor Bridge transport.

Quickstart from the Derisor root, with the API connected and a run already started:

```sh
make && ./bridge/start.sh && venv/bin/python -u -m pairplay --live --auto-buy
```

`--auto-buy` executes Buyer plans, confirms each observed sale/purchase, uses newly purchased Planets and cash Tarots, collects payouts, exits shops and selects the next offered blind. Deferred card Tarots go to the existing C consumable policy. Price/ID/session changes or unsupported baseline states pause execution. It evaluates rerolls, packs and visible Skip rewards through Buyer; unmodelled items are excluded. Deferred Hanged Man is excluded in the shop because the live C adapter cannot execute it; supported pack choices use the pack API. `--stop-at-shop` is incompatible. `--observe --auto-buy` proposes one action without dispatch. `--max-actions` counts purchases/transitions too and can interrupt a plan; a restart reassesses the current shop rather than replaying old steps. The API/game must be available; the new execution flow was tested with the real Buyer/C and a mocked API, without a live purchase claim.

With `--record PATH`, full public snapshots and complete Buyer reports are saved in the JSONL file. Terminal Buyer output shows the top five plans and their values; it omits the repeated full generation pool. Blind intro `block_play` flags are observed until they clear before requesting a decision. Face-down decisions use the limited visible-card lower-bound path described above; unsupported configurations still pause.

## Face-down cards: visible-card lower bounds

The Bridge never identifies a face-down card from its ID or an earlier observation. When the hand contains backs, it removes those rows and the remaining-deck histogram from the C input. Physical hand capacity, remaining hands/discards and public Joker values are preserved. The existing C engine selects only among visible cards, with discards disabled for this limited path. A play is executable only when its guaranteed minimum covers the existing per-hand score budget. No alternative action is invented in Python.

Omitting an unknown held card is a valid score lower bound only for the supported monotone held effects. Blackboard, Raised Fist, negative held Mult and held multipliers below one stop this path. Preparations, insufficient known points and fully hidden hands also stop. This is partial support, not a model of hidden identities or a distribution of all possible hands.

`evaluation_scope=visible_cards_only_lower_bound` distinguishes these decisions. `minimum_score` remains the lower bound; full-hand expected score, maximum score, expected money and held-Queen count are null. Their visible-subset values use the `visible_cards_` prefix. Card slots are translated back to the original public hand positions. Records must compare actual points against the lower bound, not claim an exact expected-score match.

## Purchases, rerolls and packs

`--live --auto-buy` evaluates all renewed upper slots, joint purchases and booster packs without a compulsory reserve or default two-reroll cap. Tarot/playing-card rates reflect owned vouchers. Existing packs/vouchers remain after rerolls; revealed pack choices incur no second charge.

See [the model and its limits](../docs/buyer-market.md). Reopen the game to load pack targeting and `shop_analysis.market_schema_version=1`.

The Arm uses `max(1, observed hand level - 1)` in the transport input for one decision; actual levels are reobserved after play. Held Planet preparation remains an explicit unsupported case. C scoring is unchanged.

## Face-down cards: Rank/Suit and probabilities

Updated Lua publishes `visibility.schema_version=1`, enabling joint current-card inference in C. `--hidden-sort rank` (default) or `--hidden-sort suit` observes native sorting before the decision. Reopen Balatro to load the update. Fully hidden hands can receive a probabilistic action without actual hidden identities; the original scorer and lexicographic priority are reused. See [model, limits and records](../docs/hidden-cards.md). The previous lower-bound section describes compatibility with older Lua modules.

## Twenty-seed Red Deck benchmark

`python -u -m pairplay.benchmark` schedules D0000000 through D0000019 from the main menu. It records real outcomes and per-run histories; Visible-reward Skip decisions are enabled; use `--no-skips` as a control. See [protocol, resume and limits](../docs/seed-benchmark.md).
