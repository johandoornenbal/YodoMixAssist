#!/usr/bin/env bash
# Install locally, independently of the signed VST3 bundle.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
home="$HOME/Library/Application Support/YodoMixAssist"
if [[ "${1:-}" == "--help" ]]; then
    echo "Usage: bash scripts/setup-assistant-mac.sh [--check]"
    echo "With REAPER closed, install the companion and enable TwelveTake bridge autostart."
    echo "Use --check with REAPER open for a local, read-only scan."
    exit 0
fi
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || { echo "Run on Apple Silicon macOS."; exit 1; }
if [[ "${1:-}" == "--check" ]]; then
    "$home/codex" login status
    exec "$home/venv/bin/python" "$home/assist.py"
fi
[[ $# == 0 ]] || { echo "Unknown option. See --help."; exit 2; }
for tool in codex uv; do
    command -v "$tool" >/dev/null || { echo "Install uv and Codex first. See README.md."; exit 1; }
done
cli_help="$(codex exec --help)"
grep -q -- '--ignore-user-config' <<< "$cli_help" || { echo "Please update Codex CLI."; exit 1; }
umask 077
mkdir -p "$home"
chmod 700 "$home"
if [[ ! -x "$home/venv/bin/python" ]]; then
    uv venv --python 3.12 "$home/venv"
fi
uv pip install --python "$home/venv/bin/python" 'twelvetake-reaper-mcp==1.17.1'
install -m 600 "$root/companion/assist.py" "$root/companion/schema.json" "$home/"
ln -sfn "$(command -v codex)" "$home/codex"
"$home/venv/bin/twelvetake-reaper-mcp" --install-bridge --autostart
echo "Run codex login, choose ChatGPT, then open REAPER and run this script with --check."
