# Red Deck benchmark: D0000000–D0000019

The active default is **graph-v3**, with Skip enabled. `graph-fast` was an experimental implementation with a different policy and is not a valid choice in the current CLI. Use a new output directory for each version; do not resume an earlier series under changed code or policy. [Exact acceleration and validation](buyer-fast-graph.md).

Historical record: `Buyer/results/d0000000-d0000019` uses **connections-v2**. Its results and manifest remain preserved; do not mix or resume that series under graph-v3. See [connections-v2 model and limits](buyer-connections.md).

The runner schedules **20 literal seeds**, with decimal suffixes 0000000 through 0000019, Red Deck, stake 1 and the all-unlocked Derisor profile. Dynamic generation restrictions still apply. This records the requested protocol without claiming compliance with unspecified community rules.

From the main menu with the updated Lua bridge loaded:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-graph-v3
```

`--buyer-debug` opens the monitor for the first game process and reuses that browser tab for subsequent seeds. Its local server restarts between runs, and the tab reconnects to the next process. The default port is 8767; choose another with `--buyer-debug-port` if it is occupied.

Seed entry and deck selection use normal native callbacks. The entered label remains benchmark metadata; no internal RNG/seed or future draw order is exposed to the scorer. Active runs are never replaced. Invoking the benchmark from the menu starts fresh runs and replaces the Derisor profile run save, like the normal New Run button. Subsequent owned attempts may return to the menu after a terminal result or recorded agent failure; abandonment requires the exact run ID started by the runner.

`--dry-run` lists the seeds without connecting. `--resume` preserves finished attempts and rejects mismatched code/profile/sampling settings. Per-seed directories retain public events, terminal output, performance and Eye histories, and a result file. The manifest records code/native hashes, parameters, wins, actual losses, agent failures and pending runs.

`game_win_rate = wins/(wins+losses)` excludes unresolved attempts; `strict_success_rate = wins/attempts` includes agent failures in the denominator. Both are reported, with no fabricated results for unplayed seeds. `--buyer-offer-samples` overrides forecast sampling and records the change; `--timeout` optionally limits each attempt (default zero: unlimited).

The 20-match series has **not** been run during preparation. Seed routing, lifecycle, resume, ownership checks and outcome accounting were tested with mocks/Lua. Skip remains disabled pending a separate implementation that accounts for the forgone shop and survival until the next shop; a boss is not skipped without an actual game-supported condition.
