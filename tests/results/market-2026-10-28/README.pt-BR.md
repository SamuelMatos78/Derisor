# Mercado conjunto e script de seeds — 2026-10-28

Foram removidos a reserva obrigatória, a divisão do caixa pelas lojas restantes e o limite padrão de dois rerolls. A fileira inteira usa compras conjuntas tanto no estado visível quanto no previsto. Packs pagam um custo e respeitam quantidade de escolhas; não são renovados pelo reroll. O C, sua fachada e o binário foram preservados.

Passaram 165 testes instalados do projeto, controles C e 80 da ponte. ASan/UBSan e 158 controles Python/FFI passaram no checkpoint do jogador/Buyer; o script recebeu testes adicionais de ciclo e Lua.

O replay público de $81 passou a considerar dois slots e os dois packs, recomendando abrir pack. A versão corrigida para valores iniciais de coringas consumiu 227,795 s e 51.820 KiB, com 26.160 chamadas nativas. Há custo alto de cálculo; não se afirma ganho de taxa de vitória. Registros anteriores ficam separados em initial-development. A correção posterior do diagnóstico de erro ponderado não altera os pontos/escolhas registrados.

No jogo real, houve apenas recarga no menu e observação: perfil Derisor desbloqueado e esquemas novos ativos. Nenhuma compra nem partida das 20 seeds foi iniciada. O script foi preparado e testado com dry-run/API simulada/Lua. Vitórias, derrotas reais e falhas serão registradas quando a série for executada. Skip segue desativado.
