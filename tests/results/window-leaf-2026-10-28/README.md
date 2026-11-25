# The Window / Verdant Leaf corrections — 2026-10-28

[Português: complete evidence and commands](README.pt-BR.md) · [Policy and limits](../../../docs/window-leaf.md)

The observed series is `Buyer/results/d0000000-d000002`. The first run lost at The Window, Ante 4, 9,864/10,000 points. The second stopped with an agent error at Verdant Leaf, Ante 8; no win/loss outcome was recorded for it. Original records remain immutable.

All four Window scoring forecasts matched actual awards. The failed vector was an eligibility conflict: Splash classified debuffed cards as scoring and Raised Fist protected retained cards, suppressing every discard candidate. The last hand was a certain loss with a legal discard remaining. The narrow native correction redraws the two debuffed Diamonds. Offline public-pool integration found 337 winning pairs among 351 possible two-card replacements (96.01%, conditional on the native model and a uniform draw without replacement). No actual hidden draw sequence, RNG or seed was read; no live win is claimed.

Leaf now has a conditional native sale projection and a legal API sale path. Below the existing per-hand budget, the new contextual policy chooses a legal Joker sale by recovered current-play probability, floor and expected points. The recorded vector chooses Swashbuckler, $2, projecting 11,890 after preparation. This local policy is not a proof of full-run optimality. Orchestration waits for removal, credit, disabled blind and refreshed card effects before asking for another action.

All 49 earlier second-run decisions/evaluations are preserved. Buyer strategy sources, data, compiled graph and probability library are unchanged by hash. Native controls, 205 installed project tests, 87 bridge tests and ASan/UBSan controls passed; sanitizer sandbox scope is specified in provenance. Source patches and an exact frozen Legacy copy are included/referenced.

API/game were reloaded from MENU, and real GETs confirm connection plus sale-schema support. No new live gameplay actions or seeded runs were executed. Use a new output directory, `Buyer/results/d0000000-d0000019-window-leaf`, for future comparisons.
