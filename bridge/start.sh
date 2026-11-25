#!/usr/bin/env bash
set -Eeuo pipefail

BRIDGE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_ID=2379780
HOST=127.0.0.1
PORT="${DERISOR_BRIDGE_PORT:-8765}"
STEAM_HOME="${HOME:?HOME is not set}"
STEAM_ROOT=""
for candidate in "$STEAM_HOME/.local/share/Steam" "$STEAM_HOME/.steam/steam"; do
    if [[ -d "$candidate/steamapps" ]]; then STEAM_ROOT="$(readlink -f -- "$candidate")"; break; fi
done
[[ -n "$STEAM_ROOT" ]] || { printf 'Steam não encontrada.\n' >&2; exit 1; }
GAME_DIR="$STEAM_ROOT/steamapps/common/Balatro"
SAVE_DIR="$STEAM_ROOT/steamapps/compatdata/$APP_ID/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro"
IPC_DIR="$SAVE_DIR/derisor_bridge"
PROTON_VERSION_FILE="$STEAM_ROOT/steamapps/common/Proton - Experimental/version"
ENGINE_ROOT="${DERRISOR_ROOT:-$(cd -- "$BRIDGE_DIR/.." 2>/dev/null && pwd || true)}"
API_PID_FILE="$BRIDGE_DIR/.api.pid"

[[ -f "$GAME_DIR/winmm.dll" && -f "$SAVE_DIR/Mods/derisor-bridge/lovely.toml" ]] || {
    printf 'Integração não instalada. Execute %s/install.sh primeiro.\n' "$BRIDGE_DIR" >&2; exit 1;
}
[[ -n "$ENGINE_ROOT" && -f "$ENGINE_ROOT/.build/libderrisor.so" ]] || {
    printf 'Biblioteca do motor C não encontrada. Defina DERRISOR_ROOT para o projeto Derisor.\n' >&2; exit 1;
}
command -v steam >/dev/null 2>&1 || { printf 'Executável steam ausente.\n' >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { printf 'curl ausente.\n' >&2; exit 1; }
command -v setsid >/dev/null 2>&1 || { printf 'setsid ausente; não consigo destacar os processos da sessão do terminal.\n' >&2; exit 1; }

STEAM_STATE="$(python3 - "$HOST" "$PORT" "$STEAM_ROOT/steamapps/compatdata/$APP_ID/pfx/user.reg" <<'PY'
import os, re, sys
from pathlib import Path
host, port, registry = sys.argv[1:]
state = "stopped"
for name in os.listdir('/proc'):
    if not name.isdigit():
        continue
    try:
        comm = open(f'/proc/{name}/comm', encoding='utf-8', errors='ignore').read().strip()
        exe = os.readlink(f'/proc/{name}/exe')
        if comm == 'steam' or exe.endswith('/steam'):
            env = open(f'/proc/{name}/environ', 'rb').read().split(b'\0')
            state = 'running_with_override' if b'WINEDLLOVERRIDES=winmm=n,b' in env else 'running_without_override'
            break
    except (OSError, PermissionError):
        continue
# A per-application Wine override allows Lovely with an ordinary Steam
# process. It is restricted to Balatro.exe in this game's own Proton prefix.
if state == "running_without_override":
    try:
        section = None
        wanted = r"Software\\Wine\\AppDefaults\\Balatro.exe\\DllOverrides".lower()
        for line in Path(registry).read_text(errors="replace").splitlines():
            if line.startswith("[") and "]" in line:
                section = line[1:line.index("]")].lower()
            elif section == wanted:
                value = re.fullmatch(r'"winmm"\s*=\s*"([^"]*)"', line.strip(), re.I)
                if value and value[1].split(",")[0].strip().lower() in ("native", "n"):
                    state = "running_with_app_override"
                    break
    except OSError:
        pass
print(state)
PY
)"
if [[ "$STEAM_STATE" == "running_without_override" ]]; then
    printf 'Steam já está aberto sem WINEDLLOVERRIDES=winmm=n,b.\n' >&2
    printf 'Encerre Steam normalmente e execute start.sh novamente, ou configure esse override nas opções de inicialização do Balatro.\n' >&2
    exit 1
