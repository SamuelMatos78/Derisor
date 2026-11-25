# Price variations and reroll diagnostics — 2026-10-28

133 installed Python tests, native C controls and 76 Bridge tests passed. All 150 Joker prices and 52 consumable bases match the installed game. 480 modifier combinations match the actual Card:set_cost function. The native library is unchanged by this checkpoint. Source patches apply after the frozen hidden-card runtime; no game sources or save files are included.

Five controlled scenarios separate prices from the reserve gate: an $80 Ante-1 case has positive native benefit but is blocked by a $145 minimum; a later case rerolls and buys a $3 target, reduced to $2/$1/$0 by discounts/Astronomer. An unaltered archived $81 shop also recommends a $5 reroll. These are offline replays, not new live rerolls or evidence of higher run win rate. Full reports retain price distributions and native scenario results; replay.py reproduces them from a repository path and output directory.

Current offers always use their observed prices. The new public Lua pricing fields load next time Balatro opens; the current module uses a labelled vanilla reference derived from public vouchers. Budget thresholds are measured, not retuned. Search still values Planet targets only, and its first-slot and fixed-pool assumptions remain explicit.
