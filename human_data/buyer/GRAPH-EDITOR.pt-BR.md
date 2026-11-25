# Buyer Graph Editor (Raio X)

O editor local transforma `human_data/buyer/generated/graph.json` em uma rede visual dos coringas, consumíveis, vouchers e packs. Ele usa as imagens já existentes em `human_data/` e oferece uma segunda visão para recompensas de Skip.

## Iniciar

Na raiz do Derisor:

```sh
make graph-editor
```

Abra `http://127.0.0.1:8766/`. O servidor usa apenas a biblioteca padrão do Python, escuta somente em loopback e não depende da API do Balatro. Para escolher outra porta, defina `BUYER_GRAPH_EDITOR_PORT`.

## Grafo de itens

- Clique em um item para realçar suas relações e abrir descrição, imagem, propriedades públicas e eventos de crescimento conhecidos.
- Use Ante e dinheiro para avaliar a fórmula das relações manuais no contexto atual.
- Arraste itens, faça zoom e filtre por categoria ou nome.
- Crie uma ligação de atração ou repulsão. Sua força assinada é `sinal × limitar(base + por_Ante × (Ante − 1) + por_$100 × dinheiro / 100, 0, 5)`.
- A ligação editada substitui a polaridade e o peso-padrão daquele par; remova a edição para restaurar a relação compilada.

As conexões automáticas agora são derivadas de **produtores e consumidores de eventos**, em `connection_rules.json`. Elas usam as quantidades reais dos efeitos: +0,25 XMult por carta adicionada ao Hologram, +0,1 por Planeta usado em Constellation, +3 de valor de venda por rodada no Egg, e assim por diante. Compartilhar a palavra “Mult” já não cria uma atração unitária.

**Build com vários itens:** use Shift + clique no grafo ou o botão “Adicionar à build”. Os itens aparecem numerados; o painel mostra o potencial conjunto, as relações que o compõem e a acessibilidade pelo preço base. “Ante final” e “Mãos por blind” controlam o cenário. O preview usa explicitamente um baralho padrão de 52 cartas; ele não lê a partida aberta. As disponibilidades de Straight e Two Pair desse cenário são combinatórias exatas, não frequências de mãos efetivamente jogadas.

O potencial de um evento é `log1p(eventos esperados × incremento / referência do contador)`. Para um gerador por rodada, a média acumulada no horizonte R é `taxa × (R + 1) / 2`; um item de uso único não é multiplicado por R. O horizonte até a Ante final favorece oportunidades progressivas cedo. As referências de Chips/Mult/XMult ficam explícitas no JSON; **potencial é prioridade de cálculo, não pontos nem probabilidade de vitória**. As compras nativas consideram custo observado, juros, slots e sobrevivência.

O dinheiro limita quantas oportunidades futuras podem ser financiadas. Astronomer pode liberar oportunidades de Planeta sem custo; Merchant/Tycoon alteram a massa da categoria, usando os pesos efetivos 9,6/32 do jogo instalado. Renda futura e rerolls não são presumidos pelo preview. Valores observados na API prevalecem no Buyer. O grafo mostra condições de ordem (Midas antes de Vampire), conflitos por consumo de aprimoramentos e limitações nativas: uma relação com Vampire/DNA/Midas não torna esses efeitos automaticamente executáveis.

No Buyer, os candidatos conectados são ordenados primeiro e os pares observados podem incluir um coringa seguido de um pack. Cada cenário do pack usa o mesmo orçamento de dinheiro e passa pelo C. Um potencial alto não autoriza sozinho uma compra. A aceleração adicional reutiliza superfícies de seleções atuais certificadas pelo C e confirma os finalistas novamente no C; a opção `buyer.response_surface=false` é o controle sem reutilização.

## Visão de Skip

A visão de Skip põe lado a lado, no mesmo ponto futuro, o caminho de pular e o caminho de jogar. Ela destaca a recompensa visível, a chance condicional de vencer, pagamentos e bônus por mãos restantes, juros e lojas perdidas. O seletor da tag permite editar os parâmetros de recompensa tipados em `skips.json`; os campos que não têm um valor editável não são inventados na interface.

A prioridade mostrada acompanha `Buyer/skips.py`: primeiro probabilidade de chegar ao ponto comum, depois utilidade de sobrevivência/desempenho e por fim riqueza projetada; não converte fichas em dólares. Bosses só podem ser pulados quando a ação aparece no menu do jogo. As probabilidades são previsões condicionais do modelo público e não taxas calibradas de vitória.

## Perfis e políticas

Na aba **Perfis e políticas**, escolha o perfil para editar ou crie uma cópia com outro nome. Os controles editam risco, busca, rerolls, preferências de inventário, packs, descartes, regras de compra e skip. Use convenções como `TWO_PAIR` e `FULL_HOUSE` no campo de mãos preferidas. Os critérios de ranking aparecem em ordem de prioridade e preservam o guarda de risco.

Em **Fórmulas**, combine fatos, constantes e fórmulas nomeadas. Vincule a fórmula à utilidade de uma compra ou de um skip. **Simular uma decisão** compara o rascunho com o perfil ativo para um snapshot público importado ou para o estado atual da Bridge.

**Salvar e ativar** publica uma revisão inteira de políticas, tags e conexões em `profiles.json`. O controle de revisão rejeita gravações concorrentes. O histórico permite restaurar uma configuração como nova revisão. O primeiro uso herda os JSONs existentes. A importação e a exportação usam o conteúdo completo do perfil. A CLI aceita `--buyer-profile NOME` no Buyer e no Pairplay.

## Salvar e recarregar

As próximas decisões leem a revisão publicada sem recompilação. Uma ação pendente no Pairplay é confirmada antes que ele reavalie o restante do plano.

## Partidas manuais

Com a Bridge atualizada e ligada, abra **Partidas** e clique em **Ativar captura**. Jogue normalmente. Ao encerrar, selecione a partida e **Analisar**. O painel mostra itens revelados, alternativas disponíveis, ações confirmadas e a comparação com o perfil selecionado dentro do orçamento de replay. Marque as sugestões desejadas, ajuste os valores e clique em **Incorporar selecionadas**. A incorporação grava uma nova revisão do perfil selecionado.

Registro parcial e eventos ausentes aparecem na cobertura. Mudanças de ordem sem callback identificável ficam com origem incerta. A análise usa as escolhas humanas confirmadas para sugerir prioridades, ajustes de skip e ajustes por canal quando há contadores públicos compatíveis. Relações transferidas pelo mesmo mecanismo aparecem como hipóteses.

O compilador inclui os JSONs de edição nos hashes de origem. `make buyer-graph all` recompila explicitamente. Não edite `generated/graph.json` à mão: o artefato é gerado a partir dos dados de `human_data/`.

O momento do evento é explícito: produtores antes da rodada usam exposição média `(R+1)/2`; Egg/Gift Card, que só crescem ao final, usam `(R−1)/2`. Eventos por mão usam `(mãos×R+1)/2`. Para builds totalmente suportadas, o editor consulta o C em quatro mãos padrão com contadores iniciais para ajustar as referências de Chips/Mult; builds não suportadas exibem o motivo de usar referências do cenário. Isso não observa a partida real.

O ranking com itens selecionados mostra somente a atração causada pela build (`attraction_strength`). Crescimento intrínseco é separado no trace/tooltip; um coringa progressivo sem conexão com a seleção não aparece como se fosse atraído por ela. Sem seleção, o painel mostra o potencial geral no contexto.
