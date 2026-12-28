#!/usr/bin/env bash
# Install the standalone app, companion and offline meter host.
set -euo pipefail
repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
companion_dir="$HOME/Library/Application Support/YodoMixAssist"
app_dir="$HOME/Applications/YodoMixAssist.app"
build_dir="${YODOMIXASSIST_BUILD_DIR:-$repo_dir/build-standalone}"
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || { echo "Run on Apple Silicon macOS."; exit 1; }
command -v cmake >/dev/null || { echo "Install CMake before running this installer."; exit 1; }

cmake -S "$repo_dir" -B "$build_dir" -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF "$@"
cmake --build "$build_dir" --config Release --target MeterProbe YodoMixAssistDesktop --parallel 3
bash "$repo_dir/scripts/setup-assistant-mac.sh"
probe="$build_dir/MeterProbe_artefacts/Release/MeterProbe"
codesign --force --sign - "$probe"
install -m 700 "$probe" "$companion_dir/MeterProbe"

bundle="$build_dir/YodoMixAssistDesktop_artefacts/Release/YodoMixAssist.app"
[[ -d "$bundle" ]] || { echo "Standalone app bundle not found at $bundle" >&2; exit 1; }
mkdir -p "$(dirname "$app_dir")"
staging="$(mktemp -d "$(dirname "$app_dir")/.YodoMixAssist-install.XXXXXX")"
cleanup() {
    if [[ -d "$staging/previous.app" && ! -e "$app_dir" ]]; then
        mv "$staging/previous.app" "$app_dir" || { echo "Backup retained at $staging" >&2; return; }
    fi
    rm -rf "$staging"
}
trap cleanup EXIT
ditto "$bundle" "$staging/YodoMixAssist.app"
codesign --force --deep --sign - "$staging/YodoMixAssist.app"
codesign --verify --deep --strict "$staging/YodoMixAssist.app"
if [[ -e "$app_dir" ]]; then mv "$app_dir" "$staging/previous.app"; fi
mv "$staging/YodoMixAssist.app" "$app_dir"
echo "Installed $app_dir"
