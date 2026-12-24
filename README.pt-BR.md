# Derisor

[Read in English](README.md)

Derisor é um motor local de decisão e um editor de políticas para **Balatro**. Uma jogada que bate a meta da próxima blind ainda pode sair cara se sacrificar um coringa que cresce, um consumível útil ou o caixa da próxima loja. O Derisor torna essas escolhas inspecionáveis: você pode editar a política, conferir a recomendação com um estado conhecido e decidir se quer que o agente execute a ação. O motor não usa um modelo de linguagem.

## Experimente sem abrir o jogo

No Linux, instale compilador C11, Make e Python 3.10 ou superior. Na raiz do repositório:

```sh
make graph-editor
```

Abra http://127.0.0.1:8766/. No [Editor de Grafos](human_data/buyer/GRAPH-EDITOR.pt-BR.md), selecione um coringa para ver suas relações ou use Shift + clique em vários itens para comparar uma build. Mude a ante final para ver como o editor avalia efeitos que acumulam valor. Esse preview usa um baralho padrão de 52 cartas, não o da partida aberta.

Em outro terminal, experimente o Buyer com um cenário de loja salvo no repositório:

```sh
python3 -m Buyer --state tests/fixtures/buyer-shop.json
```

## Da observação à ação

```text
Balatro → Bridge Lua/HTTP local → Pairplay → uma ação → nova observação
                                     ├─ motor C de pontuação e decisão da mão
                                     └─ Buyer / Skip e perfil de políticas ativo
```

- **O motor C** pontua a mão atual e compara ações suportadas sobre as cartas observadas. A [interface Python](derrisor.py) passa o estado por uma interface C pequena e recebe uma resposta versionada com ação, avaliação e inferências certas. Ela não duplica as fórmulas de pontuação.
- **Buyer e Skip** usam um grafo compilado de relações e eventos para priorizar candidatos. Adicionar cartas, por exemplo, alimenta o crescimento do Hologram; a existência dessa relação não quer dizer que o coringa sempre compensa. O grafo usa ante, orçamento, composição do baralho e valores atuais no modelo. A [documentação matemática](docs/buyer-graph.pt-BR.md) explica a agregação de resultados ponderados e os limites da hipótese de independência.
- **O editor de políticas** permite ajustar um perfil versionado sem reescrever o motor de pontuação. A Bridge pode registrar decisões humanas para análise, mas os ajustes sugeridos passam por revisão antes de serem publicados. Depois de cada ação, o Pairplay volta a observar o jogo em vez de presumir a mão, o saldo ou a loja resultante.

## Conecte a uma partida

O modo ao vivo requer Balatro instalado via Steam/Proton Experimental no Linux, além de `curl`, `unzip` e `file`. Usa o mod Lua carregado pelo Lovely e uma API local, não o adaptador antigo de OCR. Consulte [instalação e diagnóstico da Bridge](bridge/README.md) antes de instalar.

```sh
make
./bridge/install.sh   # primeira instalação
./bridge/start.sh
```

Inicie ou retome uma partida e comece pelo modo de observação, que recomenda sem executar:

```sh
python3 -m pairplay --observe --auto-buy
```

Para jogar mãos e executar compras e transições suportadas, use `python3 -m pairplay --live --auto-buy`. O [manual do Pairplay](pairplay/README.pt-BR.md) detalha os modos e seus limites. Para comparações controladas, siga a [configuração do perfil de benchmark](docs/balatro-profile.pt-BR.md) em vez de presumir que o jogo já tem todos os itens desbloqueados.

## Chame o motor C pelo Python

Execute `make` antes. O exemplo retorna uma única ação proposta a partir de um estado sintético:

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

Depois de aplicar uma ação, chame `decide` com um novo estado observado. A avaliação explica a proposta; não é uma segunda instrução para executar. Use `derrisor.evaluate` para inspecionar um candidato ou `derrisor.deck_chance` para consultar probabilidades agregadas do baralho.

## Evidências e limites

```sh
make check-all   # C, Python/FFI e testes offline da Bridge
```

- Em um [replay controlado do grafo contextual](tests/results/context-graph-2026-10-29/README.pt-BR.md), a mediana caiu de **0,613 s para 0,264 s** e as avaliações nativas caíram de **43.776 para 8.782**, com as mesmas previsões na comparação. Os dois caminhos usaram o mesmo horizonte de 24 blinds, oito amostras de mão atual e cinco coringas suportados.
- Em uma [comparação anterior do graph-v3](tests/results/graph-2026-10-28/README.pt-BR.md), o cálculo de probabilidade isolado ficou mais rápido, mas a loja completa levou **4,041 s contra 3,764 s** naquele cenário. Acelerar um cálculo não garante acelerar a loja.

São medições históricas de cenários e revisões específicos, não taxas de vitória ao vivo. O motor C avalia escolhas do estado atual; o Buyer faz projeções com um modelo de pontuação explícito, sem buscar partidas futuras completas. A Bridge não revela seed, estado do RNG, ordem do baralho nem identidade de cartas viradas. Efeitos sem suporte podem ficar com o jogador ou interromper a decisão. Veja a [interface nativa](derrisor_api.h) e o [protocolo de avaliação por seeds](docs/seed-benchmark.pt-BR.md).
