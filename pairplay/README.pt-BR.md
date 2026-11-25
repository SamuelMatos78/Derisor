# Pair play com a Derisor Bridge

Padrão: **graph-v3**. Consulte [grafo compilado, ordem das cartas, controles e limites](../docs/buyer-graph.pt-BR.md). O Buyer/Skip observado está em `legacy/Buyer/2026-10-28-connections-v2`. Compile com `make buyer-graph all`; recarregue a API e reabra Balatro para testar a nova ordem de pontuação.

[Correções Window / Leaf e regressões gravadas](../docs/window-leaf.pt-BR.md): grafo do Buyer preservado, descarte terminal de cartas debuffadas e venda nativa de coringa durante a blind.

O fluxo ao vivo padrão usa a API local da Derisor Bridge em `http://127.0.0.1:8765`. Pairplay lê o snapshot público, solicita uma decisão ao motor C existente pela ponte e envia somente a ação retornada, junto com a revisão atual. Compras, seleção de blind, pacotes e resgate de recompensas continuam manuais. O processo espera nessas telas e retoma quando você avançar.

Execute `./bridge/start.sh` para iniciar a API e solicitar Balatro ao cliente Steam. `./bridge/install.sh` instala o mod uma vez. `--fewest-cards` e `--no-discard` são enviados ao mesmo decisor C como opções de política. Para usar o adaptador JSON-RPC antigo, selecione explicitamente `--transport balatrobot` (endpoint `http://127.0.0.1:12346`).

```sh
make
# Inicie a API e o jogo pelo projeto Derisor.
./bridge/start.sh
# Pairplay consulta e joga por essa API.
venv/bin/python -u -m pairplay --observe
venv/bin/python -u -m pairplay --live --stop-at-shop
```

O primeiro comando consulta um snapshot e mostra a ação proposta sem executá-la. `--live` continua até ser interrompido, o jogo acabar ou `--stop-at-shop` chegar a `ROUND_EVAL`/`SHOP`. Use `--max-actions 1` ou `--max-plays 1` para limitar a execução. Configure outro endpoint com `--endpoint`; o padrão também pode ser definido por `DERISOR_BRIDGE_URL`. Para o transporte legado, use `--transport balatrobot` e `BALATROBOT_URL`. O adaptador C fica em `bridge/engine_adapter.py`; `DERISOR_BRIDGE_PROJECT` pode selecionar outra cópia. A ponte verifica revisão e confirmação das ações; se houver erro, para sem adivinhar nem repetir.

```sh
# Executa uma ação da ponte e encerra:
venv/bin/python -u -m pairplay --live --max-actions 1
# Mantém o desempate normal do C por pontuação e desativa descartes:
venv/bin/python -u -m pairplay --live --no-discard
# Overrides existentes de coringas/cartas continuam no transporte BalatroBot:
venv/bin/python -u -m pairplay --live --transport balatrobot --config pairplay/config.example.json
# Registro JSONL opcional dos snapshots filtrados e das ações:
venv/bin/python -u -m pairplay --live --record HS/scenarios/api-run
# Modos offline não conectam a nenhuma API:
venv/bin/python -m pairplay --state meu-snapshot.json
venv/bin/python -m pairplay --replay HS/scenarios/live/<sessao>/case-0001.json
```

A ponte expõe o estado observado e valida as ações contra a revisão usada na decisão. O motor C continua responsável pela seleção e pontuação; Python só transporta a ação entre a ponte e o motor. Somente `SELECTING_HAND` é enviado ao C.

O desempate por menos cartas agora se aplica somente a vitórias imediatas garantidas. Quando a jogada não fecha a blind, sua pontuação continua sendo comparada. Trocas de coringas ao vivo são escolhidas no C e enviadas como permutações completas de IDs. Consulte a [revisão matemática](../docs/integration-math-audit.pt-BR.md).

