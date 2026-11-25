# Revisão da integração e dos cálculos — 24/10/2026

## Evidência da partida

A mão ativa foi lida pela API, ordenada por rank, agrupada por naipe e restaurada.
Cada etapa preservou os IDs, identidades, modificadores, dinheiro, 44 cartas no
baralho, quatro mãos e quatro descartes. Nenhum clique, OCR ou hover foi usado.
O registro público está em [rank-suit-api.json](../tests/fixtures/rank-suit-api.json).

O motor anterior avaliou A–2–3–4–5 como Straight de 220 pontos, mas retornou um
descarte de três cartas contra uma blind de 300, com quatro mãos disponíveis.
Os dados da mão estavam corretos: a política de descarte ignorava os recursos.
A regressão exige agora PLAY_CARDS, 220 pontos, meta média de 75 por mão, nas
quatro ordenações observadas. Essa média é uma referência de ritmo, não uma
previsão de que as próximas mãos também farão 220.

## Causas e correções

| Área | Causa confirmada | Comportamento corrigido |
| --- | --- | --- |
| Blueprint/Brainstorm | Python materializava a cópia antes da busca de ações; o modo blind desativava trocas; o cliente não aceitava a ação de troca | A identidade do copiador chega ao C. Cada troca atual resolve novamente vizinho/primeiro coringa; a ordem é enviada como permutação completa de IDs |
| Metadados da cópia | Risco de confundir efeito copiado com edição/valor do alvo | Edição, ID, valor de venda e Eternal pertencem ao copiador; ciclos não produzem efeito copiado |
| Crescimento copiado | Crescimento e efeito atual eram confundidos | Wee/Runner/Spare Trousers usam o valor projetado do alvo, sem duplicar seu crescimento permanente |
| Consumíveis | Inventário disponível era enviado para usage_cards, o histórico de usados | Itens disponíveis vão para items; os alvos retornados pelo C seguem para a API |
| Seeing Double | +2 Mult | x2 Mult na ordem de resolução dos coringas |
| Triboulet | +2 Mult por figura | x2 por Rei/Dama pontuado e por retrigger |
| Joker Stencil | Somava espaços ao Mult | Multiplica pelo fator; outros Stencils físicos contam como espaços livres; na API usa o x_mult público atualizado |
| Runner | +15 somente ao conter Straight | Soma sempre as fichas acumuladas e acrescenta o incremento na mão que contém Straight |
| Wee Joker | Tratava as fichas acumuladas como bônus apenas das cartas 2 | Soma o bônus global após o crescimento de cada 2 pontuado/retrigger |
| Raised Fist | Usava rank, no fim da resolução dos coringas | Usa o valor nominal da menor carta retida, na ordem de cartas retidas, respeitando debuff e retriggers |
| Oops! All 6s | Apenas presença/ausência | Empilha fatores de dois e limita probabilidades a um; Blueprint não copia efeitos passivos |
| Misprint | Bônus ignorado | Convolução exata da distribuição uniforme inteira 0…23, respeitando xMult posterior |
| Business Card | Renda corrente ignorada | Expectativa de renda por figura/retrigger; renda aleatória combinada com pontuação dependente de dinheiro continua explicitamente não suportada |
| Chips permanentes | Stone/Strength perdiam o bônus permanente | O bônus é preservado sem contar novamente o valor nominal ou os 50 de Stone |
| Padrões de mão | Inferia todos os padrões somente pelo nome da mão vencedora | Par pode coexistir com Flush/Straight; Four Fingers aceita Straight e Flush formados por subconjuntos distintos |
| fewest_cards | Menos cartas também quando todas as probabilidades eram zero | Desempate por quantidade somente entre vitórias imediatas garantidas |
| Baralho | Apenas tamanho, preenchido com identidades desconhecidas | Histograma público sem ordem/IDs; validação da soma e tratamento separado das Stone |
| Validação | Conversões int/default podiam esconder contadores ausentes | Mãos, descartes, dinheiro e níveis necessários são validados; efeitos mecânicos não representados geram causa explícita |

Os testes de referência também executam a função calculate_joker extraída do
Balatro.exe instalado, em LuaJIT, com objetos públicos artificiais. O código do
jogo não é copiado para o repositório e nenhum RNG/seed da partida é consultado.
Isso conferiu operações e fatores de Wee, Runner, Seeing Double, Triboulet,
Raised Fist e Stencil, inclusive a resolução genérica de xMult deste último.

## Significado das probabilidades e pontuações

Para baralho restante de N cartas, K com um rank retido relevante e d reposições:

    P(ao menos um rank correspondente) = 1 - C(N-K,d) / C(N,d).

