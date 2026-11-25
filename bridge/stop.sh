#!/usr/bin/env bash
set -Eeuo pipefail
BRIDGE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$BRIDGE_DIR/.api.pid"
[[ -f "$PID_FILE" ]] || { printf 'Nenhum PID da API registrado.\n'; exit 0; }
PID="$(cat "$PID_FILE" 2>/dev/null || true)"
[[ "$PID" =~ ^[0-9]+$ ]] || { rm -f -- "$PID_FILE"; printf 'PID inválido removido.\n'; exit 0; }
if kill -0 "$PID" 2>/dev/null; then
    kill -TERM "$PID"
    for _ in $(seq 1 50); do
        kill -0 "$PID" 2>/dev/null || break
        sleep 0.1
    done
fi
if ! kill -0 "$PID" 2>/dev/null; then
    rm -f -- "$PID_FILE"
    printf 'API encerrada; Balatro permaneceu em execução.\n'
else
    printf 'API ainda está encerrando (PID %s); não forcei o encerramento.\n' "$PID" >&2
    exit 1
fi
