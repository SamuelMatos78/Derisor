# Buyer connections-v2 — validação de 2026-10-28

O Buyer anterior foi preservado em `legacy/Buyer/2026-10-28-joint-market-v1`, incluindo a biblioteca nativa anterior. Os dez arquivos do núcleo estratégico C e `derrisor.py` permanecem idênticos; somente a interface C ganhou consultas opcionais em lote para classificar/pontuar ações atuais. Os patches completos e hashes estão nesta pasta.

Passaram os controles nativos, 187 testes Python do projeto e 81 da ponte instalada. O registro de sanitizers cobre o mesmo código nativo, num checkpoint anterior de 182 testes Python; os testes finais cobrem os ajustes posteriores de recursos e contadores. Consulte `verification.json` e `provenance.json`.

## Tempo e memória

Na primeira loja pública do benchmark, o controle v1 isolado levou 10.730 s e 26744 KiB. O replay final connections-v2 levou 2.391 s e 27904 KiB. Ambos recomendaram comprar `jokers:1461` (Raised Fist). É um caso, sem repetição estatística nem alegação de melhores compras. O replay adicional do Legacy é reproduzível, mas compartilhou CPU com o replay complexo; não é uma comparação isolada.

Uma loja pública mais complexa levou 31.616 s e 37572 KiB, recomendando `open_pack` em `boosters:13419`. O custo ainda é material. Não foram iniciadas novas seeds, compras ou Skips nesta revisão. A primeira derrota antiga continua preservada; ela não mede a política nova.

## Controles e limites

`ablations.json` e `deal-equivalence-ablation.json` preservam controles de cache e seleções; os testes finais verificam transporte em lote contra a consulta escalar, contextos monetários, cartas restantes, descartes, renda por mãos, cartas retidas, compras/vendas de recursos e Throwback. A redução preliminar a três ações por tipo subestimou Raised Fist e foi removida; seu resultado fica em `initial-development`, para não ocultar a falha. A agregação de mãos usa aproximação IID e não prova ótimo global ou taxa de vitória. Tags não modeladas não justificam Skip. Detalhes: [modelo](../../../docs/buyer-connections.pt-BR.md).

## Reproduzir e testar no jogo

Da raiz, replay sem conexão:

```sh
python3 tests/results/connections-2026-10-28/replay_shop.py --root . --input tests/results/connections-2026-10-28/first-shop.json --output /tmp/buyer-current
python3 tests/results/connections-2026-10-28/replay_shop.py --root legacy/Buyer/2026-10-28-joint-market-v1 --input tests/results/connections-2026-10-28/first-shop.json --output /tmp/buyer-legacy
```

GETs reais confirmaram a ponte conectada em SHOP, Ante 4, $9; o processo aberto ainda usa o Lua anterior (`skip_schema_version` ausente). Salve e reabra Balatro, continue a partida e execute:

```sh
python -u -m pairplay --live --auto-buy --record Buyer/results/connections-debug/events.jsonl
```

Para a série Red Deck D0000000…D0000019, comece no menu principal e mantenha a saída nova separada:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-connections-v2
```

`--no-skips` e `--buyer-model legacy` são controles disponíveis. O `legacy` da CLI usa o estimador anterior com a integração atual; o diretório arquivado preserva o código original. A revisão automática rejeitou o teste `--observe --auto-buy` por possível despacho de compras; foi concluída a alternativa segura de GET e cálculo offline. Ações reais desta versão aguardam o teste no Balatro.
