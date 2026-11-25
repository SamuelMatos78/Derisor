# Decision quality regression / Regressão de qualidade

See verification.json, game1/analysis.json and the Portuguese report in docs/decision-quality-audit.pt-BR.md. Raw public snapshots and complete Buyer reports are retained in game1/events.jsonl.gz; console output is compact. analyze_events.py reconstructs stable score deltas. Raw favorable and unfavorable synthetic trials remain in control-before.json and control-after.json. Their frequencies are conditional one-Blind model results, not live run-win rates.

A tentativa retomada teve 39 jogadas conferidas: 37 previsões exatas e 2 verificações de limite inferior, sem divergências. Começou na Big Blind da Ante 1, com um intervalo manual para The Mark. Venceu 12 blinds sob controle do agente e chegou à The House da Ante 5, com todas as cartas ocultas. A partida está preservada antes da primeira ação dessa boss. Não se declara conclusão nem vitória da run. A segunda tentativa ainda não começou.

Pausas, recomeços do mesmo processo e a intervenção manual permanecem no registro. Não são contados como novas runs. Nenhuma identidade oculta, save privado, seed/RNG ou ordem futura do baralho foi incluída. O fixture Wheel é público; as substituições de identidade usadas nos testes são sintéticas, sem inferir a identidade real da carta virada.