A ponte expõe contagens públicas de rank/naipe no baralho restante, incluindo Stone, sem ordem de compra, IDs, seed, RNG ou blinds futuras. A soma é validada contra deck_count. Um módulo Lua antigo ainda aberto pode fornecer apenas a quantidade; nesse caso, as identidades continuam desconhecidas e descartes dependentes da distribuição ficam desativados. A identidade sob cartas viradas é omitida; o caminho limitado abaixo pode jogar apenas cartas visíveis sem identificar as ocultas.

O fluxo ativo não importa OCR, capturas de tela, janelas, mouse ou cliques. O adaptador visual anterior permanece inativo em `pairplay/observer.py`, `pairplay/session.py`, `pairplay/vision.py` e `view/`; `pairplay.__main__` não o importa. Esses módulos ficam preservados para testes e registros históricos. O uso da API não exige OpenCV, Tesseract, X11 ou janela de jogo visível.

## Lacunas do transporte BalatroBot legado

Os nomes e efeitos de coringas/consumíveis continuam vindo de `human_data/`. Consumíveis sem mapeamento são omitidos do snapshot e ficam para uso manual; coringa ou blind sem mapeamento interrompe a decisão. O schema `Card` da API informa rank, naipe, aprimoramento, edição, selo, debuff e uma descrição textual, mas não expõe `ability.perma_bonus` nem o total numérico atual de fichas. O adaptador deriva as fichas normais do rank e os efeitos conhecidos de aprimoramentos. Se a descrição indicar explicitamente um bônus permanente, ele é incluído; caso contrário, informe o valor conhecido pelo override existente em `config.cards` (posição começando em 1) ou o motor poderá subestimar essa carta. Atualize overrides posicionais quando a mão mudar.

O schema não fornece campos numéricos brutos como `jokers.cards[].ability.mult` (Spare Trousers/Popcorn) nem `jokers.cards[].ability.extra.chips` (Ice Cream). Quando o texto de efeito da API contém um valor atual único, o adaptador o lê; se não contiver, exige o valor correspondente em `config.jokers` e para caso falte. Valores de venda dos coringas vêm diretamente da API, inclusive para Temperance. As regras de blind preservadas do contrato anterior incluem a exigência de cinco cartas de The Psychic, a validação de efeitos retidos de The Hook e os debuffs conhecidos de naipe/The Plant; outros nomes de blind param com a causa.

O ABI de `GameState` não tem um campo para a quantidade de cartas removidas aleatoriamente por The Hook. Para manter a avaliação atual segura, o adaptador rejeita The Hook quando efeitos de cartas retidas (incluindo Steel/Gold e coringas de carta retida suportados) poderiam alterar a pontuação após a remoção aleatória.

## Verificação

```sh
make check PYTHON=venv/bin/python
make check-python PYTHON=venv/bin/python
make check-pair PYTHON=venv/bin/python
```

`tests/test_derisor_bridge.py` cobre o envio das políticas e ações protegidas por revisão; os testes da própria ponte cobrem a validação da query e a chamada do adaptador C. `tests/test_balatrobot.py` permanece para o transporte legado opcional. Os testes existentes do motor C e Python permanecem nos mesmos alvos. Os testes antigos da integração visual continuam em `check-pair` como regressões de código inativo; não são importados pelo fluxo ao vivo.


## Revisão de pontuação e descartes

The Idol usa o rank e o naipe do alvo público da rodada, enviados em `visible_properties.idol_target_rank_id` e `idol_target_suit_id`; o C aplica o xMult somente às cartas que correspondem aos dois. A ponte Lua precisa ser recarregada para publicar esses campos. Consumíveis disponíveis chegam à lista items do C e seus alvos são preservados. Blueprint e Brainstorm resolvem a cópia no C para cada ordem candidata. Valores dinâmicos vêm de pairplay.api_fields em human_data/jokers/jokers.json; a ausência de valores atuais gera causa explícita.

