# Derisor — configurador de políticas para Balatro

Derisor oferece um editor local para configurar perfis e políticas de compra,
Skip e jogo no Balatro. O editor simula decisões com o perfil escolhido; a
Bridge pode conectá-lo à partida aberta e registrar escolhas humanas para
sugerir ajustes explicáveis. O jogador revisa as sugestões antes de publicá-las.

Perfis versionados reúnem preferências, fórmulas e políticas. O editor permite
simular decisões com esse perfil; Buyer e Pairplay o aplicam para recomendar ou
executar ações no jogo. Assim, a engine aprende padrões de decisão humanos e
reproduz as preferências escolhidas sem alterar o código. [Editor de perfis](human_data/buyer/GRAPH-EDITOR.pt-BR.md) · [Captura e análise da Bridge](bridge/README.md) · [Plano e estado da configuração](configPlan.md).

No núcleo, o motor C recebe o estado observado, avalia relações e estatísticas
atuais e retorna **uma ação imediata estruturada**. Python descreve os fatos e
transporta os dados; a decisão permanece em `choose_action`/`evaluate_action`.

## Nota do desenvolvedor
	O Derisor é um algoritmo capaz de seguir politicas e usar Horizon Supression em um mar de probabilidades que é o Balatro
Ainda está em desenvolvimento e ignora elementos por ainda não estarem devidamente representados no ambiente mas já é capaz de vencer partidas
o projeto ainda seguirá em desenvolvimento além de eu adicionar politicas refinadas de decisão como um perfil utilizavel

## Quickstart — configurar políticas

Requisitos: compilador C11, `make` e Python 3.10+. Na raiz do projeto, inicie
o editor:

```sh
make graph-editor
```

Abra `http://127.0.0.1:8766/`. O editor configura e salva perfis localmente;
para simular decisões com o estado da partida aberta ou registrar escolhas
humanas, instale e inicie a Bridge.

## Jogar uma partida

Na primeira execução, instale a ponte com `./bridge/install.sh`. Depois, com uma partida iniciada, execute na raiz do projeto:

Para os benchmarks, selecione o perfil **Derisor (slot 2 nesta instalação)**, preparado com todos os itens desbloqueados. [Configuração do perfil](docs/balatro-profile.pt-BR.md).

```sh
make && ./bridge/start.sh && venv/bin/python -u -m pairplay --live --auto-buy
```

O mesmo processo executa os planos do Buyer, usa Planetas/Tarôs de dinheiro comprados, recolhe pagamentos e entra nas próximas blinds. Tarôs de cartas ficam para a política C durante a mão. Não combina com `--stop-at-shop`. Packs e rerrolagens são avaliados pelo Buyer; itens sem modelo executável ficam excluídos. Para apenas propor a próxima ação, use `--observe --auto-buy` em vez de `--live --auto-buy`.
Para abrir o painel visual read-only do Buyer junto da partida, acrescente `--buyer-debug` (porta padrão `8767`): `venv/bin/python -u -m pairplay --live --auto-buy --buyer-debug`.

Se aparecer `Connection refused` em `127.0.0.1:8765`, inicie a API antes do agente:

```sh
./bridge/start.sh
```

O script inicia a API em segundo plano e espera o Balatro se conectar. A instalação local usa um override de `winmm` exclusivo de `Balatro.exe` para carregar Lovely. Um jogo iniciado sem Lovely precisa ser salvo, fechado e reaberto; reiniciar apenas a API não carrega o módulo Lua.

## Jogar blinds na janela aberta

```sh
make
venv/bin/python -u -m pairplay --live
```

O modo pair usa a Derisor Bridge API local para ler fatos públicos e executar
a ação escolhida pelo C. No modo padrão, compras e transições ficam com você. Use --observe
para propor uma ação sem executar. Dependências, parâmetros e comandos:
[manual em português](pairplay/README.pt-BR.md) e [English](pairplay/README.md).
A [revisão matemática](docs/integration-math-audit.pt-BR.md) documenta as
correções de cópias, fórmulas, arredondamento e política de descarte.

O Pairplay usa **graph-v3** por padrão, inclusive no benchmark: [modelo e validação](docs/buyer-graph.pt-BR.md).

