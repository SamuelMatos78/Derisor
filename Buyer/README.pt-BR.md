# Buyer: avaliação marginal da loja

Padrão: **graph-v3**. Consulte [grafo compilado, ordem das cartas, controles e limites](../docs/buyer-graph.pt-BR.md). [Aceleração exata sem alterar decisões](../docs/buyer-fast-graph.pt-BR.md). O Buyer/Skip observado está em `legacy/Buyer/2026-10-28-connections-v2`. Compile com `make buyer-graph all`; recarregue a API e reabra Balatro para testar a nova ordem de pontuação.

[Correções Window / Leaf e regressões gravadas](../docs/window-leaf.pt-BR.md): grafo do Buyer preservado, descarte terminal de cartas debuffadas e venda nativa de coringa durante a blind.


[Raio X visual do grafo de compras e Skip](../human_data/buyer/GRAPH-EDITOR.pt-BR.md) · iniciar com `make graph-editor`.
[English](README.md) · [Fórmulas](../docs/buyer-math.pt-BR.md) · [Auditoria e cobertura](../docs/buyer-audit.pt-BR.md)

## Testar compras agressivas

```sh
python -m pairplay --observe --auto-buy --buyer-risk-profile aggressive
python -m Buyer --state snapshot.json --buyer-risk-profile aggressive
python -m pairplay.benchmark --buyer-risk-profile aggressive --output results/buyer-agressivo
```

O perfil `aggressive` exige pelo menos 70% de chance modelada de vencer a próxima blind após a compra ou escolha de pack. Permite ceder até 50 pontos percentuais em relação a SAVE, sempre respeitando o piso. Quando SAVE já atinge o piso, o valor líquido do grafo decide entre as opções elegíveis. O perfil multiplica por oito o peso das sinergias e por cinco o peso do crescimento, projeta o crescimento por até oito blinds e busca até oito pares de compras quando o snapshot não define outro limite. O peso do bônus bruto de pontos excedentes é zero. O relatório mostra o intervalo do modelo e o intervalo com margem amostral. Use `--live` para executar as compras.

Para ajustar a política, edite `human_data/buyer/policies.json` ou abra **Políticas de compra** no editor do grafo. O botão **Preencher perfil agressivo (70%)** carrega os valores para revisão e gravação. A CLI aplica os valores do perfil só naquela execução. Snapshots aceitam `buyer.risk_profile` e ajustes por execução em `buyer.strategy`.

- `safety.minimum_clear_probability` e `safety.maximum_clearance_loss` definem o piso e o orçamento de perda na Ante 1. Os campos `_per_ante` somam a variação a cada Ante seguinte, com resultado limitado a 0–100%. Por exemplo, perda máxima `0.10` com `maximum_clearance_loss_per_ante` `0.05` permite 10 pontos na Ante 1 e 20 na Ante 3.
- `safety.probability_basis` escolhe `model` para usar o limite inferior do modelo ou `confidence` para exigir também o limite com margem amostral. `safety.require_absolute_floor` exige o piso mesmo quando SAVE está abaixo dele.
- `valuation.synergy_weight`, `valuation.reinvestment_weight` e `growth.weight` ajustam a influência das ligações, dos pontos excedentes e do crescimento. No editor, o valor-base global e o ajuste de cada item têm seus próprios valores iniciais e incrementos por Ante. O preço pago continua vindo da oferta observada.

`make_buylist(state)` retorna planos legais ordenados, incluindo **economizar**, com ganho absoluto/relativo, substituições, custo, incerteza e recursos projetados. `analyze_shop(state)` acrescenta a referência sem compra, fronteira de Pareto, exclusões, probabilidades de geração, histórico e limites. A função anterior era um rascunho de classificação por palavras na descrição, sem retorno; a assinatura foi preservada.

A pontuação, classificação de mãos, ordem de cartas, cópias de coringas e decisões imediatas de jogo/descarte continuam no motor C existente. Python monta cenários limitados com a composição pública. Não atribui bônus fixo a categorias como ×Mult e não executa compras.

## Executar

Na raiz do Derisor, com Python 3.10+ e biblioteca padrão:

```sh
make
python3 -m Buyer --state tests/fixtures/buyer-shop.json
python3 -m Buyer --endpoint http://127.0.0.1:8765
python3 -m pairplay --live --stop-at-shop --shop-advice
```

