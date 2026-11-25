# Perfil de benchmark do Derisor

Nesta instalação, o perfil **Derisor ocupa o slot 2**. Selecione-o no Balatro antes de iniciar o pairplay ou gerar casos para os benchmarks. A seleção de perfil anteriormente ativa foi preservada; o agente não troca de perfil automaticamente.

O perfil foi preparado com `all_unlocked=true`, equivalente à opção nativa **Desbloquear Tudo**, e metadados `unlocked`, `discovered` e `alerted` para a coleção da versão instalada, Balatro **1.0.1o-FULL**. Os quatro selos também estão marcados como descobertos. Isso disponibiliza baralhos, stakes e desafios pelo mecanismo normal de perfil do jogo, mantendo os históricos originais de vitórias e desafios.

A verificação encontrou 150 Jokers, 22 Tarôs, 12 Planetas, 18 Espectrais, 32 vouchers, 16 baralhos, 32 pacotes, 8 encantamentos, 5 entradas de edição, 4 selos, 24 tags e 30 blinds. Entradas internas de interface também seguem os metadados produzidos pela operação nativa. Todos os flags correspondentes foram conferidos antes e depois da gravação comprimida.

Foram atualizados apenas `2/profile.jkr` e `2/meta.jkr`, com o jogo fechado. Os dados dos demais perfis, configurações, partidas salvas e estatísticas de carreira foram preservados e conferidos por hash. Backup e verificação ficam em `~/.local/share/derisor/profile-backups/20261027T170305Z-slot2-Derisor/`.

Como ocorre com o botão nativo, **conquistas ficam desativadas nesse perfil**. Desbloquear a coleção mantém as regras normais de geração: raridades, condições de vouchers, planetas secretos e demais requisitos dinâmicos continuam sendo avaliados pelo jogo. O Buyer lê os pools reais da API; não considera todos os itens elegíveis em toda situação.

A preparação foi validada executando as funções nativas `G.FUNCS.unlock_all` e `Game:save_progress` do Lua instalado sobre os dados do perfil, com callbacks de interface isolados. A coleção e os arquivos persistidos foram verificados; a tela do perfil deverá carregar esses dados quando o jogo for aberto e Derisor selecionado.