## Avaliação matemática de compras

O [Buyer](Buyer/README.pt-BR.md) avalia loja, substituições legais, pares limitados e economizar com o motor C existente. O avaliador não envia ações; `--auto-buy` executa seus planos pelo pairplay. Inclui probabilidades do baralho/pools, progressão, economia e histórico real por configuração.

```sh
python3 -m Buyer --state tests/fixtures/buyer-shop.json
python3 -m Buyer --endpoint http://127.0.0.1:8765
python3 -m pairplay --live --stop-at-shop --shop-advice
```

A análise ao vivo requer a ponte Lua atualizada e carregada ao reiniciar o jogo. [Fórmulas](docs/buyer-math.pt-BR.md), [cobertura e validação](docs/buyer-audit.pt-BR.md).

## Build e testes

Requisitos: compilador C11, `make`, `libm`, ambiente POSIX/Linux e Python 3.10+
com a biblioteca padrão para a FFI. Os testes visuais legados usam as dependências de
`view/requirements.txt` e Tesseract.

```sh
make                 # .build/test, .build/api-checks e .build/libderrisor.so
make check           # testes C originais, extensões e fachada nativa
make check-python    # integração Python com a biblioteca C real
make check-bridge PYTHON=venv/bin/python  # API, IPC, Lua e conversor C
make check-all       # núcleo C, FFI, Python e regressões da ponte
make check-pair PYTHON=venv/bin/python  # Pairplay e testes da ponte (offline)
make sanitize        # núcleo/fachada com ASan+UBSan; Python/FFI com UBSan
```

O comando de sanitizers desabilita LeakSanitizer por compatibilidade com
ambientes supervisionados por ptrace. `make clean` remove somente `.build`.
O binário anterior ao Makefile foi arquivado em `legacy/bin/test`; os executáveis atuais são gerados em `.build/`.

Para guardar saídas auditáveis:

```sh
make check > tests/results/test-output.txt
make check-python > tests/results/python-test-output.txt 2>&1
make sanitize > tests/results/sanitizer-output.txt 2>&1
```

## Chamada Python

```python
import derrisor
from derrisor import Card, GameState, Jocker

observado = GameState(
    target_score=75,
    cards_in_hand=[Card(id="ace-1", level=14, chips=11, nipe=0)],
    jockers=[Jocker(id="joker-1", mult=4)],
)
decision = derrisor.decide(observado)
print(decision["action"])
# {'type': 'PLAY_CARDS', 'targets': [{'slot': 0, 'id': 'ace-1'}]}
```

`mult=4` descreve o modificador; a soma e a pontuação acontecem em C.
Após executar `decision["action"]` no ambiente, construa outro snapshot
completo **observado** e chame `decide` novamente. O módulo não aplica efeitos,
não executa comandos no jogo e não cria um próximo estado presumido.

A interface usa `ctypes` para carregar `.build/libderrisor.so`, localizada
relativamente ao módulo. `DERRISOR_LIBRARY` permite selecionar outra build.
Cada chamada cria e libera um handle C. Não há espelhamento de `Card`,
`Stateg` ou `List` em estruturas `ctypes`: a ABI usa campos escalares e
strings UTF-8; `evaluate` também envia um vetor de slots `int`.
As constantes são consultadas no C por nome, sem tabela numérica paralela.

O retorno é um `dict` decodificado do JSON versionado emitido pelo C:

- `protocol_version`: versão 1 da interface;
- `action`: única instrução executável, com tipo, slots, IDs e alvos;
- `evaluation`: estatísticas da jogada atual usada para comparar o candidato;
- `inferences`: deduções certas sobre cartas ocultas do snapshot atual.

Os tipos emitidos são `PLAY_CARDS`, `DISCARD_CARDS` (via `decide_blind`),
`USE_CONSUMABLE`, `USE_PLANET`,
`SELL_JOKER`, `SELL_ITEM` e `REORDER_JOKERS`. Slots são índices nas listas
recebidas. Em reordenação, `order` lista slots e IDs originais na ordem
solicitada. `evaluation.play_slots` serve à auditoria: não é uma segunda
instrução para jogar após uma preparação sem observar novamente.

