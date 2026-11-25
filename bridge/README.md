# Derisor Bridge

Ponte local entre Balatro, Pairplay/Buyer e o motor C do Derisor. O pacote fica neste repositório em `bridge/`; usa Lovely para carregar o mod Lua e uma API HTTP restrita ao loopback. A ponte observa o jogo e encaminha comandos tipados aos callbacks nativos. Ela não executa Lua enviado pelo cliente.

## Arquitetura e limites de segurança

O mod publica fatos públicos a cada 200 ms e anuncia ações disponíveis para a fase. Um worker LÖVE separado lê e grava JSON em `derisor_bridge/` dentro dos dados salvos do Balatro. O loop visual não espera pela API ou por arquivos. O servidor HTTP escuta somente em `127.0.0.1:8765` e troca snapshots/comandos pelo diretório IPC.

Cada ação contém apenas um tipo fixo e IDs observados. Lua compara a sessão e `action_revision` antes de executar, resolve novamente os IDs nas áreas atuais e chama callbacks normais do Balatro depois de revalidar regras, disponibilidade e seleção. O servidor também rejeita revisões antigas, campos desconhecidos, IDs duplicados, chaves de idempotência reutilizadas com outro payload e uma segunda ação enquanto a anterior está pendente.

O snapshot não publica seed, estado RNG, ordem do baralho de compra, identidade de cartas viradas nem blinds futuras. O histograma `remaining_deck_counts` não identifica instâncias e deve somar `deck_count`; a observação de cartas fechadas não correlaciona identidade pelo ID ao longo do tempo. A biblioteca C só recebe decisões durante `SELECTING_HAND`. Cenários sem modelo no C falham com causa explícita; não há pontuação substituta em Python.

## Instalação e operação

Requisitos: Steam com Balatro instalado via Proton, Proton Experimental, Python 3, `curl`, `unzip`, `file` e um motor Derisor compilado em `.build/libderrisor.so`. O instalador usa Lovely v0.10.0, testa o ZIP e valida que o DLL extraído é PE32+ x86-64. Ele para se encontrar `winmm.dll`, `version.dll` ou `Mods/derisor-bridge` preexistentes, sem sobrescrevê-los.

```sh
./bridge/install.sh       # uma vez; instala Lovely e o mod
./bridge/start.sh         # inicia a API e solicita Balatro pelo Steam
./bridge/diagnose.sh      # mostra processos, instalação, health e logs
./bridge/stop.sh          # encerra somente a API
./bridge/uninstall.sh     # após fechar Balatro; remove apenas os arquivos gerenciados
```

O jogo precisa reiniciar para carregar alterações de Lua. A API localiza o motor atual deste repositório automaticamente; use `DERRISOR_ROOT=/caminho/para/Derisor` para outro caminho. A porta pode ser trocada com `DERISOR_BRIDGE_PORT`; Pairplay aceita `--endpoint`/`DERISOR_BRIDGE_URL`. O diretório IPC é detectado nas localizações Steam usuais ou pode ser definido por `DERISOR_IPC_DIR`.

`install.sh` não instala Steamodded e não altera saves nem configurações da conta Steam. `uninstall.sh` exige o marcador criado pelo instalador e compara o SHA-256 do DLL antes de removê-lo. Se Balatro estiver aberto, feche-o normalmente antes de desinstalar. Os scripts não foram executados neste workspace; a instalação depende da presença local de Steam/Balatro.

## API HTTP v1

Todos os envelopes usam `schema_version: 1`; `api.schema.json` descreve as ações e os formatos comuns. Respostas não são armazenadas em cache.

| Rota | Conteúdo |
|---|---|
| `GET /health` | Processo, conexão/heartbeat Lua, sessão, fase, versão e diagnóstico IPC. Heartbeat com mais de 4 s é stale. |
| `GET /state` | Snapshot público atual, revisões e `actions_available`. |
| `GET /actions/available` | Fase, revisões e ações anunciadas com parâmetros/IDs da observação. |
| `GET /decision` | Decisão do adaptador C sem executá-la; aceita `fewest_cards=true\|false` e `allow_discard=true\|false`. |
| `POST /action` | Envia ação JSON limitada e revisão esperada. Use `Idempotency-Key`. |
| `GET /action/{request_id}` | Consulta o resultado se o POST retornar `202 pending`. |

O POST exige `Content-Type: application/json`, um envelope com somente `schema_version`, `expected_revision` e `action`, e corpo até 16 KiB. A ação deve corresponder a um dos tipos descritos em `api.schema.json`; código executável/campos desconhecidos são rejeitados. Uma solicitação pode esperar até 15 s e então retornar `202`; consultar a pendência não a reenvia. Pairplay espera até 60 s e, em timeout, para sem repetir uma ação ambígua.

```sh
curl --fail-with-body http://127.0.0.1:8765/health
curl --fail-with-body http://127.0.0.1:8765/state
curl --fail-with-body http://127.0.0.1:8765/actions/available
curl --fail-with-body \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: hand-001' \
  -d '{"schema_version":1,"expected_revision":12,"action":{"type":"play_cards","cards":["hand:42","hand:43"]}}' \
  http://127.0.0.1:8765/action
```

