# Exact Buyer graph acceleration (graph-v3)

[Português](buyer-fast-graph.pt-BR.md)

The active model and policy remain **graph-v3**. This restores the speed work referred to as “rapid/fast graph” without reactivating policy changes from the old `graph-fast` implementation. `graph-fast` is not a valid choice in the active CLI.

## What is faster

- `PriorityCache` memoizes the existing `priority()` and `pair_priority()` results while a shop analysis uses the same inputs. It changes neither values nor tie-breaking.
- Native C evaluations of Tarot targets across independent synthetic deals can now run on up to four workers. Results are collected in their original deterministic order before the existing response processing runs.
- Native-call budget accounting is protected against concurrent workers. The C engine call and its policies are unchanged.

Candidate and combination generation, C evaluation, the lexicographic `_key` comparator, priorities, weights, eligibility rules, and the selected result remain graph-v3. This optimization neither expands successor states nor removes candidates.

## Reproduce

From the Derisor root:

```sh
make buyer-graph .build/libbuyergraph.so
python3 -m unittest -v tests.test_buyer_fast_equivalence
python3 -m Buyer --state tests/fixtures/buyer-shop.json
python3 -u -m pairplay --live --auto-buy --buyer-model graph-v3 --buyer-debug
```

The final command is for live play and requires a connected bridge and an active run. The equivalence test does not control the game.

## Validation and limits

`tests.test_buyer_fast_equivalence` analyzes the same fixture with one and four workers and requires equality of the complete report, including its recommendation. The current run passed.

In the local fixture measurement, the prior serial run took 5.29 s. Three parallel runs took 2.583 s, 2.574 s and 2.523 s (2.574 s median), about 2.05× faster for this case. This is one synthetic shop, not a promise for other shops or a complete run. Memory has not been measured, and this optimization has no full-run win-rate benchmark yet.

