# PyInstaller spec shared by the AppImage, Windows and macOS builds.
# usage: pyinstaller --noconfirm packaging/pyinstaller/flight-overlay.spec
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
DATA = os.path.join(ROOT, "flight_overlay", "data")
IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"
VERSION = re.search(r'__version__ = "(.+?)"', open(os.path.join(ROOT, "flight_overlay", "__init__.py")).read())[1]

hidden = ["gi.repository." + m for m in ("Gtk", "Gdk", "GLib", "Gio", "GObject", "Pango", "PangoCairo", "GdkPixbuf")]
hidden.append("cairo")
if sys.platform.startswith("linux"):
    import gi
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        hidden.append("gi.repository.AyatanaAppIndicator3")
    except ValueError:
        pass

a = Analysis(
    [os.path.join(SPECPATH, "run.py")],
    pathex=[ROOT],
    datas=[(DATA, "flight_overlay/data")],
    hiddenimports=hidden,
    hooksconfig={"gi": {"icons": ["Adwaita"], "themes": ["Adwaita"], "languages": ["en_US"],
                        "module-versions": {"Gtk": "3.0", "Gdk": "3.0"}}},
    excludes=["tkinter", "unittest", "pydoc", "xmlrpc"],
)
# image codecs pulled in by gdk-pixbuf loaders the bar never uses (HEIF/AVIF/JXL/WebP): ~40 MB
DROP = re.compile(r"heif|avif|jxl|webp|x265|libaom|de265|dav1d|rav1e|svtav1|libgav1|libyuv", re.I)
a.binaries = [b for b in a.binaries if not DROP.search(os.path.basename(b[0]))]
pyz = PYZ(a.pure)
icon = os.path.join(DATA, "icons", "icon.ico") if IS_WIN else (
    os.path.join(ROOT, "build", "icon.icns") if IS_MAC else None)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="flight-overlay", console=False,
          icon=icon, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="flight-overlay", upx=False)
if IS_MAC:
    app = BUNDLE(coll, name="Flight Overlay.app", icon=icon, bundle_identifier="io.github.eldrago4.tuntungsahur",
                 version=VERSION,
                 info_plist={"CFBundleName": "Flight Overlay", "CFBundleDisplayName": "Flight Overlay",
                             "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
                             "LSUIElement": True, "NSHighResolutionCapable": True,
                             "LSMinimumSystemVersion": "12.0",
                             "NSLocalNetworkUsageDescription":
                                 "Flight Overlay finds Infinite Flight on your local network."})
