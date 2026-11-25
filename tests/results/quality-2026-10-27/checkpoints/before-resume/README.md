# Decision quality regression / Regressão de qualidade

See verification.json and game1/analysis.json. Full public snapshots and complete Buyer reports are retained in game1/events.jsonl.gz; console output is compact. All synthetic trials, including policy regressions, are retained in control-before.json and control-after.json. Their frequencies are conditional one-Blind model results, not live run win rates.

O teste real começou na Big Blind da Ante 1 de uma partida já aberta. Foram comparadas 19 mãos, com 19 pontuações exatamente previstas pelo C; sete blinds foram vencidas. A tentativa pausou na The Mark por carta oculta. Não foi concluída uma run nem iniciada a segunda tentativa. Nenhuma identidade oculta, seed/RNG ou sequência futura de cartas foi lida.

As duas pausas anteriores na introdução de blind são preservadas nos logs; a espera foi corrigida e a mesma tentativa retomada, sem contar como novas partidas. O teste Fortune Teller da ponte agora usa allow_discard=False para isolar sua comparação numérica 1496→1496 da política de descarte modificada. Nenhum valor de pontuação esperado desse teste foi alterado.
