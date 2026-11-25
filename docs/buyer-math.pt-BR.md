# Modelo matemático do Buyer

[English](buyer-math.md) · [Arquitetura](../Buyer/README.pt-BR.md)

Todas as previsões são condicionadas à **composição pública e à política C existente**. Não representam as próximas cartas reais, bosses desconhecidos, posse de compras futuras ou uma taxa calibrada de vitória. Regras numéricas foram verificadas no Lua do Balatro instalado, **1.0.1o-FULL**; a proveniência registra seu SHA. Parâmetros estatísticos e limites computacionais são escolhas explícitas do modelo.

## 1. Pontuação ordenada e ganho marginal

Para ação `a` e cenário `ω`, a pontuação é `S(a,ω)=S_C(a,ω)`. O produto ilustrativo `C M ∏X_j` só vale quando todas as adições precedem as multiplicações. O Buyer usa a sequência real já implementada no C, incluindo retriggers, condições e distribuição aleatória. Blueprint/Brainstorm são avaliados em cada ordem candidata; trocas de pares não garantem a melhor permutação global.

Com configuração `x`, plano legal `i` e `n` cenários com as mesmas seeds sintéticas:

\[
\mu(x)=\frac1n\sum_r T_r(x),\quad
\Delta_i=\mu(x_i)-\mu(x),\quad
G_i=\frac{\mu(x_i)}{\max(\mu(x),10^{-12})}.
\]

`T_r` é o **total esperado de pontos das mãos jogadas na próxima rodada simulada**, até limpar conservadoramente o alvo `B` ou esgotar recursos. Não é uma amostra individual de mão. A expectativa nativa é informada, sem se tornar observação realizada. `Δ` mede pontos, `G` é adimensional e epsilon só evita divisão por zero. Parar ao vencer pode mudar o excesso de pontos e tornar esse total não monotônico, mesmo com uma mão mais forte.

Controle manual: 100 Chips, 20 Mult e ×3 produzem 6000; +100 Chips produz 12000; +5 Mult produz 7500. Outro controle inverte a preferência entre +20 Mult e ×3 conforme o Mult existente. Dois The Family ativam no **mesmo** evento de quadra: calcula-se a média da pontuação conjunta por cenário, sem multiplicar médias de ativações independentes. `dS/S≈dC/C+dM/M+dX/X` serve apenas de explicação; não ranqueia compras.

## 2. Probabilidades de cartas e tipos selecionáveis

Com `N` cartas disponíveis, `K` do rank desejado, `n` compras sem reposição e `k` acertos:

\[
P(X=k)=\frac{\binom Kk\binom{N-K}{n-k}}{\binom Nn}.
\]

As quantidades contam instâncias; ranks duplicados, cartas modificadas e baralhos fora do padrão são permitidos. Populações inválidas são rejeitadas. Não há reposição nem hipótese universal de 52 cartas.

Para mão retida `h`, subconjunto comprado `D` e tipo `t`:

\[
A_t(h,D)=1\{\exists A\subseteq h\cup D,1\le|A|\le5:
\operatorname{classify}_C(A)=t\},\qquad
\hat p_t=\frac1n\sum_r A_t(h,D_r).
\]

O C classifica cada seleção legal, considerando Pedra, Curinga/Wild, Four Fingers, Shortcut e Smeared. Assim, um Full House selecionável em oito cartas conta corretamente. Pair e Full House podem coexistir; as probabilidades não precisam somar 1. Royal Flush é agrupado com Straight Flush. O custo por distribuição é `Σ(k=1..5) binom(tamanho_da_mão,k)`; a consulta limita o tamanho a 16.

Se `binom(N,compras)` está dentro de `exact_limit`, enumera-se exatamente. Caso contrário, usam-se subconjuntos sintéticos independentes com PRNG local e seed fixa. O erro informado é

\[
\epsilon(n,\alpha)=\min\left(1,\sqrt{\frac{\log(2/\alpha)}{2n}}\right).
\]

É o limite DKW para CDF empírica, de mesma forma que Hoeffding bilateral para médias de eventos limitados. `α=.05` é uma escolha estatística configurável na previsão; a formação usa .05 próprio. Poucas amostras produzem intervalos largos. A hipótese IID é sobre o modelo sintético, não o RNG do jogo. O limite não cobre erro de modelagem nem garante confiança conjunta após selecionar a melhor oferta entre muitas. Enumeração exata zera o erro de compra de cartas, mas não torna exatos eventos futuros aleatórios ou efeitos ausentes.

