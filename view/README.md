# Leitura da tela do Balatro

A view lê capturas salvas sem abrir a janela, mover o mouse ou clicar. O mapa em `layout.json` localiza a mão, cartas jogadas, jokers, consumíveis, baralho, meta do blind, pontuação acumulada, mãos/descartes restantes e botões. O perfil é para a tela de partida 16:9 das duas capturas fornecidas, normalizada para 1366×768.

## Instalação e uso

Na raiz do projeto:

```bash
venv/bin/python -m pip install -r view/requirements.txt
# Dependência externa de OCR em Debian/Ubuntu, caso não esteja instalada:
# sudo apt install tesseract-ocr tesseract-ocr-eng

venv/bin/python -m view.reader view/scenes/img/game.png \
  --json /tmp/game.json --overlay /tmp/game-map.jpg
venv/bin/python -m view.reader view/scenes/img/in_game.png \
  --json /tmp/in-game.json --overlay /tmp/in-game-map.jpg
venv/bin/python -m unittest discover -s view/tests -v
```

A leitura offline não depende de X11. `view.screen.press()` mantém sua função original e carrega Xlib somente ao ser chamada. Para usar a leitura em Python:

```python
from view.reader import ScreenReader
from view.screen import read_screen

reader = ScreenReader()  # reutilize: as referências são preparadas uma única vez
state = read_screen("view/scenes/img/in_game.png", reader=reader)
print(state["counters"]["hands_left"])
print(state["chips_missing"])
for joker in state["jokers"]:
    print(joker["name"], joker["edition"], joker["status"], joker["alternatives"])
```

`read_screen` também aceita um array RGB uint8. Com bordas de janela, informe `viewport=(x, y, largura, altura)` ou `--viewport x y largura altura`. Regiões e caixas retornam coordenadas da imagem original (`[x1,y1,x2,y2]`), mesmo quando a análise normaliza a resolução. Proporções incompatíveis são rejeitadas; não há detecção automática da janela nem correção automática de letterboxing.

## O que é lido

- `counters`: meta, pontuação acumulada, mãos, descartes, dinheiro, ante, round e contagens mão/baralho/jokers/consumíveis. Campos que não puderam ser lidos recebem `null`.
- `chips_missing`: `max(0, target_chips - round_score)`; `null` quando algum operando não foi lido. Não confundir com fichas da mão × multiplicador.
- `cards`: ordem da mão, caixa aproximada, `face_up`, `face_down` ou `unknown`, rank/naipe quando visíveis e similaridade. `H=hearts`, `C=clubs`, `D=diamonds`, `S=spades`. Carta oculta sempre tem rank e naipe `null`, sem alternativas de identidade. `ambiguous_identity` e `alternatives` expõem cantos parecidos (por exemplo, 9♣/9♠); não trate o melhor candidato como certeza.
- `jokers`: melhor correspondência, edição `normal`/`negative`, geometria, similaridade, margem para alternativas e status. `ambiguous` exige revisão; `name` nesse caso é somente o melhor candidato, não uma identificação garantida.
- `readings`: candidatos OCR, votos e status para auditar cada número. `single_reading` sinaliza apenas uma variante de OCR legível. Os votos vêm de pré-processamentos correlacionados, não de amostras independentes.
- `warnings` e `play_layout_confirmed`: inconsistências e confirmação mínima do layout de partida. A confirmação de layout não garante a correção de todos os objetos nem autoriza ações automaticamente.

As imagens anotadas servem para conferir onde a view está olhando. As caixas das cartas são slots aproximados da mão em leque, não segmentações exatas de seus contornos. Áreas de cartas jogadas e consumíveis estão mapeadas, mas sua identidade não é reconhecida nesta implementação. Nome/descrição do blind e nome da mão estão mapeados; o OCR implementado é numérico.

## Reconhecimento

As referências de jokers estão em **`human_data/jokers/img`** (grafia real da pasta). O matcher extrai pontos SIFT da arte, sem depender das letras JOKER, alinha por homografia e verifica a aparência do recorte alinhado. Bordas/textos compartilhados sozinhos não bastam para aceitar um candidato. Duplicatas de sprites idênticos são eliminadas no carregamento, preservando os arquivos originais.

A transformação estática da edição negativa segue o shader local `human_data/balatro_assets/analysis/shaders/negative.fs`: mudança de matiz, inversão da luminosidade e adição de tonalidade. Não é simplesmente inverter RGB ou classificar todo desenho azul como negativo. Cada identidade é comparada nas duas aparências. Hologram, por exemplo, já tem uma arte multicolorida normal.

Os cantos de rank/naipe vêm de `8BitDeck.png` e o verso vermelho de `Enhancers.png`, no atlas local `human_data/balatro_assets/raw/resources/textures/1x`. São comparados em diferentes inclinações. A contagem OCR e o intervalo claro da mão definem os slots; as cartas não são deduzidas do nome do arquivo. Não se revela uma carta virada com base em contagem ou memória do baralho.

O OCR combina canais, limiarização e extração de dígitos coloridos, usando Tesseract em subprocesso com timeout. Em dinheiro, exige a leitura do símbolo `$` para evitar que ele seja interpretado como outro algarismo (por exemplo, `$3` → `33`). Leituras conflitantes empatadas ficam desconhecidas. Sem Tesseract, as identidades de jokers ainda podem ser comparadas, mas números e segmentação da mão ficam desconhecidos com aviso.

## Capturas verificadas

| Captura | Meta / acumulado / faltantes | Mãos / descartes | Cartas | Jokers |
| --- | --- | --- | --- | --- |
| game.png | 300 / 0 / 300 | 4 / 4 | K♠, Q♥, J♠, 9♥, 9♣, 7♦, 5♥, 2♦ | nenhum |
| in_game.png | 22.000 / 4.242 / 17.758 | 3 / 3 | A♠ e 3♠ visíveis, sete ocultas | Joker, Blue Joker negativo, Castle, Dusk, Hologram, Rocket |

O primeiro Joker tem uma alternativa muito próxima, **Glass Joker**, porque as referências compartilham quase toda a arte. Essa ambiguidade é exposta no resultado; não foi escondida para fazer o teste parecer perfeito. A edição negativa do Blue Joker é reconhecida independentemente do Hologram normal. Os testes verificam também que pixels ausentes não recebem identidades inventadas.

## Limites atuais

Este é um leitor do perfil de partida observado, não uma garantia para qualquer tela de Balatro. Mãos selecionadas/elevadas, hover, animações, menus, cartas muito ocluídas, outros versos, skins, efeitos de edição adicionais, resolução muito baixa e outro layout precisam de novas capturas e validação. A segmentação suporta até 16 cartas neste perfil e depende do contador legível. As inclinações e dimensões dos sprites são aproximadas à escala observada. Similaridade não é probabilidade calibrada de acerto; os limiares foram verificados nestas duas cenas, não num dataset independente.

Foil, holographic e polychrome não são identificados como edições próprias; `normal` significa melhor correspondência ao sprite base, não certificação de ausência de qualquer outro efeito. O CRT e os efeitos animados não são renderizados integralmente na referência negativa. Fichas/multiplicador da mão podem permanecer `null` em caracteres difíceis para OCR. A implementação não estima a identidade escondida de cartas, não altera o motor C e não executa jogadas.

Diagnósticos das duas capturas: [game](diagnostics/game.jpg), [in_game](diagnostics/in_game.jpg), [JSON game](diagnostics/game.json) e [JSON in_game](diagnostics/in_game.json).
