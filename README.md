# Derisor

[Leia em português](README.pt-BR.md)

Derisor is a local decision engine and policy editor for **Balatro**. A play that clears the next blind may still be a poor decision if it sacrifices a growing Joker, a useful consumable, or the cash needed for the next shop. Derisor makes those trade-offs inspectable: you can edit a policy, check the recommendation against a known snapshot, and choose whether to let the agent act. It does not use a language model.

## Try it without the game

On Linux, install a C11 compiler, Make and Python 3.10 or newer. From the repository root:

```sh
make graph-editor
```

Open http://127.0.0.1:8766/. In the [Graph Editor](human_data/buyer/GRAPH-EDITOR.pt-BR.md), select a Joker to inspect its relationships, or Shift-click multiple items to compare a build. Try changing the final ante to see how the preview values effects that build over time. This preview uses a standard 52-card deck, not the deck from a running game.

In another terminal, try the Buyer against a recorded shop fixture:

```sh
python3 -m Buyer --state tests/fixtures/buyer-shop.json
```

## From observation to action

```text
Balatro → local Lua/HTTP Bridge → Pairplay → one action → observe again
                                     ├─ native C scorer / hand policy
                                     └─ Buyer / Skip and active policy profile
```

- **The native engine** scores the current hand and compares supported actions over the observed cards. The [Python interface](derrisor.py) passes the snapshot across a small C ABI and decodes a versioned response with the action, its evaluation and certain inferences. It does not duplicate the scoring logic.
- **Buyer and Skip** use a compiled graph of item relationships and events to prioritize candidates. For example, adding cards can feed Hologram's growth; a relationship does not, by itself, mean that an item is always worth buying. The graph substitutes the live ante, budget, deck composition and observed card values into its model. The [graph documentation](docs/buyer-graph.md) explains the aggregation of weighted outcomes and where its independence assumption breaks down.
- **The policy editor** lets you change a versioned profile without rewriting the scorer. The Bridge can record human actions for analysis, but suggested changes stay reviewable before publication. Pairplay observes the game again after each action instead of assuming the resulting hand, cash or shop.

## Connect to a running game

The live path requires Balatro installed with Steam/Proton Experimental on Linux, along with `curl`, `unzip` and `file`. It uses a Lovely-loaded Lua mod and a loopback API, not the legacy OCR adapter. See [Bridge setup and troubleshooting](bridge/README.md) before installing.

```sh
make
./bridge/install.sh   # first-time setup
./bridge/start.sh
```

Start or resume a run and use observe mode first; it proposes an action without sending it:

```sh
python3 -m pairplay --observe --auto-buy
```

To let the agent play hands and handle supported shop and blind transitions, use `python3 -m pairplay --live --auto-buy`. See the [Pairplay manual](pairplay/README.md) for modes and limitations. For controlled comparisons, use the [benchmark profile setup](docs/balatro-profile.pt-BR.md) rather than assuming that the game has all items unlocked.

## Use the C engine from Python

Run `make` first. The example gets a single proposed action from a synthetic snapshot:

```python
import derrisor
from derrisor import Card, GameState, Jocker

observed = GameState(
    target_score=75,
    cards_in_hand=[Card(id="ace-1", level=14, chips=11, nipe=0)],
    jockers=[Jocker(id="joker-1", mult=4)],
)
decision = derrisor.decide(observed)
print(decision["action"])
# {'type': 'PLAY_CARDS', 'targets': [{'slot': 0, 'id': 'ace-1'}]}
```

After applying an action, call `decide` with a fresh observed snapshot. The returned evaluation explains the proposal; it is not another instruction to execute. Use `derrisor.evaluate` to inspect a candidate or `derrisor.deck_chance` to query aggregate deck probabilities.

## Evidence and limitations

```sh
make check-all   # C, Python/FFI and offline Bridge checks
```

- In one [controlled contextual-graph replay](tests/results/context-graph-2026-10-29/README.md), median runtime fell from **0.613 s to 0.264 s** and native actions evaluated fell from **43,776 to 8,782**, with the same predictions in the comparison. Both paths used the same 24-blind horizon, eight current-deal samples and five supported Jokers.
- An [earlier graph-v3 comparison](tests/results/graph-2026-10-28/README.md) sped up an isolated probability kernel, but the complete shop took **4.041 s vs. 3.764 s** on that fixture. A faster kernel does not guarantee a faster shop.

These are historical measurements for specific fixtures and revisions, not live win rates. The C hand engine evaluates current choices; the Buyer projects outcomes within an explicit scoring model, not a search over complete future runs. The Bridge does not reveal the seed, RNG state, deck order or face-down card identities. Unsupported effects can be left to the player or cause the relevant decision to stop. See the [native interface](derrisor_api.h) and [seeded evaluation protocol](docs/seed-benchmark.md).