## 3. Geração por origem e espera

Com peso observado `w_c`, `P(c)=w_c/Σw`. Os padrões são Joker 20, Tarot 4, Planet 4 e zero para Spectral/cartas de jogo. As raridades de Joker têm probabilidades `.70,.25,.05,0`. Para `N_r` coringas elegíveis da raridade:

\[
P(j)=P(\text{Joker})P(r\mid\text{Joker})/N_r.
\]

Para outras categorias uniformes: `P(i)=P(c)/N_c`. A elegibilidade considera desbloqueio, duplicatas possuídas/expostas, Showman, mãos secretas efetivamente jogadas, requisitos de encantamento, chaves banidas e flags públicas. Pools vazios usam os fallbacks reais. Elegibilidade ausente fica desconhecida. Há 61 Common no catálogo; com todos elegíveis na loja padrão, cada um tem `.5/61`, antes das exclusões. Esse valor não é universal para toda run.

Na versão instalada, Merchant usa peso **9,6**, Tycoon **32**, geração de cartas **4** e Spectral do Ghost **2**. A implementação lê o peso atual, em vez de multiplicar cegamente o peso-base pelo texto do voucher. Loja, pacotes e geração por efeitos têm mecanismos separados. Nos pacotes compatíveis, `individual` é condicionado à ausência de substituição especial. Com Soul elegível `s=.003` em Tarot/Spectral e Black Hole `b=.003` em Planet/Spectral:

\[
P(\text{Soul})=s(1-b),\quad P(\text{BH})=b,\quad
P(i\text{ comum})=P(i\mid\text{comum})(1-s)(1-b).
\]

No Spectral, Black Hole é verificado depois de Soul. Não se aplicam essas substituições à loja convencional ou automaticamente a efeitos. Telescope informa separadamente a primeira carta forçada para a mão visível mais jogada, com desempate de `G.handlist`; as seguintes continuam aleatórias. A geração de cartas com Illusion tem massa individual não resolvida, declarada. Todos os 22 Tarôs participam da disponibilidade quando elegíveis; apenas as transformações explícitas recebem valor marginal.

Para oportunidades independentes `o`, ou `m` rerrolagens de `q` espaços com probabilidade constante por espaço `p`:

\[
P(\text{encontro})=1-\prod_o(1-p_o)=1-(1-p)^{mq},\quad
R(m,c)=mc+\frac{m(m-1)}2.
\]

`c` é o preço atual da rerrolagem em dólares, com incremento padrão de $1. O relatório exige a capacidade observada `slots_per_reroll` para combinar slots com custo. Mudanças de pool, bloqueio entre espaços e rerrolagens grátis exigem recalcular o modelo. A espera é uma aproximação de pool constante, sem novas rerrolagens grátis; não implica sobrevivência, dinheiro suficiente ou posse gratuita. O executor opt-in usa a política limitada descrita abaixo.

## 4. Eventos, mudanças no baralho e horizonte

Cada evento tipado altera `v'=v+δ N_evento`, na unidade declarada: Chips, Mult, ×Mult ou dólares. Parâmetros vêm das regras reais:

| Efeito | Evento e regra |
| --- | --- |
| Runner | +15 Chips antes de pontuar Straight; o C inclui o ganho atual e Python o preserva para depois |
| Spare Trousers | +2 Mult antes de mão contendo Two Pair; não soma novamente o ganho já pontuado no C |
| Wee | +8 Chips por processamento de 2 pontuado, incluindo retriggers nativos |
| Ramen | −.01 ×Mult por carta descartada; destruição em ≤1 |
| Popcorn / Ice Cream | −4 Mult por fim de rodada; −5 Chips por mão jogada; destruição em ≤0 |
| Hologram / Constellation | +.25 ×Mult por carta adicionada; +.1 por Planeta usado |
| Glass Joker / Campfire | +.75 por Vidro destruído; +.25 por carta vendida; Campfire volta a 1 após boss |
| Madness | +.5 antes de não-boss e destruição de outro Joker não-eterno, se existir |
| Steel / Stone Joker | `1+.2*N_steel` ×Mult; `25*N_stone` Chips, usando o baralho inteiro |
| Driver's License | ×3 somente com pelo menos 16 cartas encantadas |
| Egg | +$3 no valor de revenda por fim de rodada |

