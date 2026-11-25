# Grafo contextual e política de descarte

O grafo anterior atribuía peso 1 a relações por palavras/características comuns. Isso não representava a causalidade das sinergias, e só as edições manuais reagiam à Ante/dinheiro. A versão atual compila produtores, consumidores, quantidades, duração e condições de ordem a partir dos efeitos públicos do jogo instalado.

- Hologram recebe o número **adicionado**, não o saldo líquido do baralho: Familiar adiciona três cartas e remove uma; são três ativações de +0,25. Standard/Celestial/Arcana/Spectral packs têm oportunidades distintas e não são restaurados por rerolls.
- Midas → Vampire exige a ordem de resolução; a reposição recorrente de aprimoramentos difere de um único Tarô. Vampire também pode consumir o recurso de Steel Joker, Stone Joker e Driver's License. Esses efeitos ainda sem modelo nativo completo ficam assinalados; o grafo não habilita compras ou ações incompatíveis.
- Constellation → Planetas/Astronomer e vouchers de categoria são conexões específicas. O Astronomer também zera os packs celestiais na projeção. Os pesos Merchant/Tycoon efetivos são 9,6 e 32 em `game.lua`, diferentes da interpretação literal de “2×/4×” do tooltip.
- Egg/Gift Card → Swashbuckler usam crescimento de valor de venda. Gift Card agora atualiza todos os coringas projetados a cada rodada. Valores de consumíveis não são projetados como ganho de Swashbuckler, que só soma outros coringas.
- Pareidolia muda o predicado de face, sem converter cartas em Reis ou Rainhas. Ele favorece Photograph/Sock and Buskin e pode prejudicar Ride the Bus; isso não cria uma conexão falsa com Baron. A dependência de faces usa a composição pública e é visível no editor.

## Ante, dinheiro e custos

O horizonte padrão cobre até a Ante 8 (no máximo 24 blinds), com a próxima pontuação observada seguida de cenários de pontuação padrão. Regras de bosses não revelados continuam desconhecidas; a regra da primeira blind não é reaplicada às futuras. O modelo de pontuação mantém a aproximação IID de mãos atuais, sem gerar uma árvore de estados futuros. Renda/contadores futuros são momentos condicionais; o dinheiro usado para uma compra real continua sendo o observado. Efeitos monetários não lineares são avaliados no ponto de caixa projetado arredondado para baixo, não como uma expectativa exata de toda a distribuição monetária.

O potencial de agendamento usa `log1p(eventos × incremento / referência)`. Para um produtor recorrente de taxa q durante R rodadas, a média do contador cresce em `q × (R + 1)/2`. As taxas de ativação, referências e fontes aparecem no trace. São hipóteses públicas de prioridade; não são bônus à pontuação nem valores em dólares. O valor de compra continua sendo um contrafactual C com preço, capacidade, juros, sobrevivência e orçamento comum. Um coringa e um pack observado podem ser avaliados juntos, sem assumir o conteúdo real não revelado do pack.

## Reutilização sem perder a seleção nativa

`drs_response_components` certifica as famílias separáveis de Chips/Mult, efeitos condicionais de crescimento já suportados e um multiplicador final. A superfície mantém as seleções atuais; substitui constantes de contadores e calcula candidatos ao máximo. O C reavalia os finalistas, incluindo empates sujeitos a arredondamento. Efeitos não certificados ou valores fora da faixa numérica continuam usando a avaliação C completa. Controle: `buyer.response_surface=false`.

O benchmark `python3 -m tests.context_graph_benchmark` usa um baralho público de 52 cartas, cinco coringas suportados, oito mãos amostradas e horizonte de 24 blinds. Compara previsões idênticas com/sem reutilização e mede tempo e chamadas nativas. Os resultados não demonstram melhora de taxa de vitória em partidas reais.

## Descartes

Saiu o corte artificial de 50% e o bloqueio automático baseado apenas em `pontuação atual × mãos restantes`. O avaliador conserva a seleção atual e considera também cartas guardadas para completar naipes/sequências. Para cada carta pública restante, o C calcula uma melhora testemunhada mantendo as outras cartas; cartas adicionais podem ficar sem jogar. Banner, tamanho do baralho restante e perda de XMult do Ramen entram na avaliação.

