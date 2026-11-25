# Correções dos vetores The Window e Verdant Leaf

As observações vêm de `Buyer/results/d0000000-d000002`. A versão anterior está congelada em `legacy/Buyer/2026-10-28-graph-v3-before-window-leaf`, com fontes, dados, ponte e bibliotecas. As fórmulas de compra, conexões, prioridades do Buyer e seu grafo compilado permanecem iguais.

## The Window — D0000000

A partida perdeu na Ante 4 com 9.864 de 10.000 pontos. Os quatro valores previstos pelo C foram os realizados: 2.646, 2.863, 2.357 e 1.998. O vetor final tinha uma mão, um descarte, alvo restante 2.134 e dois Diamonds debuffados.

Splash inclui cartas na classificação de pontuação mesmo quando um debuff zera suas contribuições. Raised Fist fazia o filtro conservador proteger todas as cartas retidas. A combinação esvaziou o conjunto de descartes que o C considerava seguros. Assim, a rotina de última chance não chegou a usar o descarte restante e jogou uma mão com probabilidade nativa zero de fechar a blind.

O ajuste é restrito: com uma mão restante, probabilidade de fechamento zero, descarte e baralho disponíveis e nenhum descarte anteriormente elegível, cartas debuffadas podem entrar no descarte, mesmo classificadas como pontuantes. Não se muda a pontuação, o orçamento por mão nem as decisões já vencedoras. O vetor gravado passa a descartar `hand:187` e `hand:172`.

Um diagnóstico offline de todas as `C(27,2)=351` reposições possíveis no histograma público, sem consultar ordem de compra, seed ou RNG, encontrou 337 pares que permitem uma jogada vencedora no C. Os 96,01% são condicionais a esse único descarte, ao modelo C e à hipótese de compra uniforme sem reposição; não demonstram que a run teria vencido nem que a compra real seria uma dessas.

## Verdant Leaf — D0000001

A segunda partida chegou à Ante 8 e parou com `agent_error`, sem desfecho de vitória/derrota nessa run. O adaptador rejeitava a venda que remove o debuff da Verdant Leaf.

`GameState.joker_sale_clears_debuff` representa essa regra pública. Uma avaliação de venda de coringa restaura condicionalmente os efeitos das cartas e exclui o coringa vendido, usando o pontuador C existente. Enquanto a Leaf está ativa e a mão não satisfaz o orçamento por mão restante, o C pode escolher uma venda para desativá-la. Compara vendas por probabilidade de fechamento, piso de pontuação e pontuação esperada; preço maior não compensa pior pontuação recuperada. Sem venda legal, com Leaf desativada ou orçamento já atendido, a política normal continua. Essa política contextual não prova a melhor decisão de toda a run.

No vetor gravado, a escolha é Swashbuckler (`jokers:14042`, $2). A projeção do jogo atual após a venda é 11.890 pontos; vender o Blackboard de $4 produz uma projeção inferior. O valor é uma previsão da mão após a preparação, não pontos ganhos pela venda. A desativação recupera efeitos de cartas futuras também; a escolha permanece uma aproximação local.

O Lua anuncia `joker_sale_schema_version=1` e apenas IDs aprovados por `Card:can_sell_card`. A API traduz `SELL_JOKER` para `sell_item`. O orquestrador envia uma venda, aguarda remoção do coringa, crédito observado, `blind.disabled=true` e atualização do debuff das cartas, e então consulta novamente o C. A revisão antiga do Lua é rejeitada explicitamente, antes de iniciar um benchmark novo.

## Controles

As 49 decisões anteriores à parada da segunda partida são vetores de regressão: 48 completamente visíveis no C e uma sob o modelo de cartas ocultas na ponte. Ações e avaliações permanecem iguais. Os fontes/dados do Buyer e as bibliotecas de probabilidade são verificados por hash. Isso protege o comportamento observado; não garante resultados em novas compras aleatórias.

`tests/test_window_leaf.py` cobre os vetores reais, recursos ausentes, mãos vencedoras, Eternal, regra desativada e confirmação sem venda duplicada. `tests/c/leaf_checks.c` verifica a projeção sem mutação e a aplicação explícita da regra. Os testes da ponte cobrem o contrato antigo, a lista legal de vendas, o callback Lua e o caso oculto da segunda partida.

```sh
make check-all
make sanitize
```

Após instalar o Lua e recarregar a API, salve/reabra Balatro. Não retome a pasta antiga com fontes novas. Para uma série independente, a partir do menu:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-window-leaf
```
