#!/usr/bin/env bash
# macOS paketi: dist/Custom Launcher.app ve dist/CustomLauncher-macOS-<mimari>.dmg üretir.
#   pip install -r requirements.txt pyinstaller pillow
#   bash packaging/macos/build-dmg.sh
# Uygulama Apple tarafından imzalanmamış/onaylanmamış (notarize) olduğundan ilk açılışta
# Finder'da sağ tık → Aç gerekir (ya da: xattr -dr com.apple.quarantine "/Applications/Custom Launcher.app").
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ "$(uname -s)" == "Darwin" ]] || { echo "Bu betik yalnızca macOS'te çalışır." >&2; exit 1; }

ARCH="$(uname -m)"                     # arm64 (Apple Silicon) | x86_64 (Intel)
APP="dist/Custom Launcher.app"
DMG="dist/CustomLauncher-macOS-${ARCH}.dmg"

rm -rf build "dist/CustomLauncher" "$APP" "$DMG"
pyinstaller packaging/custom-launcher.spec --noconfirm --clean

# Apple Silicon imzasız ikili çalıştırmaz: tüm paketi geçici (ad-hoc) imzayla imzala
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "Custom Launcher" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"
echo "✔ $DMG"