Se g(c) é o ganho mínimo testemunhado pela carta c, a probabilidade de observar pelo menos uma de K cartas favoráveis em d compras é `1 − C(N−K,d)/C(N,d)`. Agrupar os limiares de ganho fornece `E[max g]` sem enumerar combinações de futuras compras. Essa expectativa dá um **limite inferior** para a pontuação limitada pela meta após um descarte. O descarte compara lexicograficamente o limite de fechamento imediato e a pontuação: aceita uma melhora desse limite; no empate, exige aumento de pontuação no domínio certificado. Não há probabilidade mínima arbitrária.

O certificado exige que cartas extras não prejudiquem a seleção retida. Para Raised Fist/Blackboard, uma troca de uma carta integra a distribuição completa; o limite de várias cartas exige um modelo conjunto adicional. Destruição de Ramen por queda a ×1 também fica fora do certificado. A regra de último recurso diante de perda certa na última mão permanece. As probabilidades de rank antigas são preservadas só como diagnóstico.

Esse é um certificado de consequência imediata, não uma prova de sobrevivência da blind/run: o valor de guardar o descarte para uma mão posterior e toda a sequência futura não são resolvidos. Os novos números são registrados para distinguir ganho demonstrado de previsão não modelada.

## Editor e verificação

`make graph-editor` e `http://127.0.0.1:8766/`. Shift + clique adiciona vários itens, com potencial conjunto e condições de ordem. O preview usa um cenário padrão explicitamente identificado; ele não observa o jogo aberto. URLs com espaços são decodificadas, a arte GIF de Hologram recebe o MIME correto e o carregamento das imagens atualiza o canvas.

Os controles incluem contagem combinatória de mãos padrão, descarte pequeno enumerado exaustivamente como controle independente, comparações contra C sem reutilização, regressão das pontuações atuais dos 48 snapshots visíveis da segunda partida e preservação de suas ações de vitória certa. A política nova pode mudar descartes desses snapshots; o replay não prova que a run manterá sua vitória. Uma nova série ao vivo continua necessária para medir isso.

A capacidade de pontuação descrita pelo limite é de uma seleção nativa alcançável. Se há prioridades nativas secundárias dependentes da ação (dinheiro ou crescimento permanente), só melhorar essa capacidade não certifica a escolha seguinte do motor: nesses casos exige-se aumento do limite de fechamento imediato. `redraw_bound_available` distingue uma análise válida de campos ainda não avaliados; `redraw_score_scope` identifica o escopo alcançável.

Descartes de uma carta integram todas as identidades públicas, incluindo efeitos dependentes das demais cartas e prioridades secundárias. Para várias cartas, o limite por testemunhas só é usado nas famílias em que a monotonicidade é válida, ou exige aumento do limite de fechamento. Cartas equivalentes quanto aos efeitos e possibilidades de flush compartilham uma avaliação C, mantendo a multiplicidade combinatória.

O momento do evento é explícito: produtores antes da rodada usam exposição média `(R+1)/2`; Egg/Gift Card, que só crescem ao final, usam `(R−1)/2`. Eventos por mão usam `(mãos×R+1)/2`. Para builds totalmente suportadas, o editor consulta o C em quatro mãos padrão com contadores iniciais para ajustar as referências de Chips/Mult; builds não suportadas exibem o motivo de usar referências do cenário. Isso não observa a partida real.

As conexões de retrigger agora distinguem cartas seguradas, faces, primeira carta e interseção de ranks. Baron/Mime usa a função geradora hipergeométrica, evitando elevar o multiplicador à contagem média. Contribuições dependentes de dinheiro usam a carteira real; limite de crédito só amplia o orçamento de compra. Referências e sinais condicionais não substituem a avaliação nativa das correlações.

Avaliação: respostas atuais calculadas pelo C. Priorização final: limite inferior de sobrevivência, utilidade no horizonte, reinvestimento e patrimônio/caixa, nessa ordem. Supressão: superfícies separáveis certificadas, reutilização de entradas nativas equivalentes e classes combinatórias de cartas com multiplicidade preservada. A soma dos potenciais do grafo só agenda essas avaliações.
