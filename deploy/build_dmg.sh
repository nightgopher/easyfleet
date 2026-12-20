#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "Usage: $0 <version> <easyfleet_macho_bin> <out_dmg>" >&2
  exit 1
fi

VERSION="$1"
BIN_PATH="$2"
OUT_DMG="$3"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

APP="${WORK}/stage/EasyFleet.app"
mkdir -p "${APP}/Contents/MacOS" "${APP}/Contents/Resources"

install -m 0755 "$BIN_PATH" "${APP}/Contents/MacOS/easyfleet"

# Generate AppIcon.icns from web/icon-512.png
if [ -f "web/icon-512.png" ] && command -v iconutil >/dev/null 2>&1; then
  ICONSET="${WORK}/AppIcon.iconset"
  mkdir -p "$ICONSET"
  for sz in 16 32 128 256 512; do
    sips -z "$sz" "$sz" "web/icon-512.png" --out "${ICONSET}/icon_${sz}x${sz}.png" >/dev/null
    sz2=$((sz * 2))
    if [ "$sz2" -le 512 ]; then
      sips -z "$sz2" "$sz2" "web/icon-512.png" --out "${ICONSET}/icon_${sz}x${sz}@2x.png" >/dev/null
    fi
  done
  cp "web/icon-512.png" "${ICONSET}/icon_512x512@2x.png"
  iconutil -c icns "$ICONSET" -o "${APP}/Contents/Resources/AppIcon.icns"
fi

cat > "${APP}/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleDisplayName</key>
  <string>EasyFleet</string>
  <key>CFBundleExecutable</key>
  <string>easyfleet</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>asia.hwj123hwj.easyfleet</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>EasyFleet</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
EOF

IDENTITY="${CODESIGN_IDENTITY:-}"
if [ -z "$IDENTITY" ]; then
  IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | sed -n 's/.*"\(Developer ID Application:[^"]*\)".*/\1/p' | head -n 1 || true)"
fi

if [ -n "$IDENTITY" ]; then
  echo "Signing EasyFleet.app with: ${IDENTITY}"
  codesign --force --deep --options runtime --timestamp --sign "$IDENTITY" "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"
elif [ "${ALLOW_UNSIGNED:-0}" != "1" ]; then
  echo "Error: no 'Developer ID Application' identity found. Set CODESIGN_IDENTITY or ALLOW_UNSIGNED=1." >&2
  exit 1
fi

ln -s /Applications "${WORK}/stage/Applications"
mkdir -p "$(dirname "$OUT_DMG")"
rm -f "$OUT_DMG"
hdiutil create -volname "EasyFleet" -srcfolder "${WORK}/stage" -ov -format UDZO "$OUT_DMG" >/dev/null

if [ -n "$IDENTITY" ]; then
  echo "Signing DMG: ${OUT_DMG}"
  codesign --force --timestamp --sign "$IDENTITY" "$OUT_DMG"
  codesign --verify --verbose=2 "$OUT_DMG"
fi

if [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_APP_SPECIFIC_PASSWORD:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ]; then
  echo "Submitting DMG for Apple notarization..."
  xcrun notarytool submit "$OUT_DMG" \
    --apple-id "$APPLE_ID" \
    --password "$APPLE_APP_SPECIFIC_PASSWORD" \
    --team-id "$APPLE_TEAM_ID" \
    --wait
  for attempt in 1 2 3; do
    if xcrun stapler staple "$OUT_DMG"; then
      break
    fi
    if [ "$attempt" -eq 3 ]; then
      exit 1
    fi
    sleep $((attempt * 5))
  done
  xcrun stapler validate "$OUT_DMG"
fi

ls -lh "$OUT_DMG"
