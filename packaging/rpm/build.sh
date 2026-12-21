#!/bin/sh
# Build dist/flight-overlay-<ver>-1.noarch.rpm (needs rpmbuild). usage: packaging/rpm/build.sh [outdir]
set -eu
umask 022
SRC=$(cd "$(dirname "$0")/../.." && pwd)
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/flight_overlay/__init__.py")
OUT=$(mkdir -p "${1:-$SRC/dist}" && cd "${1:-$SRC/dist}" && pwd)
TOP=$(mktemp -d)
trap 'rm -rf "$TOP"' EXIT
mkdir -p "$TOP/SOURCES" "$TOP/stage"
cp -r "$SRC" "$TOP/stage/flight-overlay-$VER"
rm -rf "$TOP/stage/flight-overlay-$VER/.git" "$TOP/stage/flight-overlay-$VER/dist" "$TOP/stage/flight-overlay-$VER/build"
tar -czf "$TOP/SOURCES/flight-overlay-$VER.tar.gz" -C "$TOP/stage" "flight-overlay-$VER"
rpmbuild -bb --define "_topdir $TOP" --define "dist %{nil}" "$SRC/packaging/rpm/flight-overlay.spec"
cp "$TOP"/RPMS/noarch/*.rpm "$OUT/"
