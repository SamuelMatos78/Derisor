# Auditoria de cartas ocultas — 2026-10-28

O novo caminho usa composição pública, causa observada de virar a carta e ordem Rank/Suit confirmada. O C avalia a mesma ação em hipóteses da mão atual e aplica sua prioridade original. Pontuador, corpo anterior de decisão e política visível foram preservados; o módulo uncertainty.c concentra a extensão.

Rank/Suit/Rank foram executados no jogo real sem consumir recursos. A run teve **16 pontuações visíveis exatas, cinco blinds vencidas e nenhuma divergência**. Não apareceu carta oculta antes da parada; portanto não se atribui desempenho oculto real a esta run. A The Mouth da Ante 2 ficou em **920/1600**, com três mãos e quatro descartes: sua exigência pública Two Pair é traduzida, mas o C não retorna descarte quando nenhuma mão pontuável permitida existe. A execução permanece parada, sem ação alternativa inventada. O stale-state da loja e a primeira rejeição da Mouth estão preservados.

Os 13 controles novos cobrem enumeração/amostragem conjunta, restrições de ordem, anti-clarividência, orçamentos e consumíveis. O teste adverso de empate documenta a correção de 1/2 para 1/3 de Pair. O replay público antigo da House consumiu cerca de 0,242 s e 39.056 KiB RSS em processo frio, com 128 hipóteses/28.800 avaliações; é um replay sem ordem verificada, não medição de partida ou vitória.

O checkpoint passou por 125 testes Python e ASan/UBSan; a entrega final com preços passou por 133 testes Python e 76 da ponte. Ainda não há planejamento de descarte oculto; alvos desconhecidos de consumíveis são excluídos; desempates privados de ordenação usam hipótese de permutabilidade. A máscara da Mouth aceita os nomes ingleses públicos e interrompe quando o rótulo está ausente ou incompatível.

[Dados, fontes, limites e verificação](../tests/results/hidden-2026-10-28/verification.json). [Uso e modelo](hidden-cards.pt-BR.md).
