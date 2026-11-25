# Buyer: conexões, probabilidades e Skips

O modelo ativo é [graph-v3](buyer-graph.pt-BR.md). As fórmulas connections-v2 abaixo permanecem como referência de comparação.

O padrão agora é `connections-v2`. O Buyer anterior foi congelado em `legacy/Buyer/2026-10-28-joint-market-v1`, com fontes, JSONs, testes e hashes. A série original em `Buyer/results/d0000000-d0000019` permanece intacta. Os algoritmos estratégicos C e `derrisor.py` permanecem intactos. Somente `derrisor_api.c/.h` recebem consultas opcionais em lote, para classificação e pontuação de ações atuais por arrays numéricos. Elas chamam as funções C existentes e não executam ações. O ABI 1 e as consultas individuais permanecem compatíveis.

## Avaliação, prioridade e supressão

`Buyer/connections.py` conecta itens, padrões de mão e recursos públicos: Baron/Mime/Kings, Blueprint/vizinhos, Constellation/Planets, Hologram/cartas adicionadas, Chips/Mult e outros vínculos declarados. Essas conexões ordenam avaliações e pares candidatos. Não somam bônus artificiais à pontuação.

`Buyer/response.py` consulta o pontuador C em mãos sintéticas do baralho público atual. Reutiliza respostas com os mesmos campos nativos, mantendo dinheiro quando há Bull/Bootstraps e outros efeitos monetários. Compras equivalentes não repetem toda a trajetória de blinds. Uma carta nova é integrada com probabilidade de inclusão `h/(N+1)`, usando estratos de mãos com e sem essa carta.

A prioridade final continua lexicográfica: sobrevivência condicional, utilidade das blinds, ganho de pontos por mão enquanto houver progressão, patrimônio e caixa. Dólares não são convertidos em Chips por um peso arbitrário. O reroll usa todos os slots superiores observados, o orçamento compartilhado e as taxas reais já modificadas por vouchers. Packs e vouchers não são renovados.

A supressão reutiliza entradas nativas e mãos atuais equivalentes. A classificação C permite agrupar seleções com o mesmo tipo, as mesmas cartas pontuadas, o mesmo número de cartas jogadas e as mesmas cartas especiais retidas. Esse agrupamento só é habilitado para uma lista auditada de efeitos; efeitos de cartas retidas e padrões não representados usam todas as seleções. `buyer.selection_suppression=false` fornece o controle sem esse agrupamento; `buyer.batch_transport=false` usa o transporte individual anterior. Uma fronteira de Pareto por tipo de mão é compartilhada apenas na família determinística de Chips/Mult constantes, sem efeitos de carta que somem Mult ou introduzam sorte. Nesse caso, as coordenadas Chips, Mult e dinheiro garantido preservam monotonicidade. Efeitos de cartas na mão, ranks, naipes, cópia e outras dependências avaliam **todas as seleções atuais**. Uma ablação detectou subestimação do Raised Fist na versão preliminar de três ações por tipo; essa redução foi removida. `buyer.response_portfolio=false` desativa a fronteira especializada; `buyer.response_cache=false` desativa a reutilização; `buyer.connection_priority=false` desativa a prioridade das conexões. Não se alega novidade matemática nem alteração do projeto HS independente.

O fluxo rápido usa o pontuador C nas mãos e ações atuais, com validação de IDs, preços e permissões da API antes de executar. O controle opcional `buyer.verify_native=true` confere até três finalistas no avaliador anterior de múltiplas mãos e descartes; ele fica desligado no padrão porque reintroduz o custo das trajetórias. Essa conferência também não prova ótimo global nem valida um resultado futuro do reroll. As escolhas reveladas de pack são avaliadas depois de sua abertura, com alvos visíveis e limites reais. Os contextos de pontuação incluem cartas restantes (`N-h`) e descartes disponíveis, preservando Blue Joker, Banner e Mystic Summit.

## Chance de uma peça favorável

Os relatórios separam a probabilidade de compra na integração das ofertas e `favorable_encounter`, a chance analítica de aparecer ao menos uma variante individual já avaliada como favorável e comprável sem venda. Massa ainda não avaliada continua identificada como não classificada. Esse evento não equivale à chance de ganhar a run; combinações também podem ser boas mesmo quando nenhuma peça é suficiente sozinha.