O registro inclui `discard_pace_target` (pontos restantes ÷ mãos restantes), `current_play_pace_probability`, `redraw_pace_probability_lower_bound`, ganho esperado inferior e motivo. A política C compara a chance de fechar a blind, a chance de cumprir o ritmo médio e o ganho esperado usando apenas contagens públicas do baralho. Se a jogada atual já atinge esse ritmo com probabilidade 1, uma chance positiva, mas incerta, de fechar a blind não basta para gastar o descarte; só uma troca que garante a blind supera esse ritmo já seguro. Não há quota fixa de descartes nem piso de probabilidade de 0,5. Para descartar várias cartas, a probabilidade de ritmo é um limite inferior baseado em testemunhas de uma carta; combinações que dependem de duas ou mais cartas podem elevar a chance real. `discard_rank_completion_probability` e `discard_rank_completion_probability_remaining` são estatísticas de rank separadas, não gates da decisão. A política não simula mãos sucessoras e não afirma ser ótima para a blind inteira.

expected_score preserva a expectativa histórica sem arredondar; expected_awarded_score considera o piso de cada resultado no jogo e é usado no desempate por pontos. win_probability cobre somente fechar a blind com a jogada atual. A revisão lista exemplos exatos, regras verificadas, combinações não suportadas e limites mecânicos de bosses/baralhos.

## Conselho de loja e histórico real

`--shop-advice` imprime o [relatório do Buyer](../Buyer/README.pt-BR.md) quando observa SHOP pronta; não compra. `--stop-at-shop` continua parando em ROUND_EVAL: recolha manualmente o pagamento e execute novamente na loja. Para uma consulta sem ações: `python3 -m Buyer --endpoint http://127.0.0.1:8765`. A ponte Lua atualizada precisa ser carregada ao reiniciar Balatro.

O histórico padrão `Buyer/results/performance.json` guarda deltas reais por mão e versões da configuração. Use `--performance-history CAMINHO` para mudar o destino. A jogada fica pendente antes do envio; somente incremento confirmado de uma mão produz amostra. Lacunas não viram pontos por mão inventados. O histórico sobrevive a `make clean`. Mediana/MAD são diagnósticos; ausência de histórico suficiente não impede a análise pública do baralho.

## Comprar e jogar automaticamente

O monitor read-only do Buyer pode ser aberto junto ao processo: `venv/bin/python -u -m pairplay --live --auto-buy --buyer-debug --buyer-debug-port 8767`. Ele mostra ofertas, conexões, métricas dos planos e a escolha final em `http://127.0.0.1:8767`; exige a Derisor Bridge e não envia ações próprias.

Quickstart na raiz do Derisor, com API conectada e partida iniciada:

```sh
make && ./bridge/start.sh && venv/bin/python -u -m pairplay --live --auto-buy
```

`--auto-buy` executa os planos do Buyer, confirma cada venda/compra observada, usa Planetas/Tarôs de dinheiro comprados, recolhe pagamentos, sai da loja e seleciona a próxima blind oferecida. O Buyer também avalia recompensas de skip visíveis e escolhas de pacote quando o pack abre; alvos de cartas são enviados com a escolha. Tarôs de cartas ficam com a política de consumíveis do C. Mudança de preço/ID/sessão ou estado sem modelo interrompe o processo. Rerrola sob o orçamento descrito abaixo. Efeitos sem executor são excluídos; Hanged Man fica excluído por não possuir executor no adaptador C ao vivo. Não combina com `--stop-at-shop`. `--observe --auto-buy` apenas propõe uma ação. `--max-actions` conta também compras/transições e pode interromper um plano; reiniciar reavalia a loja atual, sem repetir passos antigos. A validação sintética usa o Buyer/C real e API simulada; não afirma compra real no jogo.

Com `--record CAMINHO`, o JSONL guarda snapshots públicos completos e os relatórios integrais do Buyer. O terminal mostra os cinco primeiros planos e seus valores, sem repetir o pool inteiro de geração. A introdução da blind com `block_play` aguarda liberação antes da decisão. Cartas fechadas continuam interrompendo o processo quando o contrato suportado não determina sua identidade.