O fixture permite testar sem jogo. `--endpoint` consulta um snapshot, sem enviar ações. `--shop-advice` imprime a avaliação quando encontra SHOP pronta. `--stop-at-shop` continua parando também em ROUND_EVAL: recolha o pagamento manualmente e execute novamente na loja. Por padrão, compras e transições continuam manuais. Para executar os planos e jogar no mesmo processo: `venv/bin/python -u -m pairplay --live --auto-buy`, com ponte conectada e partida iniciada. Consulte os [limites do executor](../pairplay/README.pt-BR.md#comprar-e-jogar-automaticamente).

A ponte Lua atualizada precisa ser carregada na inicialização do Balatro para publicar `state.shop_analysis`. Snapshots antigos sem composição completa retornam `insufficient_state` e economizar; conexão indisponível gera erro explícito. Não há fallback visual nem preenchimento de cartas, acumuladores ou preços desconhecidos.

## Estado e resultado

Aceita o envelope existente `{schema_version, state, ...}` ou um objeto explícito. Fatos necessários: dinheiro, coringas, baralho completo em `full_deck`/`shop_analysis.full_deck`, ofertas observadas e próximo alvo. Parâmetros ficam em `buyer`. O fixture mostra um exemplo integral. Valores atuais de coringas usam `pairplay.api_fields` e perfis tipados; preço e revenda vêm da observação.

A ponte fornece o multiconjunto público de **todas as cartas pertencentes à run**, com encantamentos, edições, selos e Chips permanentes, separado do conjunto disponível para compra do baralho. Não exporta IDs de instâncias nesse multiconjunto, sequência de cartas, RNG, seed interna ou identidade de bosses futuros. Omite o conjunto disponível quando há carta fechada na mão, evitando identificá-la por subtração. Os embaralhamentos do Buyer são cenários sintéticos da composição conhecida.

`formation_probabilities(pool, held=..., draws=...)` analisa mão atual e cartas disponíveis separadamente. `compare_deck_transform` exige `editable_card_ids`. Tarôs comprados na loja sem alvos disponíveis recebem uma política declarada de uso na primeira mão simulada; não podem modificar gratuitamente qualquer carta do baralho. Planetas são avaliados por alteração permanente dos níveis, usando os valores do C.

Cada plano informa `items` em ordem, `sell_ids`, `net_cost`, `delta_score`, `score_gain_ratio`, `delta_hand_probability`, `prediction` e `dominated`. Antes de um futuro executor comprar, ele deverá consultar novamente preço, IDs e ações legais da API. O executor opt-in do pairplay usa revisões e ações legais da API. Pode rerrolar e comprar packs pelo modelo conjunto; no menu de blinds, consulta a avaliação separada de Skips por recompensas visíveis.

## Organização

| Arquivo | Responsabilidade |
| --- | --- |
| `purchase.py` | Entrada compatível, candidatos limitados, Pareto e prioridade lexicográfica |
| `model.py` | Validação, propriedades observadas, cópias legais, mudanças no baralho e eventos |
| `evaluate.py` | Cenários com seed fixa, chamadas ao C, horizonte e economia |
| `probability.py` | Hipergeométrica, encontros, formação e geração por origem |
| `history.py` | Pontos reais por mão, janela por configuração, mediana e MAD |
| `human_data/buyer/*.json` | Regras verificadas, relações consultáveis e cobertura dos 150 coringas |

No C foram acrescentadas uma consulta de tipos possíveis e informações já calculadas: dinheiro garantido, processamentos por rank e posições pontuadas. Fórmulas e prioridades existentes foram preservadas. A extensão do adaptador apenas transporta propriedades observadas para os campos nativos.

## Limites configuráveis

Padrões do avaliador legado de trajetórias: 8 amostras de cenário, 32 de formação, até 4 rodadas e Ante final 8, 32 ofertas, 8 tentativas ordenadas de pares de itens, 20.000 decisões nativas, 8 reordenações sucessivas e enumeração exata quando há até 128 distribuições. Campos: `samples`, `formation_samples`, `max_rounds`, `final_ante`, `max_offers`, `max_pairs`, `max_native_calls`, `max_reorders`, `exact_limit`, `seed`, `gamma`, `confidence_alpha`. `future_targets` permite alvos positivos explícitos. Os padrões de desconto e confiança são 1 e .05. A seed é local e sintética.

Os intervalos quantificam erro amostral condicionado ao modelo; não são taxas calibradas de vitória da run. Bosses futuros usam cenários padrão de pontuação sem regras desconhecidas. Crescimento não representado fica congelado no valor observado. Coringas sem modelo confiável são excluídos, com motivo. O JSON de cobertura diferencia mapeamento de pontuação atual, efeitos parciais e ausência de suporte.

## Validar

```sh
make check-all
make sanitize
python3 -m unittest -v tests.test_buyer
python3 -m Buyer.benchmark --output /tmp/buyer-benchmark.json
# Na pasta da ponte:
DERRISOR_ROOT="/caminho/Derisor" python3 -m unittest discover -s tests -v
```

O benchmark mede custo, memória e repetibilidade, separadamente dos controles numéricos. Não comprova aumento de taxa de vitória ao vivo. `Buyer/skips.py` compara recompensas visíveis de Skip com lojas e renda perdidas. O relatório da loja continua sendo conselho; o pairplay executa um Skip legal após avaliação separada do menu de blinds. Consulte [connections-v2](../docs/buyer-connections.pt-BR.md) para tags suportadas e limites.

## Reroll e packs

O Buyer compara a fileira inteira, compras conjuntas com saldo compartilhado e os packs disponíveis. Não há reserva de juros obrigatória nem limite padrão de duas trocas. Os pesos reais já incorporam os vouchers possuídos. Packs são pagos uma vez e respeitam a quantidade de escolhas; apenas a fileira superior é renovada pelo reroll.

[Modelo, hipóteses, custos e limitações](../docs/buyer-market.pt-BR.md).

[Grafo contextual, descartes e limites](../docs/context-graph.pt-BR.md) · `python3 -m tests.context_graph_benchmark`
