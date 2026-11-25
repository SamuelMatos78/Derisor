#!/usr/bin/env bash
set -Eeuo pipefail
BRIDGE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_ID=2379780
STEAM_HOME="${HOME:?HOME is not set}"
STEAM_ROOT=""
for candidate in "$STEAM_HOME/.local/share/Steam" "$STEAM_HOME/.steam/steam"; do
    if [[ -d "$candidate/steamapps" ]]; then STEAM_ROOT="$(readlink -f -- "$candidate")"; break; fi
done
[[ -n "$STEAM_ROOT" ]] || { printf 'Steam não encontrada.\n' >&2; exit 1; }
GAME_DIR="$STEAM_ROOT/steamapps/common/Balatro"
SAVE_DIR="$STEAM_ROOT/steamapps/compatdata/$APP_ID/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro"
MOD_DIR="$SAVE_DIR/Mods/derisor-bridge"
DLL_PATH="$GAME_DIR/winmm.dll"
MARKER="$MOD_DIR/installation.json"

if python3 - <<'PY'
import os
running = False
for name in os.listdir('/proc'):
    if not name.isdigit(): continue
    try:
        comm = open(f'/proc/{name}/comm', encoding='utf-8', errors='ignore').read().strip().lower()
        cmd = open(f'/proc/{name}/cmdline', 'rb').read().replace(b'\0', b' ').lower()
        if 'balatro.exe' in cmd or comm == 'balatro.exe':
            running = True; break
    except OSError: pass
raise SystemExit(0 if running else 1)
PY
then
    printf 'Balatro está em execução. Feche o jogo normalmente e execute uninstall.sh novamente.\n' >&2
    exit 1
fi

[[ -f "$MARKER" ]] || { printf 'Marcador de instalação da Derisor Bridge ausente em %s. Nenhum arquivo foi removido.\n' "$MARKER" >&2; exit 1; }
readarray -t marker_data < <(python3 - "$MARKER" <<'PY'
import json, sys
with open(sys.argv[1], encoding='utf-8') as source: data = json.load(source)
if data.get('managed_by') != 'Derisor Bridge' or data.get('version') != '1.0.0':
    raise SystemExit('Marcador não pertence à Derisor Bridge 1.0.0')
print(data.get('winmm_sha256', ''))
PY
)
EXPECTED_SHA256="${marker_data[0]:-}"
[[ "$EXPECTED_SHA256" =~ ^[0-9a-f]{64}$ ]] || { printf 'SHA-256 ausente ou inválido no marcador; nada foi removido.\n' >&2; exit 1; }
if [[ -f "$DLL_PATH" ]]; then
    ACTUAL_SHA256="$(sha256sum "$DLL_PATH" | cut -d ' ' -f 1)"
    [[ "$ACTUAL_SHA256" == "$EXPECTED_SHA256" ]] || {
        printf 'winmm.dll mudou desde a instalação; preservei %s.\n' "$DLL_PATH" >&2; exit 1;
    }
fi

"$BRIDGE_DIR/stop.sh" || true
printf 'Removendo somente o mod identificado: %s\n' "$MOD_DIR"
rm -rf -- "$MOD_DIR"
if [[ -f "$DLL_PATH" ]]; then
    printf 'Removendo Lovely instalado pela Derisor Bridge: %s\n' "$DLL_PATH"
    rm -f -- "$DLL_PATH"
fi
printf 'Integração removida. Save, Steamodded.jkr, outras Mods e dados IPC foram preservados.\n'
