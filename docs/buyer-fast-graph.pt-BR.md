# Aceleração exata do grafo do Buyer (graph-v3)

[English](buyer-fast-graph.md)

O modelo e a política ativos continuam sendo **graph-v3**. Esta implementação recupera a aceleração do trabalho chamado “rapid/fast graph” sem reativar as mudanças de política do antigo `graph-fast`. `graph-fast` não é uma opção válida no CLI ativo.

## O que foi acelerado

- `PriorityCache` guarda resultados das funções existentes `priority()` e `pair_priority()` enquanto a análise da loja usa os mesmos dados. É memoização: os valores e os desempates permanecem os mesmos.
- As avaliações nativas C de alvos de Tarô em distribuições sintéticas independentes agora podem rodar em até quatro workers. Os resultados são recolhidos na ordem determinística original antes de passar pelo mesmo processamento de resposta.
- A contabilidade do limite de chamadas nativas foi protegida contra concorrência. A chamada ao motor C e suas políticas não foram alteradas.

A geração de candidatos e combinações, a avaliação C, o comparador lexicográfico `_key`, as prioridades, os pesos, as regras de elegibilidade e o resultado escolhido continuam graph-v3. Não há expansão de estados sucessores nem remoção de candidatos por essa otimização.

## Reproduzir

Na raiz do Derisor:

```sh
make buyer-graph .build/libbuyergraph.so
python3 -m unittest -v tests.test_buyer_fast_equivalence
python3 -m Buyer --state tests/fixtures/buyer-shop.json
python3 -u -m pairplay --live --auto-buy --buyer-model graph-v3 --buyer-debug
```

O último comando é para execução ao vivo e requer a ponte conectada e uma partida ativa. O teste de equivalência não controla o jogo.

## Validação e limites

`tests.test_buyer_fast_equivalence` analisa a mesma fixture com um e quatro workers e exige igualdade do relatório completo, incluindo a recomendação. A execução atual passou.

Na medição local desta fixture, a execução serial anterior levou 5,29 s. Três execuções paralelas levaram 2,583 s, 2,574 s e 2,523 s (mediana de 2,574 s), cerca de 2,05× mais rápido nesse caso. Esse resultado é de uma única loja sintética; não promete o mesmo ganho em outras lojas ou numa run completa. Ainda não há uma medição de memória nem benchmark de vitórias de partidas para esta otimização.

