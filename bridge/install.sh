#!/usr/bin/env bash
set -Eeuo pipefail

BRIDGE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_ID=2379780
LOVELY_VERSION=0.10.0
STEAM_HOME="${HOME:?HOME is not set}"
CACHE_DIR="${XDG_CACHE_HOME:-$STEAM_HOME/.cache}/derisor-bridge"
ARCHIVE="$CACHE_DIR/lovely-v${LOVELY_VERSION}-windows-x86_64.zip"
ASSET_URL="https://github.com/ethangreen-dev/lovely-injector/releases/download/v${LOVELY_VERSION}/lovely-x86_64-pc-windows-msvc.zip"

die() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "Dependência ausente: $1"; }
for bin in curl unzip file sha256sum python3 cp mkdir mv mktemp readlink rm rmdir rg; do need "$bin"; done

STEAM_ROOT=""
for candidate in "$STEAM_HOME/.local/share/Steam" "$STEAM_HOME/.steam/steam"; do
    if [[ -d "$candidate/steamapps" ]]; then STEAM_ROOT="$(readlink -f -- "$candidate")"; break; fi
done
[[ -n "$STEAM_ROOT" ]] || die "Steam não encontrada em ~/.local/share/Steam nem ~/.steam/steam."
GAME_DIR="$STEAM_ROOT/steamapps/common/Balatro"
[[ -f "$GAME_DIR/Balatro.exe" ]] || die "Balatro.exe não encontrado em $GAME_DIR."
SAVE_DIR="$STEAM_ROOT/steamapps/compatdata/$APP_ID/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro"
[[ -d "$SAVE_DIR" ]] || die "Prefixo Proton e diretório de dados do Balatro não encontrados: $SAVE_DIR."
MODS_DIR="$SAVE_DIR/Mods"
MOD_DIR="$MODS_DIR/derisor-bridge"
DLL_PATH="$GAME_DIR/winmm.dll"

[[ ! -e "$GAME_DIR/version.dll" && ! -L "$GAME_DIR/version.dll" ]] || die "Já existe version.dll em $GAME_DIR. Preservei o loader desconhecido; faça auditoria manual antes de instalar."
[[ -f "$BRIDGE_DIR/lovely.toml" && -f "$BRIDGE_DIR/bridge.lua" && -f "$BRIDGE_DIR/bootstrap.lua" && -f "$BRIDGE_DIR/ipc_worker.lua" ]] || die "Arquivos Lua da ponte ausentes em $BRIDGE_DIR."

OVERWRITE_INSTALL=0
if [[ -e "$DLL_PATH" || -L "$DLL_PATH" || -e "$MOD_DIR" || -L "$MOD_DIR" ]]; then
    [[ -d "$MOD_DIR" && ! -L "$MOD_DIR" && -f "$MOD_DIR/installation.json" && ! -L "$MOD_DIR/installation.json" ]] || {
        die "Já existem arquivos em $GAME_DIR ou $MOD_DIR, mas não consegui identificá-los como uma instalação gerenciada da Derisor Bridge. Preservei tudo."
    }
    MARKER_DATA="$(python3 - "$MOD_DIR/installation.json" <<'PY'
import json, re, sys
try:
    with open(sys.argv[1], encoding='utf-8') as source:
        data = json.load(source)
except (OSError, ValueError) as error:
    raise SystemExit(f'marcador inválido: {error}')
if data.get('managed_by') != 'Derisor Bridge' or data.get('version') != '1.0.0':
    raise SystemExit('marcador não pertence à Derisor Bridge 1.0.0')
digest = data.get('winmm_sha256', '')
if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
    raise SystemExit('SHA-256 ausente ou inválido no marcador')
