# Auditoria da entrega Buyer — 2026-10-27

## Escopo e inspeção

O diretório efetivo deste projeto é `bots/Derisor`; o caminho `bots/Domitor` informado pelo ambiente não existia. A ponte instalada está no projeto `capangas/derisor-bridge`. A inspeção precedeu as alterações: `Buyer/purchase.py` tinha 11 linhas, importava `requests`, classificava descrições por palavras, tentava subtrair uma lista do número de slots e não retornava resultado. Não havia chamadas a `make_buylist` no repositório. A assinatura foi mantida e passou a retornar planos; `analyze_shop` oferece o relatório completo.

Foram examinados recursivamente os dados de 150 Jokers, 22 Tarôs, 12 Planetas, 18 Espectrais, edições, encantamentos, selos e vouchers, os contratos da ponte, o catálogo pairplay, a FFI e os testes existentes. O motor de pontuação/decisão de blinds foi reutilizado. Os dados JSON continuam sendo metadados; não se inferem fórmulas por palavras da descrição.

## Evidências e mudanças

| Área | Arquivos principais | Resultado |
| --- | --- | --- |
| Entrada e ranking | `Buyer/purchase.py`, `Buyer/__main__.py` | Compra, troca, pares limitados e economizar; sem ações reais |
| Modelo | `Buyer/model.py`, `Buyer/evaluate.py` | Aplicações imutáveis, cenários públicos, eventos e economia |
| Probabilidades | `Buyer/probability.py` | Pools por origem, hipergeométrica, mãos selecionáveis, incerteza |
| Persistência | `Buyer/history.py`, `pairplay/__main__.py` | Pontos reais por mão, versões e mediana/MAD; conselho de loja opt-in |
| Dados | `human_data/buyer/{rules,synergies,coverage}.json` | Regras explícitas, 41 relações consultáveis, cobertura integral declarada |
| Fachada nativa | `derrisor_api.{c,h}`, `derrisor.py` | Consulta de classificação por subconjuntos usando o classificador existente |
| Metadados | `decision.{c,h}` | Exposição de processamentos e posições já pontuadas, sem alterar prioridades/fórmulas |
| Ponte externa | `bridge.lua`, `engine_adapter.py`, novo teste | Composição pública, pools, reset, economia e transporte de novos perfis |

A API anterior não oferecia composição completa com encantamentos/selos/edições/permanentes, pools elegíveis, pesos reais da loja ou recursos da próxima rodada. Não seria correto preencher esses campos a partir apenas da mão atual ou do baralho restante. A ponte Lua acrescenta `shop_analysis` com escopo público e sem ordem de compra. O código deve ser recarregado ao iniciar o jogo; snapshots antigos continuam legíveis pelo fluxo de blinds, mas o Buyer informa ausência de dados.

Dois erros de projeção encontrados pelos controles foram corrigidos: restos de descartes/mãos não substituem contadores de reset; cartas de Vidro não pontuadas não podem quebrar. O marcador `blind_on_deck`, atualizado pela UI depois da loja, também não é assumido como próximo alvo na loja: usam-se os estados públicos de conclusão/pulo. Aumento de revenda de Egg, perda de tamanho da mão ao vender Juggler, remoção do desconto ao vender Astronomer e ativação de Glass Joker por Hanged Man possuem regressões próprias.

## ×Mult e cobertura real

Há **91 mapeamentos de pontuação atual ou efeitos parciais e 59 Jokers excluídos**, entre 150. Isso não significa 91 simulações completas de todos os efeitos durante uma run. [coverage.json](../human_data/buyer/coverage.json) lista cada nome, tipo de suporte, campos observados, eventos e limitação. Efeitos neutros de recursos/geração são identificados como parciais. Não há alegação de cobertura universal.

×Mult calculado no C, conforme condições e valores disponíveis:

- Constante: Cavendish; fatores observados de Ramen, Throwback, Madness, Campfire e Glass Joker.
- Condicional por mão: The Duo, The Trio, The Family, The Order, The Tribe, Acrobat.
- Por carta/posição: Baron, Photograph, Triboulet, Blackboard, Seeing Double e Joker Stencil.
- Acumuladores/deck: Hologram, Constellation, Steel Joker e Driver's License.
- Cópias/ordem: Blueprint e Brainstorm usam o mecanismo nativo; seu ganho é contrafactual, não uma relação com bônus fixo.

Ramen degrada por cartas descartadas; Madness cresce em não-boss e destrói outro coringa legal; Campfire cresce por venda e reinicia após boss; Glass cresce por Vidro destruído; Steel/License consultam o baralho completo. Throwback exige o ×Mult atual observado, inclusive skips anteriores; não se simula uma decisão futura de Skip. Hologram/Constellation só crescem por compras/eventos efetivamente modelados. Outros crescimentos permanecem no valor atual, com aviso.

