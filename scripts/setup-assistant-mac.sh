#!/usr/bin/env bash
# Install locally, independently of the signed VST3 bundle.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
home="$HOME/Library/Application Support/YodoMixAssist"
if [[ "${1:-}" == "--help" ]]; then
    echo "Usage: bash scripts/setup-assistant-mac.sh [--doctor | --check]"
    echo "With REAPER closed, install the companion and enable TwelveTake bridge autostart."
    echo "Use --doctor to check executable paths without installing anything."
    echo "Use --check with REAPER open for a local, read-only scan."
    exit 0
fi
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || { echo "Run on Apple Silicon macOS."; exit 1; }
if [[ "${1:-}" == "--check" ]]; then
    "$home/codex" login status
    exec "$home/venv/bin/python" "$home/assist.py"
fi
[[ $# == 0 || ( $# == 1 && "$1" == "--doctor" ) ]] || { echo "Unknown option. See --help."; exit 2; }

# Non-interactive Bash and apps launched from Finder can have different PATHs.
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:$HOME/.npm-global/bin:$HOME/.volta/bin:$HOME/.codex/bin:/Applications/Codex.app/Contents/Resources:$HOME/Applications/Codex.app/Contents/Resources"
find_executable() {
    local tool="$1" override="$2" path
    path="${override:-$(type -P "$tool" || true)}"
    if [[ "$path" == /* && -f "$path" && -x "$path" ]]; then
        printf '%s\n' "$path"
    fi
}
codex_bin="$(find_executable codex "${YODO_CODEX_BIN:-}")"
uv_bin="$(find_executable uv "${YODO_UV_BIN:-}")"
printf 'Codex CLI: %s\nuv: %s\n' "${codex_bin:-NOT FOUND}" "${uv_bin:-NOT FOUND}"
if [[ -z "$codex_bin" || -z "$uv_bin" ]]; then
    echo "Searched PATH: $PATH" >&2
    [[ -n "$codex_bin" ]] || echo "Set YODO_CODEX_BIN to the absolute path of the codex executable." >&2
    [[ -n "$uv_bin" ]] || echo "Set YODO_UV_BIN to the absolute path of the uv executable." >&2
    exit 1
fi
"$uv_bin" --version
"$codex_bin" --version
cli_help="$("$codex_bin" exec --help)"
grep -q -- '--ignore-user-config' <<< "$cli_help" || { echo "Please update Codex CLI."; exit 1; }
[[ "${1:-}" != "--doctor" ]] || exit 0
umask 077
mkdir -p "$home"
chmod 700 "$home"
if [[ ! -x "$home/venv/bin/python" ]]; then
    "$uv_bin" venv --python 3.12 "$home/venv"
fi
"$uv_bin" pip install --python "$home/venv/bin/python" 'twelvetake-reaper-mcp==1.17.1' numpy Pillow pyobjc-framework-Vision
# Newer Qt builds can require macOS 14.4 symbols even on older Apple Silicon Macs.
"$uv_bin" pip install --python "$home/venv/bin/python" 'PySide6-Essentials==6.8.3'
if ! "$home/venv/bin/python" -c 'from PySide6 import QtCore, QtWidgets'; then
    echo "YodoMixAssist cannot load Qt on macOS $(sw_vers -productVersion). See the import error above." >&2
    exit 1
fi
install -m 600 "$root/companion/reference_eq.py" "$root/companion/desktop.py" "$root/companion/meters.py" "$root/companion/intent.json" "$root/companion/assist.py" "$root/companion/schema.json" "$root/companion/fx_learning.py" "$root/companion/fx_schema.json" "$home/"
# Preserve the Node runtime for npm installations when REAPER starts from Finder.
launcher="$(mktemp "$home/.codex.XXXXXX")"
{
    echo '#!/bin/bash'
    printf 'export PATH=%q:"$PATH"\n' "$(dirname "$codex_bin"):/opt/homebrew/bin:/usr/local/bin"
    printf 'exec %q "$@"\n' "$codex_bin"
} > "$launcher"
chmod 700 "$launcher"
mv -f "$launcher" "$home/codex"
"$home/venv/bin/python" "$home/assist.py" --models
"$home/venv/bin/twelvetake-reaper-mcp" --install-bridge --autostart
echo "Run \"$home/codex\" login, choose ChatGPT, then open REAPER and run this script with --check."
