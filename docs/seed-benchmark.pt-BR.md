# Benchmark Red Deck: D0000000–D0000019

O padrão ativo é **graph-v3**, com Skip habilitado. `graph-fast` foi uma implementação experimental com outra política e não é uma opção válida no CLI atual. Use uma pasta nova por versão e não retome séries antigas com código ou política diferentes. [Aceleração exata e validação](buyer-fast-graph.pt-BR.md).

Histórico: `Buyer/results/d0000000-d0000019` registra a versão **connections-v2**. Seus resultados e manifesto permanecem preservados; não misture nem retome essa série sob graph-v3. Consulte [modelo e limites de connections-v2](buyer-connections.pt-BR.md).

O script agenda **20 seeds literais**, de D0000000 a D0000019, com sufixos decimais de sete dígitos. Usa Red Deck, stake 1 e perfil Derisor com todos os itens desbloqueados. As regras dinâmicas de elegibilidade continuam sendo as do jogo. Esta é a configuração solicitada, sem alegação de cumprir outros requisitos não informados de benchmarks da comunidade.

Com Balatro no **menu principal**, perfil Derisor selecionado e Lua atualizado:

```sh
python -u -m pairplay.benchmark --output Buyer/results/d0000000-d0000019-graph-v3
```

`--buyer-debug` abre o monitor somente no primeiro processo de jogo e usa a mesma aba durante as seeds seguintes. O servidor local é reiniciado a cada run; a aba reconecta ao processo seguinte. A porta padrão é 8767; escolha outra com `--buyer-debug-port` se ela já estiver ocupada.

O início usa o callback nativo com a seed informada e Red Deck. A seed é entrada do benchmark e rótulo do histórico; ela não é publicada como observação estratégica nem enviada ao pontuador. Não há leitura do RNG, sequência futura ou save para antecipar cartas.

O script não substitui uma run ativa. Invocar o benchmark no menu inicia partidas novas e substitui o save do perfil Derisor, como o botão Nova Partida. Os resultados das tentativas anteriores são registrados antes de avançar para a próxima seed. Uma falha do agente pode encerrar a tentativa e avançar pela função nativa de voltar ao menu, validando o `run_id` que o próprio script iniciou; isso é registrado como falha, não como derrota normal ou Skip.

Para conferir a lista sem conectar ao jogo:

```sh
python -m pairplay.benchmark --dry-run
```

Cada seed recebe `events.jsonl`, `terminal.jsonl`, `performance.json`, histórico próprio da Eye e `result.json`. O diretório principal contém `manifest.json`, hashes da biblioteca C/código/parâmetros, protocolo e resumo. O console informa o caminho do log ao começar cada tentativa. A série pode ser retomada com `--resume`; código, perfil e parâmetros devem permanecer compatíveis para não misturar versões no mesmo resultado.

O resumo separa vitórias, derrotas reais, falhas do agente e partidas pendentes. `game_win_rate = vitórias/(vitórias+derrotas)`; `strict_success_rate = vitórias/tentativas`, incluindo falhas no denominador. Não são atribuídos resultados a seeds ainda não jogadas. Interrupção ou mudança externa de identidade da run não provoca abandono de uma partida alheia.

O padrão usa a amostragem do Buyer em `human_data/buyer/market.json`. `--buyer-offer-samples 8` reduz o custo de cálculo e aumenta o erro amostral; o valor fica registrado no protocolo. `--timeout SEGUNDOS` é um limite opcional por tentativa; zero, padrão, não impõe limite. Compras complexas podem levar minutos: o replay público completo com 32 amostras foi medido separadamente, sem confundir custo offline com taxa de vitória.

**A série não foi executada durante a preparação do script.** Foram testados a lista de seeds, o transporte do início, os callbacks, a identidade de run, a retomada e a classificação de resultados com API simulada e Lua.