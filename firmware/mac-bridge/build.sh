#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app="$PWD/../.local/PCBvisual Bridge.app"
binary="$app/Contents/MacOS/PCBvisualBridge"
if [ ! -x "$binary" ] || [ main.m -nt "$binary" ] || [ Info.plist -nt "$binary" ]; then
  mkdir -p "$app/Contents/MacOS"
  cp Info.plist "$app/Contents/Info.plist"
  xcrun clang -fobjc-arc -O2 -framework CoreBluetooth -framework AppKit -framework Foundation main.m -o "$binary"
  /usr/bin/codesign --force --sign - "$app" >&2
fi
printf '%s\n' "$app"
