# Live hover regression fixtures / Capturas reais de hover

The `hover_*.png` files preserve the unscaled screen band `y=180:447` from Balatro captures
at 1366 × 768. Tests restore the original origin on a blank frame; production
code does not use fixture names or expected values. Original full frames and
their SHA-256 hashes remain in the recordings below.

Os arquivos `hover_*.png` preservam a faixa original `y=180:447`, sem redimensionar. Os testes
restauram a posição original em uma imagem vazia; o código de produção não usa
os nomes nem os valores esperados dos fixtures. Os registros mantêm as imagens
completas e seus hashes SHA-256.

| Fixture | Original recording / Registro original | Expected evidence / Evidência esperada |
| --- | --- | --- |
| `hover_lucky.png` | `HS/scenarios/live/20261020-152220/00005-card-4.png` | 9♦, 9 chips, Lucky |
| `hover_red_seal.png` | `HS/scenarios/live/20261020-152220/00006-card-5.png` | 5♥, Red Seal even when rank/chips are clear |
| `hover_spare_trousers.png` | `HS/scenarios/live/20261020-152220/00013-joker-4.png` | Current +0 Mult despite truncated whole-panel OCR |
| `hover_three_spades.png` | `HS/scenarios/live/20261020-152220/00009-card-8.png` | Focused title confirms 3♠ |
| `hover_stone_red_seal.png` | `HS/scenarios/live/20261020-153022/00026-card-5.png` | Rankless Stone, +50 chips, Red Seal |
| `hover_nine_spades.png` | `HS/scenarios/live/20261020-154329/00004-card-3.png` | Blue font glyphs confirm +9 chips despite unreadable text OCR |
| `hook_discards_four.png` | `HS/scenarios/live/20261020-154958/00001-screen.png`, crop `(286,522,332,565)` | 4 discard charges; orange frame must not become a digit |
| `hook_use_button.png` | `HS/scenarios/live/20261020-155456/00019-consumable-selected.png`, crop `(980,0,1260,200)` | Enabled Use beside green Sell; tests also remove Use and require rejection |
| `hook_score_462.png` | `HS/scenarios/live/20261020-160933/00113-screen.png`, crop `(212,284,335,329)` | Score 462 after Lucky triggered; generic OCR omitted the middle digit |
| `hover_ice_cream.png` | `HS/scenarios/live/20261020-163521/00011-joker-2.png` | Current +100 Chips, -5 per hand, and Holographic +10 Mult remain distinct |

Run / Executar: `venv/bin/python -m unittest view.tests.test_tooltips`.