## Cartas viradas: limite inferior com cartas visíveis

O adaptador nunca correlaciona o ID de uma carta virada com observações anteriores. Com cartas ocultas, envia ao C apenas as cartas visíveis, sem histograma do baralho restante. Preserva capacidade física da mão, mãos/descartes restantes e valores públicos dos coringas. O C existente escolhe a jogada; este caminho limitado desativa descartes e aceita apenas uma jogada cujo mínimo cubra o orçamento de pontos por mão já usado pelo motor.

Omitir uma carta retida só fornece limite inferior para efeitos monotônicos suportados. Blackboard, Raised Fist, Mult retido negativo e multiplicador retido abaixo de um continuam pausando. Mão totalmente oculta, pontos conhecidos insuficientes ou ação preparatória também pausam. Não é suporte geral a identidades ocultas.

`evaluation_scope=visible_cards_only_lower_bound` identifica o caso. `minimum_score` é o limite inferior. Valor esperado completo, máximo, dinheiro esperado e Rainhas retidas ficam nulos; os números referentes apenas ao subconjunto visível recebem prefixo `visible_cards_`. Os slots retornam às posições originais da mão. O registro compara o resultado real com o mínimo, sem contabilizá-lo como previsão exata. O fixture Wheel testa todos os 52 valores/naipes com oito encantamentos e carta comum (468 configurações sintéticas), ações sem cartas ocultas e rejeições conservadoras.

Na leitura IPC, uma janela sem `state.json` durante substituição por rename no Windows é tratada por até três leituras, separadas por 10 ms. Não há reutilização de estado antigo, repetição de POST, tolerância a JSON inválido ou a heartbeat vencido.

## Compras, reroll e packs

`--live --auto-buy` avalia todos os slots superiores atuais, compras conjuntas e packs. Não há reserva obrigatória nem limite padrão de duas trocas. Pesos de Tarôs e cartas de jogar refletem vouchers já adquiridos. Packs/voucher expostos permanecem após reroll; escolhas de pack são avaliadas depois de abertas, sem nova cobrança.

Leia [o modelo e seus limites](../docs/buyer-market.pt-BR.md). Reabra o jogo para carregar alvos de packs e `shop_analysis.market_schema_version=1`.

The Arm usa `max(1, nível observado da mão - 1)` na entrada do adaptador para uma decisão; os níveis reais são relidos após jogar. Preparação com Planeta ainda retido permanece um caso explicitamente não suportado. A pontuação C não foi alterada.

## Cartas fechadas: Rank/Suit e probabilidades

Com o Lua atualizado, `visibility.schema_version=1` ativa a inferência conjunta no C. `--hidden-sort rank` (padrão) e `--hidden-sort suit` observam os botões nativos antes da decisão. Reabra Balatro para carregar a atualização. A mão totalmente fechada passa a receber uma ação probabilística sem consultar identidades reais; o pontuador e a prioridade lexicográfica existentes são reutilizados. Leia [modelo, limites e registros](../docs/hidden-cards.pt-BR.md). A seção anterior de limites inferiores descreve a compatibilidade com módulos Lua antigos.

## Benchmark Red Deck com 20 seeds

`python -u -m pairplay.benchmark` agenda D0000000 até D0000019 a partir do menu principal. Registra resultados reais e históricos por run; Skips por recompensas visíveis estão habilitados; use `--no-skips` como controle. Consulte [protocolo, retomada e limites](../docs/seed-benchmark.pt-BR.md).

Para comparar o perfil agressivo do Buyer, selecione-o explicitamente. O manifesto registra o perfil e a retomada exige a mesma configuração.

```sh
python -u -m pairplay.benchmark --buyer-risk-profile aggressive --output /tmp/derisor-benchmark-aggressive
```

Confira a configuração sem iniciar partidas com `--dry-run --buyer-risk-profile aggressive`.
