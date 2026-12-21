#!/bin/sh
# Build dist/FlightOverlay-x86_64.AppImage.
# Needs: python3 with gi + cairo (system packages), pip install pyinstaller, curl.
set -eu
SRC=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(mkdir -p "${1:-$SRC/dist}" && cd "${1:-$SRC/dist}" && pwd)
PY=${PYTHON:-python3}
ID=io.github.eldrago4.tuntungsahur
cd "$SRC"
rm -rf build/pyi build/AppDir
$PY -m PyInstaller --noconfirm --distpath build/pyi --workpath build/pyi-work packaging/pyinstaller/flight-overlay.spec

APPDIR=build/AppDir
mkdir -p "$APPDIR/usr/lib"
cp -a build/pyi/flight-overlay "$APPDIR/usr/lib/flight-overlay"
sh packaging/linux/install-tree.sh "$APPDIR/stage" /usr >/dev/null
cp -a "$APPDIR/stage/usr/share" "$APPDIR/usr/"
rm -rf "$APPDIR/stage" "$APPDIR/usr/share/flight-overlay"
cp packaging/linux/$ID.desktop "$APPDIR/$ID.desktop"
cp flight_overlay/data/icons/icon-256.png "$APPDIR/$ID.png"
cat > "$APPDIR/AppRun" <<'RUN'
#!/bin/sh
HERE=$(dirname "$(readlink -f "$0")")
exec "$HERE/usr/lib/flight-overlay/flight-overlay" "$@"
RUN
chmod 755 "$APPDIR/AppRun"

TOOL=${APPIMAGETOOL:-build/appimagetool}
if [ ! -x "$TOOL" ]; then
    curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x "$TOOL"
fi
ARCH=x86_64 "$TOOL" --appimage-extract-and-run --no-appstream "$APPDIR" "$OUT/FlightOverlay-x86_64.AppImage"
