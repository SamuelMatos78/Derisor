# Buyer: grafo compilado, ante e ordem de pontuação

O padrão é `graph-v3`. A versão observada nos primeiros testes está preservada em `legacy/Buyer/2026-10-28-connections-v2`, incluindo fontes, dados, ponte e biblioteca C. Os resultados antigos continuam em `Buyer/results/d0000000-d000001`; não retome essa série com fontes novas.

## O que é compilado

`python -m Buyer.build_graph` lê o catálogo de coringas/consumíveis, relações, eventos e tabelas de antes em `human_data/`. Gera `human_data/buyer/generated/graph.json` e `rounds.h`: 202 itens, 4.026 ligações direcionadas e 19.437 monômios de contagem. O artefato registra hashes dos dados, compilador e avaliador. `make` atualiza o artefato quando suas entradas mudam e compila `.build/libbuyergraph.so`; um artefato incompatível produz erro explícito.

Em runtime são substituídos valores públicos: ante, alvo, níveis, composição do baralho, recursos, preços, saldo, contadores, valores atuais dos coringas e distribuições de pontos calculadas pelo C. As relações pré-compiladas priorizam candidatos e combinações. Eventos persistentes usam `valor atual + incremento × eventos esperados`. A cobertura acompanha `pontos nativos × mãos disponíveis / alvo da ante`; não há peso fixo dizendo que um coringa é forte ou fraco. Crescimento e decadência usam os valores observados: Popcorn perde Mult; Runner e Spare Trousers acumulam conforme ativações projetadas. A janela de projeção continua configurável e limitada por `max_rounds`.

Para até dez categorias de pontos e seis mãos, o grafo calcula exatamente a probabilidade **do modelo IID existente** por contagens multinomiais:

`P(S_k ≥ T) = Σ [k! / ∏n_i!] × ∏p_i^n_i`, somando contagens com `Σn_i=k` e `Σn_i × score_i ≥ T`.

Não é necessário percorrer as ordens desses resultados. Com pontos não negativos, a renda por mãos restantes deriva de `E[mãos restantes] = Σ(k=1..H−1) P(S_k ≥ T)`; mãos usadas são `H − E[mãos restantes]`. A fórmula de pontos médios usa a mesma regra de parada da convolução anterior. Dimensões maiores continuam na convolução empírica anterior, com contador explícito; não se descarta massa.

Isso não torna as mãos reais independentes: descartes, evolução dentro da blind e compra sem reposição continuam fontes de erro do modelo. Probabilidades calculadas não são taxas calibradas de vitória da run. A pontuação de ações e efeitos dependentes das cartas atuais continua sendo calculada pelo motor C. A compilação remove trabalho matemático repetido; lojas complexas ainda podem exigir muitas consultas de pontuação.

## Skip e prioridade

O Skip utiliza os mesmos gráficos de pontos/probabilidade, recompensas visíveis, renda perdida e oportunidade de loja. A política `compiled-visible-reward-and-lost-shop-v2` substitui a simulação de trajetórias de descarte das blinds não jogadas pela agregação IID atual; `connections-v2` conserva o estimador anterior como controle. A comparação continua lexicográfica no ponto comum da próxima blind: sobrevivência condicional, utilidade e patrimônio. Boss não ganha um Skip artificial. Tags sem modelo permanecem excluídas. Consulte [cobertura e custos de loja](buyer-connections.pt-BR.md#skips).

Avaliação = pontos no C e substituição nas fórmulas. Prioridade = conexões e comparação lexicográfica existente. Supressão = entradas e seleções equivalentes, contagens em vez de sequências de resultados e reutilização de respostas. Não se alega ótimo global, novidade matemática ou melhora de vitória sem novas partidas.

## Ordem das cartas e confirmação das compras

`poker.c` já classifica sequências por presença dos ranks, independentemente da ordem. A busca de ações atuais em `decision.c` agora considera ordens de pontuação das mesmas cartas. Para operadores determinísticos `M → aM+b`, a comparação de operações adjacentes preserva a melhor ordem; papéis de primeira carta são comparados separadamente. Photograph/Four Fingers e casos fora dessas condições usam permutações das cartas atuais relevantes, até cinco cartas. As prioridades e fórmulas de pontuação permanecem as existentes.

A ponte aplica a ordem dos alvos nas posições das cartas jogadas antes do callback nativo, que ordena por `T.x`. As cartas retidas mantêm suas posições. As consultas antigas `drs_evaluate`/`drs_evaluate_many` continuam avaliando a ordem recebida; consultas opcionais `drs_evaluate_best`/`drs_evaluate_best_many` pedem a otimização nativa.

A falha D0000000 era uma confirmação prematura: Throwback aparecia possuído enquanto o débito de $6 ainda estava na fila do jogo. O executor agora aguarda item **e** saldo esperado; também aguarda o crédito de uma venda. O fixture `tests/fixtures/purchase-delayed-debit.json` conserva as revisões 127 ($6) e 128 ($0), para reproduzir o problema sem jogar.

## Executar e comparar

```sh
make buyer-graph all
python -u -m pairplay --live --auto-buy --record Buyer/results/graph-debug/events.jsonl
```

Salve e reabra Balatro para carregar o novo Lua antes de testar a ordem das cartas. A API também deve carregar a nova biblioteca do motor. `--buyer-model connections-v2` compara o estimador anterior na integração atual; o diretório Legacy preserva o código e a biblioteca originais. `--buyer-model legacy` seleciona o estimador de trajetórias mais antigo; `--no-skips` desabilita Skips.

Para uma série nova a partir do menu:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-graph-v3
```

`make check-all` inclui controles contra todas as 120 ordens de cinco cartas, caminhos IID ponderados independentes, fórmulas anteriores e confirmação do débito real registrado. Os hashes do novo benchmark incluem o grafo, sua biblioteca e o código nativo de probabilidade.