O vocabulário abrange início/continuação de run; seleção e skip de blind; jogar, descartar e selecionar cartas; compra, compra e uso imediato, venda e reroll; consumíveis; ordenação de mão/coringas; resgate; escolhas/skip de pacote; e retorno ao menu. A ação `skip_blind` só é anunciada quando há tag visível na oferta atual. `start_run` exige autorização explícita com seed para substituir save existente. `return_to_menu` só abandona run criada pela API com `run_id` correspondente.

## Conversão para o motor C e dados do Buyer

`engine_adapter.py` converte a observação pública em `GameState`, `Card`, `Jocker` e `Item` da fachada FFI existente. Ele verifica tipos/faixas, ranks, naipes, enhancements, editions, seals, histogramas, alvos de cartas e associação slot/ID antes de traduzir uma ação C. Os valores correntes de Jokers vêm de `visible_properties` e dos caminhos catalogados em `human_data`; um valor obrigatório ausente interrompe a decisão.

O módulo C continua sendo a fonte da estratégia de mãos. Pairplay usa o conversor deste pacote por padrão e carrega o motor C do repositório atual; `DERISOR_BRIDGE_PROJECT` pode apontar a outra cópia do conversor. O endpoint `/decision` permanece para compatibilidade. The Serpent é modelada como reposição de até três cartas após cada jogada ou descarte. Os limites conhecidos incluem Plasma Deck, The Ox, Amber Acorn, certos efeitos de The Hook e quaisquer cartas/Jokers/blinds fora dos modelos publicados pelo C. Ações manuais validadas continuam disponíveis mesmo quando `/decision` não suporta o cenário.

O estado também publica ofertas e preços atuais, inventário, vouchers, composição pública do deck, pools de geração sem sortear RNG, economia, próxima blind já revelada, tags visíveis de skip, dados/alvos de pacotes e campos usados pelo Buyer. O extrator não chama os geradores aleatórios. A execução de compras é feita pelo `--auto-buy` de Pairplay, que relê o estado após cada etapa. `--shop-advice` apenas imprime recomendações.

## Registro de partidas manuais

Depois de atualizar a parte Lua instalada e reiniciar a Bridge, use a aba **Partidas** de `make graph-editor` para ativar a captura. A API registra as escolhas do jogo mesmo sem Pairplay. A revisão fica disponível após a vitória, derrota ou saída observada. O registro é local, com descarte e exportação no editor. Registros com mais de 14 dias expiram na inicialização da API.

As rotas abaixo são independentes do contrato de ações v1. [Esquema do registro](learning.schema.json)

| Rota | Operação |
| --- | --- |
| `GET /learning/v1/capture`, `PUT /learning/v1/capture` | Consultar ou alterar a captura local. Envie `{"enabled":true}` para ativar. |
| `GET /learning/v1/runs`, `GET /learning/v1/runs/{id}` | Listar partidas ou consultar uma partida. |
| `GET /learning/v1/runs/{id}/events?after=0&limit=25` | Ler eventos paginados pelo campo `sequence`. |
| `POST /learning/v1/runs/{id}/analyze`, `GET /learning/v1/analyses/{id}` | Analisar com o perfil informado em `profile` e acompanhar o resultado. |
| `POST /learning/v1/analyses/{id}/incorporate` | Publicar sugestões selecionadas com `profile`, `expected_revision`, `suggestions` e o cabeçalho `Idempotency-Key`. |
| `DELETE /learning/v1/runs/{id}` | Apagar a partida e sua análise local. |

Escolhas humanamente observadas, ações da API e mudanças de origem incerta são identificadas no relatório. A confirmação depende de uma transição pública compatível com a ação. Um registro iniciado em partida aberta ou retomada aparece como parcial. A primeira análise compara até oito escolhas com o motor e testa efeito por alteração pública de contadores, níveis ou baralho. Os ajustes de conexão afetam a valoração do canal e o C continua calculando pontuação e legalidade.

## Testes e validação real

Os testes sintéticos cobrem API/envelopes, IPC, retry de rename, sessões, revisão stale, idempotência, ações, extrator Lua, conversão C, limites de informação e regressões de catálogos. Controles do jogo instalado são separados e fazem skip quando Balatro/LuaJIT não estão disponíveis. Eles não afirmam que uma ação foi validada em jogo real.

```sh
DERRISOR_ROOT="$PWD" python3 -m unittest discover -s bridge/tests -v
make check-bridge PYTHON=venv/bin/python
```

Para validação em Balatro: reinicie o jogo, confirme `balatro.connection == "connected"` em `/health`, consulte `/state` e `/actions/available`, envie uma única ação legal com a revisão atual e releia `/state` até aparecer a transição. Não repita um POST que terminou sem confirmação; verifique `GET /action/{request_id}` e depois o novo snapshot.

Logs ficam em `bridge/logs/api.log` e `bridge/logs/process.log`; erros de bootstrap/worker Lua aparecem em `derisor_bridge/` nos dados do jogo. `DERISOR_PROTON_LOG=1 ./bridge/start.sh` ativa log temporário do Proton em `~/steam-2379780.log`.
