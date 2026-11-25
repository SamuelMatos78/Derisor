# Compiled graph and current-card order — 2026-10-28

[Português: observations, limits and reproduction](README.pt-BR.md) · [Model and commands](../../../docs/buyer-graph.md)

D0000000 ended with an agent error, not a recorded loss: the game attached Throwback before its queued $6 debit, and the old executor planned using stale cash. A real public revision fixture now verifies that ownership and wallet debit must both be observed. Sale credits are also awaited. D0000001 lost at Ante 7 Big Blind, 26,560/52,500 points; 48 shop evaluations consumed 659.797 s of its 1,256.852 s. Existing results are preserved and belong to the previous version.

The previous Buyer/Skip, data, bridge, tests and native library are archived with verified fingerprints. The C straight classifier already ignores rank order and is unchanged. Current-action selection now optimizes scoring order for the same cards, preserving scoring formulas and priorities. Affine dominance and exhaustive relevant permutations are tested against all 120 current five-card orders. Lua applies payload order before native position sorting, preserving held-card positions; old Lua cannot silently ignore a new ordered action.

The generated graph contains 202 items, 4,026 directed edges and 19,437 count monomials. It substitutes public inputs into the existing IID probability model, event growth/decay and ante targets. Actual card-dependent scoring remains native. Native checks, 198 installed Python tests, 83 bridge tests and native ASan/UBSan checks passed; see provenance for the three local-HTTP tests skipped only in the sanitizer sandbox checkpoint.

The isolated probability kernel improved 17.4×, with maximum absolute difference 2.84e-14, over three cache-cleared batches. The complete shop took 4.041 s with graph-v3 versus 3.764 s with connections-v2 on the same native scorer, selecting the same pack. **No total shop-latency gain was established.** Complex development checkpoints remained 96–103 s; the reduced profile identifies native Tarot targeting as the largest individual cost. Negative observations are retained. No new game actions, seeded runs or win-rate claims are made.

The API was restarted and Balatro reopened from MENU; GET health/state confirms connection and `play_order_schema_version=1`. Use the new benchmark directory `Buyer/results/d0000000-d0000019-graph-v3`; source fingerprints prevent mixing versions. Public replay inputs, reports, checksums and source patches are included.
