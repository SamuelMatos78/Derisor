# Fortune Teller, ativações por naipe e crescimento condicional

`Buyer/tarot_chain.py` calcula a distribuição de **usos legais** de consumíveis. Não consulta RNG, próximas cartas ou conteúdo real de pacotes fechados. O contador atual enviado ao C continua sendo somente `tarot_usage` observado; cartas geradas hipotéticas não entram no inventário do motor.

Fortune Teller fornece `U(t)` Mult em cada mão, sendo U a quantidade de Tarots realmente utilizados até então. Gluttonous fornece `3 × S_paus(t)`, sendo S a quantidade de processamentos de cartas de paus pontuadas, incluindo repetições aplicáveis. As 13 cartas originais de paus não limitam o número de ativações na partida: elas podem voltar em outras Blinds.

Em cinco cartas sorteadas uniformemente, **caso todas pontuem uma vez**, `E[S_paus] = 5 × 13/52` e o bônus esperado seria 3,75 Mult. Cinco cartas de paus pontuadas fornecem +15 antes de repetições. A distribuição real depende da seleção de mãos, descartes, naipes modificados, Wild/Smeared, debuffs e repetições. O modelo utiliza processamentos de naipe efetivamente pontuados quando o C os fornece; não troca essa distribuição pela simples fração do baralho.

## Emperor, Fool e espaço

A lei considera o conjunto público de Tarots elegíveis, capacidade e ocupação, último Tarot/Planeta utilizado, alvos suportados, Showman e elegibilidade/probabilidade de Wheel. Emperor é consumido antes de gerar até dois Tarots. Uma carta gerada sem uso suportado continua ocupando espaço e não conta como utilização. Identidades consumidas voltam a ser elegíveis; outras cópias ainda expostas continuam excluídas no contexto público fixado.

Fool copia o último Tarot/Planeta elegível, nunca outro Fool. Ao usar Fool, o último uso passa a ser **Fool**. A API fornece `state.last_consumable`; a confirmação aguarda a cópia realmente criada e a atualização desse histórico. O C prioriza assegurar a cópia conhecida de Emperor antes de outro Tarot substituir o alvo. Uma preparação nativa comum que libera espaço necessário precede o próximo Emperor.

Com dois espaços, uma sequência possível é Emperor → Fool copiando Emperor → o outro Tarot original → Emperor copiado → seus dois Tarots utilizáveis. Isso pode produzir **seis utilizações**, mas depende dos resultados e da ordem. Usar o Emperor copiado antes do outro Tarot deixa espaço para apenas uma geração. High Priestess conta como um Tarot; os Planetas gerados não aumentam Fortune Teller quando usados.

A política declarada assegura a cópia de Emperor e depois usa Planetas, Tarots comuns suportados por multiplicidade, High Priestess, Wheel elegível, Emperor e outras cópias legais de Fool. A distribuição é exata para essa política de contagem e para as condições declaradas de alvos, não para uma política ótima da partida inteira. A execução consulta novamente o jogo após cada resultado aleatório.

## Distribuição e supressão matemática

A saída inclui `P(N=n)`, massa residual após 48 usos e intervalo para a esperança. Ciclos de geração não são apagados nem renormalizados. Com M identidades no conjunto e capacidade C, `p ≤ min(1, 2/(M-C))`. Quando `2p < 1`, `b=3/(1-2p)` limita o potencial restante de um Emperor; Fool tem limite `b+1`. A esperança ainda não resolvida fica limitada por `massa_residual × C × (b+1)`. Sem esse certificado, o limite superior permanece desconhecido.

Identidades com o mesmo comportamento de contagem são agrupadas por multiplicidade, mantendo o alvo atual de Fool separado. Pesos sem reposição e cópias repetidas são preservados. Um controle que mantém todas as identidades separadas confirma a mesma distribuição, inclusive com Showman, Wheel, duplicatas ocupando espaços e capacidades de um a três.

## Horizonte e caminhos de crescimento

O grafo projeta oportunidades até a Ante final configurada: Tarots dos slots superiores, pesos/preços públicos de Arcana, descendentes de Emperor e fontes já presentes. Cada compra observada reduz o orçamento futuro pelo custo pago. Tarots e pacotes dividem um único orçamento; descontos e inflação passam pelas funções existentes de preços. A projeção de Arcana considera uma melhor escolha suportada, inclusive em Mega, e omite os ramos de substituições especiais. Elegibilidade e desbloqueios atuais vêm da API.

Cartomancer e Hallucination têm oportunidades e limites de espaço explícitos. Vagabond, 8 Ball, Superposition e selos roxos mostram condições e limites superiores. **Sem frequência de política que sustente uma previsão, sua ativação futura recebe média zero.** A fração de selos roxos no baralho não vira automaticamente probabilidade de descartá-los. Coringas produtores sem efeito direto de pontuação usam NONE somente para a pontuação atual; os consumíveis criados precisam aparecer na observação antes do uso. Cópias de gatilhos produtores futuros não são projetadas.

Esse valor é um **potencial condicional de resposta**, não probabilidade calibrada de vencer a run. Sobrevivência, renda projetada, mão com alvos suportados e liberação de inventário entre oportunidades futuras são hipóteses. A exposição média usa metade do crescimento ao final do horizonte como aproximação temporal. Nenhuma compra futura é garantida, nem Fortune Teller deve ser preservado a qualquer custo de sobrevivência. As verificações nativas atuais e a prioridade lexicográfica de compras continuam ativas. A projeção de compra/uso de Fool incrementa o contador uma única vez.

## Testes

`tests/test_series35.py` inclui controles independentes da lei, ativações, seis snapshots públicos dos erros, enumeração de remoção da Hook, ocupação de naipes para recuperar Flush e controles de ordenação no C. Os resultados antigos dos benchmarks não são reescritos. Corrigir um replay não prova que a run original seria vencida.

A distribuição usa precisão dupla. O intervalo analítico limita a cauda de geradores ainda não resolvida, não o arredondamento numérico. Os controles com/sem agregação usam tolerância de 1e-12.