Os acumuladores atuais observados prevalecem sobre valores iniciais. Gros Michel 1/6, Cavendish 1/1000 e Vidro pontuado 1/4 são eventos amostrados com o fator de Oops; somente posições realmente pontuadas e ativas podem quebrar. Cópias não duplicam contadores permanentes. Crescimento não representado, resultados de níveis Space entre rodadas, itens criados por selos e rendas incertas ficam omitidos/congelados explicitamente.

Uma transformação de Tarô gera uma cópia do baralho `D'` e recalcula todos os tipos e pontos:

\[
\Delta P_t=P_t(D')-P_t(D),\quad \Delta S=\mu(D')-\mu(D).
\]

Death copia propriedades para a instância destino; Strength circula Ás→2; encantamentos substituem os anteriores preservando Chips permanentes. Hanged Man remove até duas cartas editáveis/retidas. Os alvos adiados usam a política de consumíveis do C; Hanged Man compara remoções limitadas da mão atual pela pontuação imediata nativa. Não é um otimizador global de baralho futuro. Planetas incrementam permanentemente o nível da mão; valores-base e incrementos de Chips/Mult permanecem no C. A interação de dois itens é `Δ_ij−Δ_i−Δ_j`, em pontos, quando há controles individuais. Os pares são ordenados e limitados por orçamento.

Primeiro usa-se o alvo conhecido. Depois, cenários padrão seguem as tabelas instaladas de `get_blind_amount`, escalas 1/2/3 e multiplicadores Small/Big/Boss padrão `1,1.5,2`, até Ante final 8 e no máximo quatro rodadas por padrão. O `blind_ante` observado é respeitado quando difere da Ante. Próximo tipo desconhecido limita a previsão a uma rodada. Identidade, regra e multiplicador especial de boss continuam desconhecidos. Alvos explícitos podem substituir esses cenários. Mãos/descartes vêm dos contadores de reset; bônus de uma rodada não são repetidos nas seguintes.

## 5. Sobrevivência e economia

Para cada rodada `t`, acumulam-se limites nativos `L_t,U_t`, com `H_t` mãos e alvo `B_t`. Com uma mão usa-se a probabilidade condicional nativa. Com várias, usam-se os eventos conservador `1{L_t≥B_t}` e otimista `1{U_t≥B_t}`. Médias expandidas por epsilon produzem o intervalo informado. Não se enumeram todos os caminhos sequenciais de sorte e decisões.

A utilidade do horizonte é

\[
V(x)=E\left[\sum_{t=0}^{h-1}\gamma^t I_t\min(1,L_t/B_t)\right].
\]

`I_t=1` somente se todas as rodadas anteriores venceram conservadoramente naquele cenário. É um bloqueio por cenário, não uma probabilidade de sobrevivência inventada. `γ=1` por padrão significa ausência de desconto presumido; `h` é o horizonte limitado. A utilidade é adimensional. O primeiro critério é a sobrevivência imediata. Se os limites inferiores imediatos empatam, a política lexicográfica pode preferir margem futura; é uma heurística declarada, sem garantia de ótimo.

O dinheiro após compra é `m'=m+revenda−preço`, em dólares, respeitando limite de crédito, eterno, slots Negative, capacidade de consumíveis e revenda observada. O crescimento do vendido desaparece. Astronomer torna Planetas posteriores gratuitos, sem reembolsar anteriores. Credit Card altera o piso em $20. Hermit acrescenta `min(20,max(0,m_após_preço))`; Temperance acrescenta `min(50,Σrevenda)`.

Para os tetos padrão múltiplos de $5:

\[
J(m)=a\left\lfloor\min(\max(m,0),c)/5\right\rfloor.
\]

`a` é dólar por unidade de juros; `c` é teto em dólares, normalmente 25/50/100. Deck sem juros retorna zero. Em cada fim de rodada avaliado, aluguel e expiração vêm primeiro, inclusive na derrota, conforme o jogo instalado; juros usam o saldo **antes do pagamento**; depois somam-se recompensa conhecida, mãos/descartes restantes e renda determinística suportada. Green Deck lê os parâmetros reais: sem juros, $2/mão restante, $1/descarte restante. Só dinheiro garantido pelo C é incorporado; expectativas Lucky/outras rendas são omitidas. Recompensa futura desconhecida de Boss é zero conservadoramente. Compras sob Inflation são excluídas por falta do modelo de reprecificação de revenda. Quando a rodada não tem possibilidade de vencer, a projeção termina após seus efeitos reais de fim de rodada: não aplica crescimento, aluguel ou renda de rodadas imaginárias posteriores.

