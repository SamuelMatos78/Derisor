# Buyer Graph Editor (X-ray)

The local editor turns `human_data/buyer/generated/graph.json` into a visual network of Jokers, consumables, vouchers, and packs. It uses the existing item art under `human_data/` and has a second view for Skip rewards.

## Start

From the Derisor repository root:

```sh
make graph-editor
```

Open `http://127.0.0.1:8766/`. The server uses only Python's standard library, binds to loopback, and does not depend on the Balatro API. Set `BUYER_GRAPH_EDITOR_PORT` to use a different port.

## Item graph

- Select an item to highlight its links and inspect its image, public description/features, and known growth events.
- Use Ante and money to preview manual link strength in the current context.
- Drag nodes, zoom, and filter by type or name.
- Add an attraction or repulsion link. Its signed strength is `sign × clamp(base + per_ante × (Ante − 1) + per_$100 × money / 100, 0, 5)`.
- A manual link overrides the default polarity and weight for that pair. Remove the edit to restore the compiled relation.

Automatic links now match **event producers and consumers** from `connection_rules.json`, using actual game quantities rather than unit weights for shared keywords. Hologram receives +0.25 XMult per added card, Constellation +0.1 per Planet used, and Egg adds $3 resale value each round. Face predicates are distinguished from King/Queen rank requirements.

**Multi-item build:** Shift-click nodes or use “Adicionar à build”. The numbered selection, joint ranking, affordability and per-link traces update with Ante, money, final Ante and hands per blind. Preview explicitly uses a standard 52-card scenario, not the open game's deck. Straight and Two Pair availability in that scenario is computed by exact combinatorial counts, not assumed play frequency.

Event potential is `log1p(expected_events * increment / counter_reference)`. A recurring producer has average accumulated exposure `rate * (R + 1) / 2`; a one-shot item is not multiplied by R. References remain explicit JSON scenario inputs. **Potential schedules work; it is neither score nor win probability.** Cash constrains funded future opportunities; Astronomer waives Planet costs and Merchant/Tycoon change category mass with the installed game's actual 9.6/32 weights. Future income and rerolls are not assumed by the preview. Observed API prices/rates take precedence during play.

Order requirements and destructive interference are visible. Midas must precede Vampire; stripping enhancements can conflict with enhancement-dependent effects. Unsupported native effects remain labelled and excluded from execution. A strong link does not make Vampire, Midas or DNA executable.

Buyer can evaluate an observed Joker followed by an observed Booster as one shared-cash plan. Native C still evaluates the revealed-choice scenarios. Certified current-selection surfaces reuse work across counter changes, with every finalist verified again in C; `buyer.response_surface=false` disables this optimization. A high graph potential alone does not authorize a purchase.

## Skip view

The Skip view compares skipping and playing at a common future endpoint. It displays the visible reward, conditional survival chances, blind payouts and unused-hand income, interest, and foregone shops. The tag selector edits typed reward parameters from `skips.json`; the interface does not invent editable values where none exist.

The displayed priority follows `Buyer/skips.py`: first reach probability at the common endpoint, then survival/performance utility, then projected wealth; chips are not converted to dollars. A Boss can only be skipped when the game offers that action. Probabilities are conditional public-model forecasts, not calibrated win rates.

## Save and reload

`Save edits` writes `graph_edits.json` and editable `skips.json` reward parameters, recompiles `generated/graph.json`, `generated/rounds.h`, and `.build/libbuyergraph.so`, and restores the prior JSON files if compilation fails. New Buyer processes load the saved graph; restart an already-running Buyer.

The compiler hashes editor JSON as graph inputs. `make buyer-graph all` explicitly rebuilds the graph. Do not edit `generated/graph.json` by hand; it is generated from the `human_data/` sources.

Timing is explicit: before-round producers use mean exposure `(R+1)/2`; end-round Egg/Gift Card use `(R−1)/2`; per-hand events use `(hands*R+1)/2`. Fully supported editor builds obtain Chips/Mult references from four native standard-deck current deals with fresh counters. Unsupported builds display the scenario-reference fallback reason. These are not observations of the open game.

With selected items, the ranking displays build attraction (`attraction_strength`) only. Intrinsic progression remains separate in traces/tooltips, so an unrelated scaling Joker is not presented as attracted by the selection. With no selection the panel shows general contextual potential.