Para pools uniformes sem reposição de nomes, a chance de nenhum acerto usa médias simétricas elementares das probabilidades de falha por item, combinadas pelas taxas das categorias/raridades. Não se aplica `1-(1-p)^n` a sorteios dependentes. Com Showman, a fórmula independente pode ser usada quando suas hipóteses valem. Pools pequenos com fallback e variantes não modeladas permanecem na integração condicional, sem alegação de exatidão analítica.

As probabilidades de fechar uma blind usam convolução da distribuição empírica de pontos atuais. **Mãos consecutivas são aproximadas como IID**, sem expandir estados sucessores do baralho. Descartes, aproximações por momentos no crescimento/decadência e restrições de bosses não representadas são fontes de erro desse modelo; a conferência nativa opcional dos finalistas usa a política anterior de trajetórias. Intervalos de amostragem não limitam esse erro estrutural. Estratos dependentes com pesos diferentes usam intervalo conservador, sem falsa precisão.

## Mãos restantes e renda

A renda vanilla é `$1 × mãos restantes`, salvo modificadores. O valor observado vem de `shop_analysis.economy.dollars_per_unused_hand`. Tanto o avaliador anterior quanto o novo expõem `expected_unused_hand_income`; o anterior já incluía essa renda no caixa projetado. O novo informa também mãos usadas e restantes esperadas. O pagamento só é projetado em eventos de vitória, nunca vira dinheiro disponível para uma compra atual. Não houve mudança da política de jogadas do C.

## Skips

Comprar/vender Troubadour e Merry Andy atualiza o tamanho da mão e os recursos futuros de mãos/descartes a partir de `human_data/buyer/rules.json`. Um Throwback novo usa o contador público observado de Skips, sem presumir zero; o Throwback já possuído mantém seu xMult observado.

`Buyer/skips.py` compara jogar e obter sua loja com pular e enfrentar a próxima blind antes de voltar à loja. A ponte publica `skip_context` apenas no menu de seleção, lendo as próprias caixas e tags visíveis, sem criar tags, consumir RNG ou consultar escolhas de bosses não exibidas.

São avaliados planos com uma ou duas blinds opcionais visíveis; a execução envia **um Skip anunciado como legal** e reavalia a tela seguinte. Boss não recebe Skip por regra inventada. A confirmação exige mudança da blind oferecida ou entrada no pack de recompensa; mudar apenas a revisão não basta.

Os cálculos incluem pagamentos e renda por mãos perdidos, crescimento declarado, risco para alcançar a próxima loja e a oportunidade de compra da fileira superior. Duas lojas perdidas são aproximadas por fileiras reunidas, com orçamento compartilhado e acesso antecipado às ofertas: é uma aproximação otimista de jogar. Packs/vouchers desconhecidos de lojas futuras não são incluídos. Crescimento entre blinds usa momentos e contadores inteiros aproximados, não observações futuras garantidas.

Há modelos para Economy, Skip, Handy, Garbage, Investment, Orbital, Juggle, Double e os cinco tipos de pack gratuito. Investment é creditado apenas após vitória projetada sobre Boss. Packs extras duplicados não recebem valor adicional nesta versão; isso fica explícito. Tags de criação/modificação de loja, Top-up e recompensas desconhecidas ainda não são precificadas: o agente joga normalmente quando não consegue justificar o Skip. As constantes auditadas estão em `human_data/buyer/skips.json`; propriedades visíveis prevalecem.

The Club/Goad/Window/Head/Plant/Psychic/Manacle/Needle/Water/Wall e Violet Vessel têm regras de projeção suportadas. Outros bosses não recebem uma previsão favorável inventada. O agente pode enfrentá-los normalmente pelo jogador C e pela integração já existente.

## Execução e comparação

Salvar e reabrir o jogo carrega a nova leitura Lua. Depois:

```sh
python -u -m pairplay --live --auto-buy
```

Para comparar sem Skips: `--no-skips`. Para usar o avaliador de trajetória anterior: `--buyer-model legacy`. Para uma série nova, sem misturar resultados antigos:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-connections-v2
```

O manifesto registra modelo, política de Skip, fontes e parâmetros. Resultados antigos não podem ser retomados como se fossem a mesma versão. Os logs distinguem decisões, projeções e resultados realmente observados. Uma redução de tempo offline não prova compras melhores ou aumento da taxa de vitória.