A implementação usa o produto do complemento, sem reposição, com precisão
estendida. O teste independente usa math.comb, inclusive d maior que N.
Stone não conta como uma carta que completará aquele rank. Distribuição
ausente é desconhecida, não probabilidade zero.

Essa probabilidade não significa completar uma mão específica, melhorar a
pontuação ou vencer a blind. A heurística de descarte:

1. preserva uma jogada que já vence;
2. joga quando a pontuação mínima atual atende ao alvo restante dividido pelas mãos;
3. preserva cartas com efeitos retidos e exige distribuição conhecida;
4. usa o modelo de ranks somente para High Card e grupos de ranks;
5. considera o evento de rank no orçamento de descartes restantes, com alvo atual fixo e compras sem reposição;
6. na última mão que perderia com certeza, usa um descarte legal disponível, inclusive quando a chance de melhorar é menor que 0,5.

O limite 0,5 é uma escolha explícita de política. Não é uma consequência da
hipergeométrica nem uma prova de que o descarte é ótimo. A decisão expõe o
motivo, a meta média, recursos e probabilidade de rank separadamente.

Lucky, quando suas contribuições têm o mesmo coeficiente, usa:

    X ~ Binomial(n,p)
    pontos brutos = Chips * (Mult_base + lucky_step * X)
    P(fechar a blind agora) = P(pontos creditados >= alvo restante)

O multiplicador de Oops é 2 elevado à quantidade de efeitos passivos ativos;
p é limitado a um. O dinheiro Lucky no transporte ao vivo usa denominador 15,
enquanto o default histórico da FFI continua 20 para preservar os cenários.
Misprint acrescenta variáveis uniformes independentes. Os coeficientes são
escalados pelos multiplicadores posteriores e as massas são convolvidas.
O controle independente enumera 24² resultados de dois Misprints.

O jogo credita floor(Chips * Mult) por jogada. Portanto:

    expected_score = E[pontos brutos]                 # campo histórico
    expected_awarded_score = E[floor(pontos brutos)] # usado no desempate de pontos
    minimum_score / maximum_score = extremos creditados

Em geral E[floor(S)] difere de floor(E[S]). win_probability refere-se apenas
a fechar a blind com a jogada atual; win_probability_scope deixa isso explícito.
Não é a probabilidade de vencer somando todas as mãos futuras.

## Escopo e limites

O núcleo mantém avaliação de ações atuais e prioridade lexicográfica. A política
normal ainda compara vitória imediata, crescimento permanente, dinheiro e pontos;
não estima o valor ótimo de toda a rodada. A troca considera pares de posições,
portanto não garante a melhor permutação global nem combina várias preparações.

Continuam fora do modelo as combinações Lucky com multiplicadores intercalados
na pontuação de cartas e certas distribuições conjuntas de renda/pontuação. A
distribuição Misprint tem limites explícitos de tamanho. Os testes não demonstram
cobertura de todos os coringas, vouchers, baralhos, bosses ou modificações.

Flint, Arm, Ox, Tooth, Eye, Mouth, Serpent, Verdant Leaf e Amber Acorn ativos
exigem campos/regras ainda ausentes e agora são rejeitados com a causa. Hook
com efeitos retidos, Observatory com planetas e Plasma também são rejeitados.
Cerulean Bell ainda valida a carta forçada depois da escolha; pode interromper
se a escolha do C não a incluir. A solução completa exige uma restrição nativa
de seleção, não substituir a ação em Python.

O histograma e a remoção de identidade sob cartas viradas estão no módulo Lua.
Uma instância do jogo já aberta só recebe essas mudanças quando carregar o
módulo atualizado, normalmente no próximo reinício. Até lá, a ausência de
histograma impede o descarte automático dependente dessa distribuição.
O transporte BalatroBot opcional mantém as suas lacunas de propriedades/texto;
a revisão do fluxo ativo usa Derisor Bridge.

## Reprodução

Na raiz do Derisor:

    make check-all
    make sanitize
    make check-pair PYTHON=venv/bin/python

Na raiz do derisor-bridge:

    DERRISOR_ROOT="/caminho/para/Derisor" python3 -m unittest discover -s tests -v

A suíte de transporte abre servidores somente em localhost. Os testes do
extrator e do jogo usam a biblioteca LuaJIT local e informam skip quando ela
ou o jogo não estão disponíveis. A fixture real funciona sem o jogo aberto.
As saídas e evidências desta revisão ficam em tests/results/integration-audit-2026-10-24/.
