#!/bin/sh
# Build dist/FlightOverlay-macOS-<arch>.dmg on macOS.
# Needs: brew install gtk+3 pygobject3 py3cairo adwaita-icon-theme; a python that imports gi; pyinstaller.
set -eu
SRC=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(mkdir -p "${1:-$SRC/dist}" && cd "${1:-$SRC/dist}" && pwd)
PY=${PYTHON:-python3}
cd "$SRC"
rm -rf build/pyi build/icon.iconset
mkdir -p build/icon.iconset
for n in 16 32 128 256 512; do
    sips -z $n $n flight_overlay/data/icons/icon-512.png --out build/icon.iconset/icon_${n}x${n}.png >/dev/null
    d=$((n * 2))
    sips -z $d $d flight_overlay/data/icons/icon-512.png --out build/icon.iconset/icon_${n}x${n}@2x.png >/dev/null
done
iconutil -c icns build/icon.iconset -o build/icon.icns
$PY -m PyInstaller --noconfirm --distpath build/pyi --workpath build/pyi-work packaging/pyinstaller/flight-overlay.spec
codesign --force --deep --sign - "build/pyi/Flight Overlay.app"     # ad-hoc signature (needed on Apple silicon)
rm -rf build/dmg && mkdir -p build/dmg
cp -R "build/pyi/Flight Overlay.app" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -volname "Flight Overlay" -srcfolder build/dmg -ov -format UDZO "$OUT/FlightOverlay-macOS-$(uname -m).dmg"
