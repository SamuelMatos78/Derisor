#!/usr/bin/env bash
set -u
BRIDGE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_ID=2379780
STEAM_HOME="${HOME:?HOME is not set}"
STEAM_ROOT=""
for candidate in "$STEAM_HOME/.local/share/Steam" "$STEAM_HOME/.steam/steam"; do
    if [[ -d "$candidate/steamapps" ]]; then STEAM_ROOT="$(readlink -f -- "$candidate")"; break; fi
done
printf 'Derisor Bridge 1.0.0\n'
printf 'Workspace: %s\n' "$BRIDGE_DIR"
printf 'Steam: %s\n' "${STEAM_ROOT:-not found}"
if [[ -n "$STEAM_ROOT" ]]; then
    GAME_DIR="$STEAM_ROOT/steamapps/common/Balatro"
    SAVE_DIR="$STEAM_ROOT/steamapps/compatdata/$APP_ID/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro"
    IPC_DIR="$SAVE_DIR/derisor_bridge"
    printf 'Balatro.exe: '; [[ -f "$GAME_DIR/Balatro.exe" ]] && printf 'present\n' || printf 'missing\n'
    printf 'Lovely winmm.dll: '; [[ -f "$GAME_DIR/winmm.dll" ]] && file "$GAME_DIR/winmm.dll" || printf 'missing\n'
    printf 'Lovely mod patch: '; [[ -f "$SAVE_DIR/Mods/derisor-bridge/lovely.toml" ]] && printf 'present\n' || printf 'missing\n'
    printf 'Steamodded config residue: '; [[ -f "$SAVE_DIR/config/Steamodded.jkr" ]] && printf 'present (not loaded by this bridge)\n' || printf 'absent\n'
    printf 'Proton Experimental: '; cat "$STEAM_ROOT/steamapps/common/Proton - Experimental/version" 2>/dev/null || printf 'unknown\n'
fi
printf '\nProcesses:\n'
ps -ef | rg -i 'steam|balatro|proton|wine' | rg -v 'rg -i' || true
printf '\nAPI:\n'
curl --silent --show-error --max-time 2 http://127.0.0.1:"${DERISOR_BRIDGE_PORT:-8765}"/health || true
if [[ -n "${IPC_DIR:-}" ]]; then
    printf '\nLua/IPC status files:\n'
    for name in bootstrap-status.txt bootstrap-error.txt worker-status.txt lua-error.txt session.json; do
        path="$IPC_DIR/$name"
        if [[ -f "$path" ]]; then
            printf '\n%s (%s):\n' "$name" "$(date -r "$path" '+%Y-%m-%d %H:%M:%S')"
            head -c 1200 "$path"
            printf '\n'
        else
            printf '%s: absent\n' "$name"
        fi
    done
fi
printf '\n\nRecent API log:\n'
tail -n 100 "$BRIDGE_DIR/logs/api.log" 2>/dev/null || true
printf '\nRecent API process output:\n'
tail -n 50 "$BRIDGE_DIR/logs/process.log" 2>/dev/null || true
printf '\nLovely log candidates:\n'
find "$STEAM_ROOT/steamapps/common/Balatro" "$SAVE_DIR" -maxdepth 3 -type f \( -iname '*lovely*.log' -o -iname 'lovely.log' -o -iname 'stdout.txt' \) -printf '%p %s bytes\n' 2>/dev/null | sed -n '1,80p'
if [[ -f "$STEAM_HOME/steam-2379780.log" ]]; then
    printf '\nRecent Proton log:\n'
    tail -n 120 "$STEAM_HOME/steam-2379780.log"
fi