print(data.get('lovely_version', ''), digest, sep='\t')
PY
)" || die "Já existe uma instalação, mas o marcador não pôde ser validado. Preservei os arquivos."
    IFS=$'\t' read -r INSTALLED_LOVELY_VERSION INSTALLED_DLL_SHA256 <<<"$MARKER_DATA"
    if [[ -e "$DLL_PATH" || -L "$DLL_PATH" ]]; then
        [[ -f "$DLL_PATH" && ! -L "$DLL_PATH" ]] || die "winmm.dll existente não é um arquivo regular; preservei $DLL_PATH."
        ACTUAL_DLL_SHA256="$(sha256sum "$DLL_PATH" | cut -d ' ' -f 1)"
        [[ "$ACTUAL_DLL_SHA256" == "$INSTALLED_DLL_SHA256" ]] || die "winmm.dll mudou desde a instalação; preservei $DLL_PATH para auditoria manual."
    fi
    printf 'Já existe uma instalação gerenciada da Derisor Bridge (Lovely %s).\n' "${INSTALLED_LOVELY_VERSION:-desconhecida}"
    answer=""
    read -r -p 'Deseja sobrescrever essa instalação com os arquivos deste projeto? [s/N] ' answer || true
    case "$answer" in
        s|S|sim|Sim|SIM) OVERWRITE_INSTALL=1 ;;
        *) printf 'Instalação existente preservada.\n'; exit 0 ;;
    esac
fi

mkdir -p -- "$CACHE_DIR"
if [[ ! -s "$ARCHIVE" ]]; then
    printf 'Baixando Lovely v%s do release oficial...\n' "$LOVELY_VERSION"
    curl --fail --location --retry 3 --output "$ARCHIVE.part" "$ASSET_URL" || {
        rm -f -- "$ARCHIVE.part"
        die "Download do release oficial do Lovely falhou."
    }
    unzip -t "$ARCHIVE.part" >/dev/null || { rm -f -- "$ARCHIVE.part"; die "Arquivo Lovely baixado inválido."; }
    mv -- "$ARCHIVE.part" "$ARCHIVE"
fi
unzip -t "$ARCHIVE" >/dev/null || die "Cache Lovely inválido: $ARCHIVE."
unzip -Z1 "$ARCHIVE" | rg -Fxq 'winmm.dll' || die "O ZIP oficial não contém winmm.dll na raiz."

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/derisor-bridge-install.XXXXXX")"
MOD_STAGE=""
DLL_STAGE=""
MOD_BACKUP=""
MOD_BACKUP_CANDIDATE=""
DLL_BACKUP=""
DLL_BACKUP_CANDIDATE=""
MOD_INSTALLED=0
DLL_INSTALLED=0
INSTALL_COMMITTED=0
cleanup() {
    local status=$?
    set +e
    if (( INSTALL_COMMITTED == 0 )); then
        if [[ -n "$MOD_BACKUP" && -d "$MOD_BACKUP" ]]; then
            rm -rf -- "$MOD_DIR"
            mv -- "$MOD_BACKUP" "$MOD_DIR"
        elif (( MOD_INSTALLED == 1 )); then
            rm -rf -- "$MOD_DIR"
        fi
        if [[ -n "$DLL_BACKUP" && -f "$DLL_BACKUP" ]]; then
            rm -f -- "$DLL_PATH"
            mv -- "$DLL_BACKUP" "$DLL_PATH"
        elif (( DLL_INSTALLED == 1 )); then
            rm -f -- "$DLL_PATH"
        fi
    fi
    if [[ -n "$MOD_STAGE" && -d "$MOD_STAGE" ]]; then rm -rf -- "$MOD_STAGE"; fi
    if [[ -n "$DLL_STAGE" && -e "$DLL_STAGE" ]]; then rm -f -- "$DLL_STAGE"; fi
    if [[ -n "$MOD_BACKUP_CANDIDATE" && -d "$MOD_BACKUP_CANDIDATE" && -z "$MOD_BACKUP" ]]; then
        rm -rf -- "$MOD_BACKUP_CANDIDATE"
    fi
    if [[ -n "$DLL_BACKUP_CANDIDATE" && -e "$DLL_BACKUP_CANDIDATE" && -z "$DLL_BACKUP" ]]; then
        rm -f -- "$DLL_BACKUP_CANDIDATE"
    fi
    if [[ -n "$STAGE" && -d "$STAGE" ]]; then rm -rf -- "$STAGE"; fi
    return "$status"
}
trap cleanup EXIT
unzip -p "$ARCHIVE" winmm.dll > "$STAGE/winmm.dll"
[[ "$(file -b "$STAGE/winmm.dll")" == *"PE32+"* ]] || die "Lovely winmm.dll não é PE32+ x86-64."
DLL_SHA256="$(sha256sum "$STAGE/winmm.dll" | cut -d ' ' -f 1)"