As dimensões econômicas são dinheiro terminal e dinheiro mais revenda dos coringas vendáveis, em dólares. Não há conversão arbitrária entre dólares e Chips. Eliminam-se planos dominados em `(limite inferior da sobrevivência imediata, V, patrimônio liquidável, caixa)` e aplica-se essa mesma ordem lexicográfica; desempates usam menor custo, menos itens e ID estável. Economizar recebe a mesma avaliação. A saturação em vencer o alvo permite que poupar ganhe quando todas as rodadas modeladas já estão seguras.

## 6. Histórico real e dispersão

Somente incremento observado de **exatamente uma mão** com delta não negativo de pontos produz `s_i=score_depois−score_antes`. Lacunas de várias mãos ficam registradas sem amostras inventadas. O contador pode avançar durante HAND_PLAYED antes do pagamento: só confirme em SELECTING_HAND, ROUND_EVAL, SHOP ou GAME_OVER. O delta final de GAME_OVER pode ser confirmado mesmo com a interface terminal ocupada. Ação pendente confirmada pode ser concluída após reiniciar o processo. Sessão e blind são verificadas. O SHA da configuração inclui composição completa, ordem/propriedades/edições/acumuladores/revenda dos coringas, níveis, capacidades, modificadores e total de Tarôs. Uma mudança abre outra janela sem apagar o histórico global.

\[
\tilde s=\operatorname{mediana}(s_i),\quad
MAD=\operatorname{mediana}|s_i-\tilde s|,\quad
m_{recente}=\tilde s H/B-1.
\]

Mediana e MAD medem pontos por mão; a margem é adimensional e supõe repetibilidade. É diagnóstico, não probabilidade. Menos de três amostras informa `insufficient_history`; o limiar é uma escolha de apresentação. O modelo de baralho continua utilizável sem histórico. Esses indicadores não calibram silenciosamente o objetivo contrafactual. Oscilações comuns de caixa não abrem janela nova, portanto mãos históricas de Bull/Bootstraps podem ter caixas diferentes; a simulação, por sua vez, usa o caixa de cada configuração.

## 7. Custo e reprodução

Avaliam-se até `ofertas × (1+Jokers_vendáveis)` alternativas simples e depois `max_pairs` pares ordenados. Cada uma usa limites de cenários, rodadas, recursos e reordenações. O cache por análise inclui caixa, baralho copiado, ordem/parâmetros, níveis, opções e recursos; mudanças não reutilizam resultados antigos. Formação tem limite amostral próprio. Orçamento esgotado/efeito desconhecido exclui o candidato com motivo, sem fingir pontuação zero.

As mesmas seeds sintéticas reduzem ruído nas comparações; eventos e embaralhamentos usam fluxos separados. Alterar o baralho não garante a mesma mão subsequente. JSON completo, build nativo e versão Python permitem reprodução. RSS do benchmark inclui processo, biblioteca C e catálogos. Medidas de custo não provam vantagem contra controles especializados nem ganho de taxa de vitória real.

## Mercado atual

A política de reserva e a estimativa de apenas um slot foram substituídas. Consulte [reroll conjunto, packs, fórmulas e limites](buyer-market.pt-BR.md).

| Item/variação | Sem desconto | Desconto 25% | Desconto 50% |
| --- | ---: | ---: | ---: |
| Joker base | $2 | $1 | $1 |
| Splash base | $3 | $2 | $1 |
| Odd Todd base | $4 | $3 | $2 |
| Blueprint base | $10 | $7 | $5 |
| Blueprint Foil | $12 | $9 | $6 |
| Planeta/Tarô base | $3 | $2 | $1 |
| Spectral base | $4 | $3 | $2 |

Valores vanilla sem inflação, rental, cupom ou Astronomer. Os 150 preços-base de coringas e 52 consumíveis são conferidos contra o jogo instalado; 480 combinações de modificadores são comparadas diretamente com `Card:set_cost`.
