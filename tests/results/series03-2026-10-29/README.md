# Series 03 revision — 2026-10-29

[Full audit and limits](../../../docs/series03.md). Original benchmark files are unchanged. The installed project passed its native controls and 213 Python tests; the installed bridge passed 90 tests, without skips. Native ASan/UBSan and FFI UBSan checks passed (three HTTP tests skipped only inside the sanitizer sandbox).

`replay.py` performs offline public-input evaluations of Investment, Negative and a revealed Tarot pack, then compares all 54 native decisions in the winning run. `replay.json` records the results, runtime and process peak RSS. This is regression evidence, not a new game win. No live gameplay actions were executed.

```sh
python3 tests/results/series03-2026-10-29/replay.py --root . --output /tmp/series03-replay.json
```

See `verification.json`, source patch, original-result hashes and test logs. Rollback inputs are in `legacy/Buyer/2026-10-29-series03-before-rewards`. Unsupported Flint/Mouth states, random Tarots and additional tags remain explicitly documented.
