# Grafo compilado e ordem das cartas — 2026-10-28

[English](README.md) · [Modelo e comandos](../../../docs/buyer-graph.pt-BR.md)

## Partidas observadas

A seed D0000000 terminou como **agent_error**, sem derrota registrada: na Ante 2, Throwback foi anexado antes do débito de $6. O comprador confirmou cedo, usou o saldo antigo e tentou abrir um pack que a API já não anunciava como comprável. O fixture `tests/fixtures/purchase-delayed-debit.json` mantém as revisões públicas 127 ($6) e 128 ($0). Compras agora aguardam item e débito; vendas aguardam o crédito.

A segunda partida, D0000001, chegou à Ante 7 e perdeu na Big Blind com **26.560 / 52.500** pontos. Registrou 35 plays, sete descartes, 30 compras, três rerolls, 15 escolhas de pack e um Skip, em 1.256,852 s. As 48 avaliações de loja somaram 659,797 s. Esses resultados pertencem à versão anterior e não medem o grafo novo. A série antiga, incluindo a terceira perda e a quarta tentativa interrompida, permanece intacta; não retome essa pasta com fontes novas.

## Implementação e testes

`legacy/Buyer/2026-10-28-connections-v2` preserva código, dados, ponte, testes, fixtures e biblioteca anterior, com hashes verificados. `poker.c` já classificava sequências por presença de ranks; permanece intacto. A alteração em `decision.c` compara ordens das mesmas cartas, mantendo fórmulas e prioridades. Uma supressão por operadores afins usa o próprio processamento C; papéis de primeira carta são comparados e Photograph/Four Fingers conservam permutações relevantes. Controles independentes comparam todas as 120 ordens de cinco cartas.

O compilador gera 202 itens, 4.026 ligações e 19.437 monômios. Runtime substitui observações em fórmulas de ante, eventos, renda e probabilidade. A pontuação dependente da mão continua no C. O grafo de probabilidades é exato **sob o modelo IID existente**, até dez categorias/seis mãos; casos maiores conservam a convolução anterior. Descartes, dependência entre mãos e progressão por momentos continuam limitações estruturais, não probabilidades calibradas de vitória.

Passaram controles C e **198 testes Python do projeto**, **83 testes da ponte**, ASan/UBSan do motor/API e as 60 dimensões do grafo. Os testes normais instalados não tiveram skips. No checkpoint dos sanitizers, três testes HTTP foram omitidos pelo sandbox; o registro normal instalado os cobre. A ponte Lua foi testada contra um callback que ordena por posição física e mantém as cartas retidas fixas. O adaptador rejeita ordem nova se o Lua antigo ainda não anunciar suporte.

## Tempo e qualidade

No cálculo isolado de 30 probabilidades, as medianas foram 0.013262 s (convolução anterior) e 0.000763 s (grafo), **17.4×** de ganho. Diferença numérica máxima: 2.84e-14. Bibliotecas foram carregadas antes da medição e o cache foi esvaziado por lote; há três repetições.

Na loja real reproduzida, graph-v3 levou **4.041 s / 29952 KiB**, contra **3.764 s / 29080 KiB** do controle connections-v2 com o mesmo C. Ambos escolheram `open_pack` em `boosters:3986` e fizeram 29.652 avaliações nativas. **Não houve ganho demonstrado no tempo total dessa compra.** Uma amostra por modelo não permite atribuir a diferença ao grafo. Checkpoints da loja complexa levaram 96–103 s, próximos do orçamento de um milhão de avaliações: o custo continua material. O perfil reduzido aponta o C escolhendo alvos de Tarô como maior custo individual; não foi substituído por um segundo motor Python para produzir um ganho artificial.

As medições negativas e os perfis foram preservados. Não foram jogadas novas partidas nem executadas compras ou Skips nesta revisão; não há alegação de melhor taxa de vitória.

## Estado da entrega e reprodução

A API foi reiniciada e o jogo reaberto a partir do menu. GETs confirmam `connected`, perfil Derisor e `play_order_schema_version=1`. Para jogar/comprar:

```sh
python -u -m pairplay --live --auto-buy --record Buyer/results/graph-debug/events.jsonl
```

Continue/inicie a partida para esse comando. Para a série nova, a partir do menu:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-graph-v3
```

Reproduza o cálculo completo sem conectar ao jogo, da raiz:

```sh
python3 tests/results/graph-2026-10-28/replay.py --root . --input tests/results/graph-2026-10-28/shop-input.json --model graph-v3 --output /tmp/shop-graph
python3 tests/results/graph-2026-10-28/replay.py --root . --input tests/results/graph-2026-10-28/shop-input.json --model connections-v2 --output /tmp/shop-control
```

`--buyer-model connections-v2` e `--no-skips` são controles da integração atual. A cópia Legacy contém a implementação original completa. `make buyer-graph all` recompila os artefatos após alterações nos dados. Os patches completos, hashes, relatórios, snapshots públicos e limites estão nesta pasta.
