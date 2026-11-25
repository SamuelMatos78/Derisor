# Integration and math audit — 2026-10-24

core.log and sanitize.log contain the native baseline and 29 Python tests.
pair.log contains 96 API/legacy regression tests; bridge.log contains 30
transport, real-FFI, Lua-extractor and installed-game rule tests. All passed.

rank-suit-live.json preserves the real API ordering test. It reordered by rank,
grouped by suit and restored the hand without spending a hand or discard.
old-decision.json records the original 220-point Straight / unnecessary-discard
case. The sanitized replay fixture is in ../../fixtures/rank-suit-api.json.

summary.json records counts and hashes of the installed rule source.
The game source itself is not copied into this repository. The Lua observations
contain only public facts. See ../../../docs/integration-math-audit.pt-BR.md.
