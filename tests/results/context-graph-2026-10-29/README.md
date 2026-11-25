# Contextual graph verification — 2026-10-29

232 core Python tests (3 installed-game/LuaJIT reference controls skipped), 23 HTTP-contract tests, native C checks, 10 ASan/UBSan checks and Firefox editor checks passed. Browser coverage includes Shift-selecting two items, the joint-attraction ranking, tab visibility, art URLs and save/recompile HTTP.

Run `python3 -m tests.context_graph_benchmark`: both modes use the same 24-blind horizon, 52-card public deck, eight current-deal samples and five supported Jokers. Median runtime was 0.613149 s versus 0.263982 s (2.32×), with 43776 versus 8782 native actions and equal compared predictions. This is neither an old four-round-policy comparison nor a demonstrated live win-rate gain.

Source hashes, logs and raw benchmark results are preserved. Existing current-score/certain-winning-action regressions cover the 48 visible snapshots from the second run; changed discards do not reproduce that run's win. Mock benchmark output in test logs is not live gameplay. No game actions were sent.
