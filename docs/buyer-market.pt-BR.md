# Buyer: reroll e packs

O modelo ativo é [graph-v3](buyer-graph.pt-BR.md). As fórmulas connections-v2 abaixo permanecem como referência de comparação.

O modelo ativo de respostas e suas aproximações estão em [connections-v2](buyer-connections.pt-BR.md). Use `--buyer-model legacy` para o avaliador anterior de trajetória.

O reroll é uma opção paga para revelar a fileira superior inteira. Não existe reserva obrigatória de juros, divisão do caixa por lojas restantes nem limite padrão de duas trocas. Preço observado, saldo, crédito, capacidade e interesse futuro entram nas configurações avaliadas. Um limite `max_rerolls_per_shop` só se aplica quando fornecido explicitamente pelo usuário.

## Ofertas conjuntas e comparação

Com informação pública I e q slots observados, uma oferta ordenada x tem probabilidade `P(x | I) = produto_j P(x_j | x_1,...,x_(j-1), I)`. Duplicatas são excluídas durante a geração, com as exceções de Showman e os fallbacks verificados do jogo. Os pesos publicados pela API já incluem vouchers comprados: não multiplicamos suas taxas outra vez. Cartas comuns/encantadas habilitadas por Magic Trick/Illusion e os Tarôs elegíveis entram como resultados, junto de Jokers, Planetas e Espectrais.

`F_R(s) = soma_x P(x | I) * F(π(x), pagar_reroll(s))`. π escolhe compras legais **depois** da revelação. Pode comprar vários itens, em ordens diferentes, e substituir coringas vendáveis; todo o conjunto usa o mesmo saldo e os mesmos slots. O mesmo planejador é aplicado à fileira já visível, evitando rerrolar repetidamente por comparar duas compras futuras com uma compra atual.

F mantém a comparação lexicográfica existente: chance de fechar a blind imediata, utilidade no horizonte, crescimento de pontos por mão enquanto há progressão, patrimônio e caixa terminal. Não converte dólares em fichas. Portanto vantagem estratégica prevista pode consumir dinheiro: `expected_total_spend`, `expected_sale_income`, `expected_net_spend`, `next_interest` e `terminal_cash` permitem conferir esse custo. Não é promessa de lucro financeiro ou vitória de run. O campo legado `surplus_reinvestment_gain` passou a registrar crescimento sem exigir excedente acima dos juros.

A projeção é de uma revelação paga e das compras suportadas em seguida. Packs e vouchers existentes não são regenerados. Vouchers e consumíveis fixos suportados permanecem opções; novas revelações pagas de packs são reavaliadas quando a próxima observação real chegar. Não se afirma uma política ótima de toda a sequência futura de lojas. O pontuador, a busca e as prioridades do motor C não foram alterados.

## Compra e escolhas de packs

`F_pack(s) = soma_x P_pack(x | I) * F(π_m(x), pagar_pack(s))`, com tamanho n e até m escolhas publicados no pack. Não se soma o benefício das n cartas nem se cobra cada escolha como outra compra. Depois de aberto, a decisão usa apenas cartas visíveis e `choices_left`; o custo já foi pago. Não há exigência de slot de consumível para usar imediatamente um Planeta/Tarô do pack.

Os 32 protótipos vanilla são dados em `human_data/buyer/market.json`. Buffoon usa Jokers e suas raridades/edições/stickers; Celestial usa Planetas e o primeiro slot de Telescope; Arcana usa Tarôs e a mistura de Omen Globe quando adquirido; Spectral usa seu pool e especiais; Standard gera ranks/naipes, encantamentos, edições e selos pela regra própria. Não há conteúdo pré-selecionado consultado antes da compra.

A mão-alvo de Arcana/Spectral é amostrada sinteticamente da composição pública disponível. Com o pack aberto, apenas cartas realmente visíveis podem ser alvos. Os alvos de efeitos suportados são escolhidos pelo C; duas cartas de Tarô compradas podem ser aplicadas em sequência na mão simulada. A ponte seleciona os IDs antes de validar o callback nativo do pack e restaura a seleção anterior se a operação for rejeitada.

## Exatidão, custos e limites

Espaços pequenos são enumerados; os demais usam layouts sintéticos IID com seed independente do jogo. `computation` no JSON configura 32 amostras, limite de enumeração 512 e orçamento de 80.000 chamadas nativas. São limites de cálculo, não regras de reserva financeira. Uma avaliação interrompida pelo orçamento é marcada indisponível, sem apresentar ótimo parcial.

Para a integração externa de probabilidades limitadas, `ε = sqrt(log(2/α)/(2N))`, limitado a um; α padrão 0,05. `offer_probability_error` e `offer_confidence_level` descrevem esse erro sob o modelo fixado. Quando layouts enumerados recebem mãos-alvo amostradas, usa-se o limite ponderado `ε = sqrt(log(2/α) * soma(w_i²) / 2)`, com pesos normalizados; um único sorteio por estrato não fornece erro padrão de pontos. Para layouts IID, o erro padrão usa sua dispersão. Esses diagnósticos não cobrem efeitos omitidos, regras futuras de bosses ou erro do modelo interno do baralho. Os intervalos do jogador e a integração das ofertas são registrados separadamente.

Efeitos ainda sem projeção podem ser recusados como escolhas, com motivo explícito: isso estima uma política suportada que pode deixar o item, sem declarar que seu efeito vale zero. Nem todos os Tarôs geradores, efeitos de Espectrais ou tags de loja têm modelo. Não se vende um item recém-obtido dentro do mesmo plano; compras/vendas de itens já possuídos são consideradas. Inflação segue excluída da simulação de revenda. Esses limites permanecem nos relatórios.

Os controles exatos incluem: alvo de 10% em dois slots dá 19% de pelo menos um encontro no caso independente declarado; o caso 0/1/2 upgrades produz 16/52/108 pontos e média 23,4; pack de cinco cartas com duas escolhas usa no máximo duas; preços e dinheiro são pagos uma única vez. Benchmarks de custo e replays não são evidência de aumento da taxa de vitória.

## Execução

```sh
python -u -m pairplay --live --auto-buy --record Buyer/results/live.jsonl
```

Reabra Balatro após instalar o Lua atualizado para ativar alvos de packs e os metadados de mercado. A API anuncia `shop_analysis.market_schema_version=1`. A entrada e a execução continuam pela API, sem OCR ou mouse. O [avaliador de Skips](buyer-connections.pt-BR.md#skips) compara recompensas visíveis com a loja perdida e a sobrevivência até a próxima loja; `--no-skips` o desativa.
