#!/bin/sh
# Build dist/flight-overlay_<ver>_all.deb (needs dpkg-deb). usage: packaging/deb/build.sh [outdir]
set -eu
umask 022
SRC=$(cd "$(dirname "$0")/../.." && pwd)
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/flight_overlay/__init__.py")
OUT=$(mkdir -p "${1:-$SRC/dist}" && cd "${1:-$SRC/dist}" && pwd)
WORK=$(mktemp -d)
ROOT="$WORK/flight-overlay"
trap 'rm -rf "$WORK"' EXIT

sh "$SRC/packaging/linux/install-tree.sh" "$ROOT" /usr
install -Dm644 "$SRC/LICENSE" "$ROOT/usr/share/doc/flight-overlay/copyright"
mkdir -p "$ROOT/DEBIAN"
SIZE=$(du -sk "$ROOT/usr" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<CONTROL
Package: flight-overlay
Version: $VER-1
Section: games
Priority: optional
Architecture: all
Installed-Size: $SIZE
Depends: python3 (>= 3.8), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0
Recommends: gir1.2-ayatanaappindicator3-0.1
Maintainer: eldrago4 <tred38434@gmail.com>
Homepage: https://github.com/eldrago4/tuntungsahur
Description: Live Infinite Flight data in a small always-on-top bar
 Shows phase, route progress, altitude, speeds, heading, autopilot, gear,
 flaps, COM1 and ATC alerts from Infinite Flight on your phone or tablet,
 found on the local network through Infinite Flight Connect.
CONTROL
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$OUT/flight-overlay_${VER}_all.deb"