fi

if curl --silent --show-error --fail --max-time 1 "http://$HOST:$PORT/health" >/dev/null 2>&1; then
    printf 'A API já responde em http://%s:%s.\n' "$HOST" "$PORT"
else
    if [[ -f "$API_PID_FILE" ]]; then
        old_pid="$(cat "$API_PID_FILE" 2>/dev/null || true)"
        if [[ "$old_pid" =~ ^[0-9]+$ ]] && kill -0 "$old_pid" 2>/dev/null; then
            printf 'O processo de API %s existe, mas não responde em %s:%s. Verifique logs/api.log.\n' "$old_pid" "$HOST" "$PORT" >&2
            exit 1
        fi
        rm -f -- "$API_PID_FILE"
    fi
    export DERRISOR_ROOT="$ENGINE_ROOT"
    export DERISOR_PROTON_VERSION="$PROTON_VERSION_FILE"
    export DERISOR_IPC_DIR="$IPC_DIR"
    export DERISOR_BRIDGE_PORT="$PORT"
    export DERISOR_BRIDGE_LOG="$BRIDGE_DIR/logs/api.log"
    mkdir -p -- "$BRIDGE_DIR/logs"
    setsid nohup python3 "$BRIDGE_DIR/server.py" --serve --port "$PORT" --ipc-dir "$IPC_DIR" --engine-root "$ENGINE_ROOT" --log-file "$BRIDGE_DIR/logs/api.log" >> "$BRIDGE_DIR/logs/process.log" 2>&1 </dev/null &
    API_PID=$!
    printf '%s\n' "$API_PID" > "$API_PID_FILE"
    for _ in $(seq 1 50); do
        if curl --silent --show-error --fail --max-time 1 "http://$HOST:$PORT/health" >/dev/null 2>&1; then break; fi
        if ! kill -0 "$API_PID" 2>/dev/null; then
            printf 'A API encerrou durante a inicialização.\n' >&2
            cat "$BRIDGE_DIR/logs/api.log" 2>/dev/null || true
            exit 1
        fi
        sleep 0.1
    done
    curl --silent --show-error --fail --max-time 2 "http://$HOST:$PORT/health" >/dev/null || {
        printf 'A API não iniciou em http://%s:%s.\n' "$HOST" "$PORT" >&2; exit 1;
    }
    printf 'API iniciada em http://%s:%s (PID %s).\n' "$HOST" "$PORT" "$API_PID"
fi

if [[ "$STEAM_STATE" == "stopped" ]]; then
    printf 'Abrindo Balatro pelo cliente Steam/Proton com Lovely ativo...\n'
    if [[ "${DERISOR_PROTON_LOG:-0}" == "1" ]]; then
        setsid env PROTON_LOG=1 WINEDLLOVERRIDES='winmm=n,b' steam -applaunch "$APP_ID" >/dev/null 2>&1 </dev/null &
    else
        setsid env WINEDLLOVERRIDES='winmm=n,b' steam -applaunch "$APP_ID" >/dev/null 2>&1 </dev/null &
    fi
else
    printf 'Steam já está aberto e Lovely está configurado para Balatro. Solicitando o jogo...\n'
    setsid steam -applaunch "$APP_ID" >/dev/null 2>&1 </dev/null &
fi

printf 'Aguardando heartbeat Lua do jogo (até 90 s)...\n'
for _ in $(seq 1 90); do
    if curl --silent --show-error --fail --max-time 2 "http://$HOST:$PORT/health" |
        python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("balatro",{}).get("connection")=="connected" else 1)' 2>/dev/null; then
        printf 'Balatro conectado. API: http://%s:%s\n' "$HOST" "$PORT"
        exit 0
    fi
    sleep 1
done
printf 'O jogo não confirmou a ponte em 90 s. Consulte %s/diagnose.sh e logs/api.log.\n' "$BRIDGE_DIR" >&2
exit 1
