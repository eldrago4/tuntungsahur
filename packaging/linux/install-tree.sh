#!/bin/sh
# Install Flight Overlay into a staging root. Shared by the deb, rpm, AUR and Flatpak builds.
# usage: install-tree.sh DESTDIR PREFIX      e.g. install-tree.sh "$pkgdir" /usr
set -eu
umask 022
DEST=${1:?DESTDIR}
PREFIX=${2:-/usr}
SRC=$(cd "$(dirname "$0")/../.." && pwd)
ID=io.github.eldrago4.tuntungsahur
APPDIR="$PREFIX/share/flight-overlay"

mkdir -p "$DEST$APPDIR" "$DEST$PREFIX/bin"
# python package (sources only, no caches)
(cd "$SRC" && find flight_overlay -type f ! -name '*.pyc' ! -path '*/__pycache__/*' ! -path '*/fonts/*') |
while read -r f; do
    install -Dm644 "$SRC/$f" "$DEST$APPDIR/$f"
done

cat > "$DEST$PREFIX/bin/flight-overlay" <<LAUNCHER
#!/bin/sh
export PYTHONPATH="$APPDIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m flight_overlay "\$@"
LAUNCHER
chmod 755 "$DEST$PREFIX/bin/flight-overlay"

install -Dm644 "$SRC/packaging/linux/$ID.desktop" "$DEST$PREFIX/share/applications/$ID.desktop"
case "$PREFIX" in
    /usr|/app) ;;
    # e.g. ~/.local: its bin folder may not be on PATH, so point the menu entry at the launcher
    *) sed -i "s|^Exec=flight-overlay|Exec=$PREFIX/bin/flight-overlay|" "$DEST$PREFIX/share/applications/$ID.desktop" ;;
esac
install -Dm644 "$SRC/packaging/linux/$ID.metainfo.xml" "$DEST$PREFIX/share/metainfo/$ID.metainfo.xml"
install -Dm644 "$SRC/flight_overlay/data/icon.svg" "$DEST$PREFIX/share/icons/hicolor/scalable/apps/$ID.svg"
for n in 16 24 32 48 64 128 256 512; do
    install -Dm644 "$SRC/flight_overlay/data/icons/icon-$n.png" \
        "$DEST$PREFIX/share/icons/hicolor/${n}x${n}/apps/$ID.png"
done
