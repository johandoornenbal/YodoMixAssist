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
cmake --build "$build_dir" --config Release --target MeterProbe --parallel 3
bash "$repo_dir/scripts/setup-assistant-mac.sh"
probe="$build_dir/MeterProbe_artefacts/Release/MeterProbe"
codesign --force --sign - "$probe"
install -m 700 "$probe" "$companion_dir/MeterProbe"

mkdir -p "$app_dir/Contents/MacOS"
cat > "$app_dir/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>YodoMixAssist</string>
  <key>CFBundleIdentifier</key><string>nl.doornenbal.audio.YodoMixAssistDesktop</string>
  <key>CFBundleExecutable</key><string>YodoMixAssist</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
cat > "$app_dir/Contents/MacOS/YodoMixAssist" <<'LAUNCHER'
#!/bin/bash
companion_dir="$HOME/Library/Application Support/YodoMixAssist"
exec "$companion_dir/venv/bin/python" "$companion_dir/desktop.py"
LAUNCHER
chmod 755 "$app_dir/Contents/MacOS/YodoMixAssist"
codesign --force --sign - "$app_dir"
echo "Installed $app_dir"
