# Verificação do grafo contextual — 2026-10-29

- Suíte principal: 232 testes, 3 ignorados (controles que exigem o jogo/LuaJIT instalado no caminho de referência).
- Contratos HTTP ativos: 23 testes. C: cenários, API, polinômios e Verdant Leaf passaram.
- ASan/UBSan: 10 controles de descarte/regressão, sem erros detectados.
- Firefox: carregamento, duas seleções com Shift, ranking conjunto, abas, imagens e gravação/recompilação via HTTP.
- As pontuações atuais dos 48 snapshots visíveis da segunda partida e suas ações de vitória certa permanecem verificadas. Descartes podem mudar; isso não prova uma nova vitória.

## Tempo

`python3 -m tests.context_graph_benchmark` compara **o mesmo horizonte de 24 blinds**, 52 cartas, oito distribuições atuais e cinco coringas, com/sem reutilização. Três repetições por modo. Medianas: 0.613149 s e 0.263982 s; razão 2.32×. Chamadas/ações C: 43776 → 8782. As previsões comparadas são iguais. Não é comparação direta com o antigo horizonte de quatro rodadas, nem ganho demonstrado de taxa de vitória.

`benchmark.json` conserva parâmetros, plataforma, tempos, contagens e previsões. `verification.json` registra fontes/hashes. Os logs de testes contêm partidas simuladas por mocks; nenhuma ação foi enviada ao Balatro. A imagem `graph-editor.png` vem do cenário padrão do editor, não de uma partida.
