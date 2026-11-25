# Revisão da série final 03 — 2026-10-29

[Análise, correções e limitações](../../../docs/series03.pt-BR.md).

- Histórico original preservado: uma vitória, quatro derrotas, duas interrupções de motor e uma execução incompleta.
- 122 deltas de pontuação verificáveis dentro dos intervalos previstos; Pedra não estava nas mãos avaliadas das derrotas.
- 213 testes Python do projeto e controles C passaram sem skips; 90 testes da ponte passaram sem skips. Sanitizadores nativos e FFI passaram; o sandbox omitiu três testes HTTP apenas na execução de sanitizadores.
- A reprodução de 54 decisões C da vencedora e as avaliações dos snapshots de Negative, Investment e pack constam em `replay.json`. Esse replay não executa ações no jogo.
- Os arquivos e hashes estão em `installed.json`, `original-results-sha256.json` e `verification.json`. A versão anterior está em `legacy/Buyer/2026-10-29-series03-before-rewards`.

```sh
python3 tests/results/series03-2026-10-29/replay.py --root . --output /tmp/series03-replay.json
```

The Flint, o caso sem ação suportada da The Mouth e os Tarôs aleatórios não modelados continuam documentados; não foram contados como derrotas nem corrigidos por adivinhação.
