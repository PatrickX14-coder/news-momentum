#!/bin/bash
# Baut "News Momentum.app" (eigenes Programmfenster) und verpackt sie als
# NewsMomentum.dmg. Nur auf macOS; benötigt die Xcode Command Line Tools.
set -euo pipefail
cd "$(dirname "$0")"

VERSION="${VERSION:-$(cat VERSION 2>/dev/null || echo 2.0)}"
UPDATE_REPO="${UPDATE_REPO:-PatrickX14-coder/news-momentum}"

if ! xcrun -sdk macosx -f swiftc >/dev/null 2>&1; then
  echo "Swift-Compiler fehlt. Bitte im Terminal ausführen: xcode-select --install"
  exit 1
fi

APP="build/News Momentum.app"
rm -rf build && mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

echo "Kompiliere Programmfenster …"
# Für die Architektur dieses Macs bauen; die zweite (Intel bzw. Apple Silicon)
# nur zusätzlich, wenn die installierten Werkzeuge sie unterstützen.
HOST="$(uname -m)"
xcrun -sdk macosx swiftc -O -target "$HOST-apple-macos11" src/main.swift \
  -o "build/NewsMomentum-$HOST" -framework Cocoa -framework WebKit
OTHER=$([ "$HOST" = "arm64" ] && echo x86_64 || echo arm64)
if xcrun -sdk macosx swiftc -O -target "$OTHER-apple-macos11" src/main.swift \
     -o "build/NewsMomentum-$OTHER" -framework Cocoa -framework WebKit >/dev/null 2>&1; then
  lipo -create "build/NewsMomentum-$HOST" "build/NewsMomentum-$OTHER" -output "$APP/Contents/MacOS/NewsMomentum"
else
  cp "build/NewsMomentum-$HOST" "$APP/Contents/MacOS/NewsMomentum"
fi

echo "Erzeuge App-Symbol …"
ICONSET=build/AppIcon.iconset && mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s src/icon_1024.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z $d $d src/icon_1024.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

cp src/news_momentum.py src/run.sh "$APP/Contents/Resources/"
chmod +x "$APP/Contents/Resources/run.sh"

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>News Momentum</string>
  <key>CFBundleDisplayName</key><string>News Momentum</string>
  <key>CFBundleIdentifier</key><string>de.local.newsmomentum</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>NMUpdateRepo</key><string>$UPDATE_REPO</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleExecutable</key><string>NewsMomentum</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF

codesign --force --deep -s - "$APP" 2>/dev/null || true

if [ "${SKIP_DMG:-0}" = "1" ]; then echo "App gebaut: $APP"; exit 0; fi

STAGE=build/dmg && mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Programme"
rm -f NewsMomentum.dmg
hdiutil create -volname "News Momentum" -srcfolder "$STAGE" -ov -format UDZO NewsMomentum.dmg
echo "Fertig: $(pwd)/NewsMomentum.dmg"
