# Buyer connections-v2 — validation, 2026-10-28

[Português: results, commands and limitations](README.pt-BR.md).

The original Buyer, public JSON data, tests and previous native library are archived under `legacy/Buyer/2026-10-28-joint-market-v1`. Strategic C sources and `derrisor.py` remain unchanged; the optional read-only C batch interface calls the existing scorer/classifier. Source patches, fingerprints and scope are in `provenance.json`.

Native checks, 187 project Python tests and 81 installed bridge tests passed. Sanitizer logs cover the identical native implementation and an earlier 182-test Python checkpoint. No new game actions or seed runs were executed; GET health/state succeeded. The open game still uses old Lua: save and reopen before testing Skip support.

The first-shop isolated v1 reference took 10.730 s / 26744 KiB; final connections-v2 took 2.391 s / 27904 KiB, selecting the same Raised Fist. This single case proves neither global solution quality nor win rate. A complex public shop still took 31.616 s / 37572 KiB. The additional final Legacy replay overlaps the complex replay and is not an isolated timing control.

Current snapshots and offline replay script are included. Ablation checkpoints preserve unchanged score vectors under equivalent-deal caching. A rejected preliminary three-actions-per-hand reduction underestimated Raised Fist; its record is retained under `initial-development` and the installed policy evaluates all selections for held-card effects. Empirical IID aggregation, moment-based progression and incomplete tag/boss coverage remain documented approximations. See [model and controls](../../../docs/buyer-connections.md).

No win/loss improvements are claimed. Original benchmark outputs are retained separately; the new benchmark output is `Buyer/results/d0000000-d0000019-connections-v2`.
