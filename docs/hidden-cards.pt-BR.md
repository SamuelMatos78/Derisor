# Jogar com cartas viradas para baixo

A ponte publica `visibility.schema_version=1`. Pairplay observa a ordem nativa de Rank ou Suit e pede ao C uma ação sob um modelo público da mão atual. O pontuador e a comparação lexicográfica existentes continuam calculando e escolhendo. Mãos totalmente visíveis mantêm a política nativa anterior.

```sh
venv/bin/python -u -m pairplay --live --auto-buy --hidden-sort rank
# Usar a ordem por naipe:
venv/bin/python -u -m pairplay --live --auto-buy --hidden-sort suit
```

É necessário reabrir o Balatro para carregar o Lua atualizado. A ação HTTP `sort_hand` recebe `mode: rank|suit` e chama `G.FUNCS.sort_hand_value` ou `G.FUNCS.sort_hand_suit`. Não gasta mão ou descarte. A verificação é invalidada se ordem, composição da mão ou blind mudarem; uma ordem manual nunca é presumida ordenada. Esta versão usa a última ordem verificada, sem combinar observações históricas de ambas as ordenações.

## Informações permitidas

O conjunto possível é o multiconjunto anônimo de cartas pertencentes à run, menos cartas visíveis na mão e cartas vistas com a face exposta que ficaram indisponíveis nesta blind. A observação começa em SELECTING_HAND, evitando carregar identidades da blind anterior através de um embaralhamento. Faces jogadas são observadas em cada atualização; cartas cobertas no descarte não são inspecionadas. Os fatos lembrados são agrupados sem IDs. Um ID de carta fechada não é usado para recuperar sua identidade anterior.

Não entram histograma do conjunto de compra, ordem de compra, seed, estado do RNG nem rank/naipe/propriedades reais de cartas fechadas. O conjunto contém tipos públicos, sem mapa de instância para área. A amostragem usa PRNG sintético independente. O observador de `stay_flipped` chama a função original exatamente uma vez e registra somente a causa pública, preservando a sequência de chamadas aleatórias do jogo.

## Probabilidades condicionadas

Para tipo de carta `c`, `P(c | fechada) ∝ quantidade(c) × P(fechada | c)`, seguida das restrições de ordenação verificadas. As atribuições são conjuntas, sem reposição: um único Ás não pode ocupar dois slots ocultos.

| Blind | Regra por carta |
| --- | --- |
| The House | A primeira compra fica fechada enquanto mãos jogadas e descartes usados são zero. Reposições após jogar/descartar ficam abertas. |
| The Wheel | `min(1, normal_probability / 7)`, com multiplicador público observado. Esse fator cancela na inferência de rank quando a carta já foi observada fechada. |
| The Mark | Figuras; Pareidolia torna todas as cartas figuras. A restrição é usada quando a causa da compra foi observada e continua válida. |
| The Fish | Reposições após jogar ficam fechadas; `drawn_to_hand` limpa a condição, deixando reposições por descarte abertas. |

A causa da Mark guarda o contexto público de Pareidolia no momento da compra; vender o coringa depois não transforma uma carta irrestrita em figura deduzida. Mudanças na composição pública invalidam restrições antigas conservadoramente. Origem/categoria ambígua de cartas indisponíveis produz probabilidade numérica nula para a próxima compra. O modelo retido pode ser mais amplo que toda a informação lembrada por um humano; suas probabilidades não são taxas calibradas de vitória de run.

As chaves Rank/Suit seguem as regras de nominal/naipe do jogo vanilla instalado, incluindo Stone. Desempates privados de naipe original/valor único não são lidos e são tratados como permutáveis. A enumeração exata usa peso `conhecidas! / total!` por grupo empatado, até uma constante; a amostragem corrige a intercalação com conhecidas por `1 / C(total, ocultas)`. Isso preserva 1/3 de chance de Pair no controle de dois Ases e um 2, evitando o erro de 1/2 após ordenar. A permutabilidade do desempate é uma hipótese explícita do modelo, sem acesso ao histórico privado de criação.

## Ações fixas e prioridade nativa

Para uma ação fixa `a`, o C agrega suas pontuações nativas sobre identidades atuais compatíveis: `E[S(a) | observações] = soma(w_h × S_C(a,h))`. Depois usa a ordem existente: chance de fechar a blind agora, desempate opcional de menos cartas apenas com certeza, Mult permanente, dinheiro e pontos. Não faz a média de resultados otimizados separadamente em cada hipótese. O controle de Ás/2 em dois slots ocultos, jogando uma carta, retorna 50%, não os 100% de uma escolha clarividente.

Avaliam-se todos os subconjuntos atuais legais de 1..5 cartas, respeitando a quantidade obrigatória. Até oito propostas nativas acrescentam preparações/reordenações; cada proposta volta a ser avaliada fixa em todas as hipóteses. Consumíveis direcionados a cartas não resolvidas ficam excluídos, pois exigiriam lembrar transformações adicionais. Preparações sem alvos e alvos observados continuam elegíveis. A cobertura é limitada; não é ótimo global de preparações/ordens.

O caminho novo escolhe jogadas, preparações e reordenações atuais. Não planeja descarte sob identidade oculta; a política nativa anterior de descarte volta quando a mão está totalmente visível. Não há expansão de estados sucessores ou de sequência futura de cartas. Cada estado amostrado é uma identidade alternativa da mesma mão atual.

## Suporte exato, estimativas e registros

`human_data/visibility/rules.json` contém amostras (128), tentativas (1.000.000), avaliações agregadas (1.000.000), limite de atribuições exatas (1024) e seed sintética (0). Limites: 1024 cartas no conjunto e 12 na mão. Orçamento esgotado ou dados contraditórios interrompem sem retornar um ótimo parcial.

Espaços pequenos são enumerados com pesos de multiplicidade/empate; maiores usam amostras compatíveis independentes. `exact_over_public_model` indica enumeração sob esse modelo declarado, não conhecimento da carta real. Extremos amostrais ficam separados. Com amostragem, `minimum_score=0` é conservador e `maximum_score=null`; vitórias amostradas não são anunciadas como garantidas nem acionam o desempate reservado à certeza.

O erro simultâneo condicional de probabilidade usa Hoeffding: `ε = sqrt(log(2M/.05)/(2n))`, limitado a um. `M` limita o universo completo de ações fixas, incluindo propostas dependentes da amostra. O intervalo limita erro Monte Carlo sob o modelo público; não cobre hipóteses do modelo ou observações ausentes. Chips/Mult são médias condicionais; seu produto não é a pontuação esperada.

`--record ARQUIVO.jsonl` preserva snapshots públicos, distribuições, decisões e ações. `uncertainty` inclui probabilidades de rank/naipe/pontuação por slot, método e orçamento. O tipo realmente jogado vem de `last_hand_played`, substituindo o rótulo não resolvido no histórico. OCR, capturas de tela e mouse permanecem fora do fluxo ativo.

Validação: [registros e limites](hidden-cards-audit.pt-BR.md). Esta run verificou ordenação e pontuação visível; não jogou mão oculta antes da limitação da Mouth.
