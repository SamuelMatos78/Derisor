# The Window / Verdant Leaf — correções de 2026-10-28

[English](README.md) · [Regras, limites e execução](../../../docs/window-leaf.pt-BR.md)

## Diagnóstico da pasta final 02

Fontes: `Buyer/results/d0000000-d000002`. D0000000 perdeu na The Window, Ante 4, com **9.864 / 10.000**. D0000001 chegou à Verdant Leaf, Ante 8, e terminou como **agent_error**, sem vitória/derrota registrada nessa run. Os resultados foram preservados; nenhuma tentativa antiga foi convertida em vitória.

Na Window, 2.646, 2.863, 2.357 e 1.998 eram simultaneamente as previsões nativas e as pontuações observadas. O erro era de elegibilidade: Splash incluía Diamonds debuffados no conjunto pontuante; Raised Fist protegia os demais retidos. Sem cartas no conjunto considerado seguro, o bot jogou a última mão por 1.998, faltando 2.134 e ainda tendo um descarte.

O vetor corrigido descarta os dois Diamonds (`hand:187`, `hand:172`). Uma integração offline sobre as 351 reposições possíveis sem reposição no histograma público encontrou 337 pares com jogada vencedora no C: **96.01%**, condicionais ao modelo e a uma compra uniforme. Isso não consulta a sequência real de compra nem prova que a run teria vencido. O diagnóstico completo levou 10.108 s / 18288 KiB; ele não roda no jogador ao vivo.

Na Leaf, o bloqueio era a ausência do contrato de venda na blind. O C agora projeta a recuperação dos efeitos após uma venda legal. No vetor gravado escolhe **Swashbuckler, $2**, com projeção de 11.890 pontos na mão atual após a preparação. É o melhor piso entre as vendas avaliadas, não uma prova de ótima sobrevivência futura. A política nova pode desativar Leaf quando a mão debuffada não satisfaz o orçamento por mão restante; essa preparação recupera também efeitos de cartas seguintes. Essa é uma regra contextual nova para um cenário antes rejeitado, e não um ajuste global do grafo.

A API envia somente a venda. O orquestrador espera remoção, crédito, `blind.disabled` e atualização das cartas antes de pedir outra decisão. Eternal e IDs não anunciados como legais ficam protegidos. O protocolo antigo é rejeitado antes de um novo benchmark. C, adaptador e callback Lua têm controles independentes.

## Preservação e validação

Todos os **49** passos de decisão anteriores à pausa da segunda partida mantiveram ação e avaliação: 48 casos visíveis nativos e um com cartas ocultas públicas. Os **31** arquivos de código/dados do Buyer, incluindo grafo compilado e biblioteca matemática, mantêm seus hashes. Nenhuma conexão ou peso de compra foi retunado para favorecer a primeira seed.

Passaram controles C, **205 testes Python do projeto** e **87 testes da ponte** instalados, sem skips. ASan/UBSan cobriu o motor, a API, a aplicação da regra Leaf e os controles existentes; o checkpoint Python dos sanitizers omitiu três testes HTTP pelo sandbox, cobertos pela execução normal instalada. Fontes anteriores e bibliotecas estão em `legacy/Buyer/2026-10-28-graph-v3-before-window-leaf`. Patches e hashes completos acompanham este relatório.

API e Balatro foram reiniciados a partir do menu. GETs confirmaram `connected`, perfil Derisor, todos os itens desbloqueados e `joker_sale_schema_version=1`. Não foram executadas vendas, descartes, compras ou novas runs no jogo nesta revisão. Os resultados reais novos ainda precisam ser medidos.

## Reproduzir

Da raiz, sem comunicação com o jogo:

```sh
python3 tests/results/window-leaf-2026-10-28/replay_failures.py --root . --opportunity --output /tmp/window-leaf.json
python3 -m unittest -v tests.test_window_leaf
```

Para uma série nova a partir do menu, sem misturar versões:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-window-leaf
```

Para continuar uma partida manualmente iniciada com compras e jogadas automáticas:

```sh
python -u -m pairplay --live --auto-buy --record Buyer/results/window-leaf-debug/events.jsonl
```