mkdir -p -- "$MODS_DIR"
MOD_STAGE="$(mktemp -d "$MODS_DIR/.derisor-bridge-stage.XXXXXX")"
cp -- "$BRIDGE_DIR/lovely.toml" "$BRIDGE_DIR/bootstrap.lua" "$BRIDGE_DIR/bridge.lua" "$BRIDGE_DIR/ipc_worker.lua" "$BRIDGE_DIR/manifest.json" "$MOD_STAGE/"
python3 - "$MOD_STAGE/installation.json" "$LOVELY_VERSION" "$DLL_SHA256" <<'PY'
import json, sys
path, version, digest = sys.argv[1:]
with open(path, 'w', encoding='utf-8') as output:
    json.dump({"managed_by": "Derisor Bridge", "version": "1.0.0",
               "lovely_version": version, "winmm_sha256": digest}, output, indent=2)
    output.write("\n")
PY
DLL_STAGE="$(mktemp "$GAME_DIR/.derisor-bridge-winmm-stage.XXXXXX")"
cp -- "$STAGE/winmm.dll" "$DLL_STAGE"
[[ "$(sha256sum "$DLL_STAGE" | cut -d ' ' -f 1)" == "$DLL_SHA256" ]] || die "Cópia temporária do Lovely divergiu do arquivo validado."

if (( OVERWRITE_INSTALL == 1 )); then
    MOD_BACKUP_CANDIDATE="$(mktemp -d "$MODS_DIR/.derisor-bridge-backup.XXXXXX")"
    rmdir -- "$MOD_BACKUP_CANDIDATE"
    if mv -- "$MOD_DIR" "$MOD_BACKUP_CANDIDATE"; then
        MOD_BACKUP="$MOD_BACKUP_CANDIDATE"
        MOD_BACKUP_CANDIDATE=""
    else
        die "Não consegui preservar o mod atual; instalação cancelada."
    fi
    if [[ -f "$DLL_PATH" ]]; then
        DLL_BACKUP_CANDIDATE="$(mktemp "$GAME_DIR/.derisor-bridge-winmm-backup.XXXXXX")"
        if mv -- "$DLL_PATH" "$DLL_BACKUP_CANDIDATE"; then
            DLL_BACKUP="$DLL_BACKUP_CANDIDATE"
            DLL_BACKUP_CANDIDATE=""
        else
            die "Não consegui preservar o winmm.dll atual; instalação cancelada."
        fi
    fi
fi

mv -- "$MOD_STAGE" "$MOD_DIR"
MOD_STAGE=""
MOD_INSTALLED=1
mv -- "$DLL_STAGE" "$DLL_PATH"
DLL_STAGE=""
DLL_INSTALLED=1
INSTALL_COMMITTED=1
if [[ -n "$MOD_BACKUP" && -d "$MOD_BACKUP" ]]; then rm -rf -- "$MOD_BACKUP"; fi
if [[ -n "$DLL_BACKUP" && -f "$DLL_BACKUP" ]]; then rm -f -- "$DLL_BACKUP"; fi

if (( OVERWRITE_INSTALL == 1 )); then
    printf 'Instalação existente da Derisor Bridge sobrescrita.\n'
else
    printf 'Derisor Bridge instalada.\n'
fi
printf 'Jogo: %s\nMods: %s\nLovely: %s (SHA-256 %s)\n' "$GAME_DIR" "$MOD_DIR" "$LOVELY_VERSION" "$DLL_SHA256"
printf 'O save e os demais mods foram preservados. Steamodded não é necessário.\n'
printf 'Inicie com: %s/start.sh\n' "$BRIDGE_DIR"
