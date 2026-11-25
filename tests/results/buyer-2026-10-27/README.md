# Buyer validation / Validação

83 engine Python tests plus native C checks; ASan/UBSan; 46 Bridge tests; 99 existing Pairplay/legacy tests passed. The 35 Buyer tests include numeric controls and separate policy scenarios. See verification.json for commands and limitations.

Os logs e benchmark preservam contagem, tempo, memória e hashes reproduzíveis. staging-missing-fixtures.log registra um erro inicial de preparação já resolvido, sem mudanças na visão. A API recusou conexão: nenhum teste real de loja/compra foi realizado. O benchmark não mede taxa de vitória.

source.patch contains only changed source/data/docs, with no extracted proprietary game Lua. provenance.json records the installed executable SHA and changed-file hashes.