`derrisor.evaluate` audita um candidato usando o mesmo avaliador C;
`derrisor.deck_chance` consulta a probabilidade agregada do baralho restante.
Dados inválidos e combinações não suportadas geram erros explícitos, sem
fallback de inteligência em Python. As dataclasses estão em `derrisor.py`.

## Comportamento verificado

Os cinco cenários de `tests/c/test.c` foram mantidos. As versões Python comparam
mão, índices, probabilidades, expectativas e efeitos com a saída real do
executável C, além de conferir a ação estruturada:

| Cenário original | Resultado via FFI |
| --- | --- |
| Lucky + Red Seal | `USE_CONSUMABLE` nas duas cartas vermelhas; P=18,08%, E(score)=1494, E($)=4 |
| Two Pair vs Straight | Two Pair120 ganha +2 Mult permanente; Straight200 não ganha |
| Venda de A | `SELL_JOKER`: dinheiro20 permite +32 Mult e score528; sem venda16 |
| Damas Steel mantidas | Jogar somente Ás: score1042; Ás+Dama556 |
| Oculta por ordenação | C deduz rank4 com probabilidade1 e escolhe Full House264 |

Os dois cenários novos usam conteúdos reais dos catálogos locais:

1. **Bonus + Foil + Red Seal + Joker (+4 Mult)**, com segundo Ás debuffado e
   Joker Eternal. A carta debuffada forma o Par sem disparar efeitos: **1152**
   pontos, contra **935** jogando apenas o Ás ativo. O C rejeita a venda
   Eternal; `scored` permanece distinto de `debuffed`.
2. **Constellation + Pluto + Joker**. T0 produz `USE_PLANET`, com avaliação
   **171,6**. T1 observado contém High Card nível2 e Constellation x1,3:
   o C pede `REORDER_JOKERS`, avaliando **202,8**. T2 observado com a nova ordem
   produz `PLAY_CARDS`. Reenviar T0 reproduz a primeira decisão.

Fontes: `human_data/cards/enhancements.json`, `human_data/jokers/jokers.json`
e `human_data/consumables/consumables.json`. O texto truncado de Constellation
é complementado por `parsed/joker_guides_raw.json`. Lucky mantém a regra
experimental do baseline (1/20 para dinheiro), apesar do JSON antigo dizer
1/15. Nenhuma regra do baseline foi alterada silenciosamente para conciliar
catálogos.

## Arquivos e limites

`derrisor_api.c/.h` define a fachada; `derrisor.py` faz o transporte;
`tests/test_python.py`, `tests/c/api_checks.c` e `tests/c/extensions_checks.c` verificam a integração.
As primeiras adições ao núcleo foram debuff, Eternal, níveis de mãos, Planet com crescimento
acumulativo, multiplicadores/edições de Joker, venda de item e troca de posições.
A integração pair acrescenta projeções de tarôs/espectrais, os demais
encantamentos, selos, retriggers e mapeamentos de coringas descritos no manual.
Nomes e listas existentes foram preservados. `initial_state` em `tests/c/test.c`
continua sendo apenas um construtor temporário de testes.

O motor cobre um subconjunto explícito do domínio. `decide_blind` acrescenta
uma política conservadora de descarte e permite trocas atuais de coringas,
mantendo vendas desativadas no modo pair. Não
implementa fases de loja, todos os efeitos do catálogo, combinação de várias
preparações ou otimização completa de permutações. Cada candidato precisa de
uma jogada atual válida: uma a cinco cartas e mãos restantes. Reordenação
compara trocas de dois slots. O snapshot público expõe os fatos usados pelo
motor atual; não inclui regras de vouchers nem ante/blind/rodada. Combinações
de renda durante a pontuação com Joker baseado em dinheiro ainda são
rejeitadas, pois exigem uma distribuição conjunta adicional.

Não há busca de estados futuros, rollout, Monte Carlo, MCTS, minimax, beam
search ou enumeração de ramos futuros. A enumeração cobre ações sobre cartas
presentes; efeitos aleatórios são representados por contagens agregadas.

A explicação conceitual em **português e inglês** está em
[arquitetura.md](arquitetura.md).