Exclusões explícitas prioritárias: Bloodstone (dependência aleatória correlacionada por carta), The Idol (conjunção rank/naipe), Ancient (×Mult por naipe), Vampire (remoção de encantamento antes da pontuação), Lucky Cat (crescimento correlacionado com Lucky), Obelisk (histórico/reset), Card Sharp (repetição na rodada), Loyalty Card (contador), Flower Pot (conjunção de quatro naipes) e Baseball Card (fase entre raridades). As demais exclusões têm motivo individual no JSON: ausência de modelo nativo verificado.

Os 22 Tarôs têm probabilidade elegível; **17** têm transformação/caixa modelado. Fool, High Priestess, Emperor, Wheel of Fortune e Judgement não recebem valor de compra por falta de modelo de geração/aleatoriedade/duplicação. Os 12 Planetas usam os incrementos existentes no C. Espectrais podem ter probabilidades por origem, mas não recebem valor marginal de compra nesta entrega. Vouchers valorizados: Seed Money e Money Tree; outros ficam explicitamente excluídos. Pesos de vouchers já possuídos são lidos mesmo sem existir modelo de compra daquele voucher.

## Regras e matemática verificadas

O arquivo instalado `Balatro.exe` contém o Lua **1.0.1o-FULL**. Os controles executam funções reais de `get_current_pool`, `get_blind_amount`, `Card:apply_to_run` e os testes anteriores de `Card:calculate_joker`; não validam apenas uma cópia dos números implementados. Foram conferidos pesos Merchant 9.6/Tycoon 32, ranks repetidos, condições, fases e juros antes dos pagamentos. [Fórmulas](buyer-math.pt-BR.md) descrevem variáveis, unidades, fontes e limites; [arquitetura](../Buyer/README.pt-BR.md) descreve contratos e fluxo.

Referências solicitadas para comparação: [The Shop](https://balatrogame.fandom.com/wiki/The_Shop), [Jokers](https://balatrogame.fandom.com/wiki/Jokers), [Planet Cards](https://balatrogame.fandom.com/wiki/Planet_Cards). Esses endereços retornaram HTTP 402 durante a pesquisa. Não foram usados como evidência dos valores; a fonte verificável foi o jogo instalado. Código proprietário extraído para inspeção não foi incluído no projeto.

## Comparação, economia e histórico

A fronteira de Pareto e a prioridade lexicográfica usam sobrevivência imediata conservadora, utilidade de margem no horizonte, patrimônio liquidável e caixa. Não há fator mágico dólar/Chip. Economizar participa dos mesmos cenários. Horizonte padrão: até quatro rodadas, limitado pela Ante final 8 e pelos tipos de blind restantes; pontuação futura de boss é cenário padrão, sem supor regra/identidade desconhecida. Os intervalos não são probabilidades calibradas de vitória da run.

Histórico padrão: `Buyer/results/performance.json`, configurável por `--performance-history`/`--history`, fora de `.build` para sobreviver a `make clean`. Guarda eventos globais e janelas por SHA da configuração. Só delta confirmado de uma mão produz amostra. Lacunas ficam registradas; menos de três amostras informa histórico insuficiente. Mediana/MAD e margem `mediana*mãos/alvo−1` são diagnósticos separados da simulação.

## Validação e limites restantes

Registros, resultados numéricos, proveniência e benchmark: [tests/results/buyer-2026-10-27](../tests/results/buyer-2026-10-27/verification.json). Testes matemáticos incluem os produtos 6000/12000/7500, correlação dos Family, planos negativos/eternos, planeta, economia, progressão, cópias, transformação que favorece Pair e prejudica Straight, oito cartas e histórico. Testes de política não são provas de ótimo ou de taxa de vitória.

O benchmark usa três processos novos por tamanho de baralho, 8 amostras de cenário, 32 de formação, quatro rodadas e oito pares candidatos. Os casos de 52/80/104 cartas repetiram o mesmo hash de resultado; tempos e RSS são registrados integralmente. Resultados são projeções condicionais e não confrontos com agentes nem partidas ao vivo.

A API local `127.0.0.1:8765` recusou conexão na verificação final de disponibilidade. Portanto **não foi executado teste real de loja/compra no jogo**. A ponte foi validada com a FFI C real, fixtures e o Lua instalado. A entrega não anuncia funcionamento ao vivo sem essa etapa.

Limitações materiais: regras futuras de boss, correlações aleatórias ausentes, criação de cartas/itens, renda não garantida, valores de compras futuras, otimização global de Tarôs/ordens, inflação/reprecificação de compras e maioria dos vouchers. Histórico recente ainda não calibra o forecast. Dois itens não esgotam combinações maiores; a segunda compra do par não enumera uma nova venda adicional. Orçamentos podem excluir planos. Interesses de cap não padrão/mods precisam de validação própria. Skip tem somente interface, sem decisão.

Próximas melhorias justificadas por evidência: validar uma loja real após recarregar a ponte, coletar resultados para calibrar intervalos/urgência, acrescentar fases nativas atualmente excluídas e regras públicas de boss, e comparar a política com controles de compra especializados em um protocolo reproduzível. Isso fica separado do funcionamento já testado do avaliador.
