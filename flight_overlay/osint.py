"""OS integration: config location, start at login, notifications, click-through, fonts.

Linux (X11) is the main target. Windows and macOS use small ctypes shims so the app
needs no extra Python packages there.
"""

import ctypes
import os
import shutil
import subprocess
import sys

from gi.repository import Gio, GLib

from . import APP_ID, APP_NAME

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
IN_FLATPAK = os.path.exists("/.flatpak-info")


# ---------------------------------------------------------------- paths
def config_dir():
    d = os.path.join(GLib.get_user_config_dir(), "flight-overlay")
    old = os.path.join(os.path.expanduser("~"), ".config", "if-overlay")   # pre-1.0 location
    if not os.path.exists(d) and os.path.isdir(old):
        try:
            shutil.copytree(old, d)
        except OSError:
            pass
    return d


def data_path(*parts):
    base = getattr(sys, "_MEIPASS", None)          # PyInstaller bundle
    if base:
        p = os.path.join(base, "flight_overlay", "data", *parts)
        if os.path.exists(p):
            return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", *parts)


def open_path(path):
    try:
        Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(path, None), None)
    except GLib.Error:
        pass


# ---------------------------------------------------------------- how to relaunch ourselves
def launch_command():
    """Command line that starts this same build of the app, used for start-at-login."""
    if os.environ.get("APPIMAGE"):
        return [os.environ["APPIMAGE"]]
    if getattr(sys, "frozen", False):
        return [sys.executable]
    # installed by install-tree.sh: <prefix>/share/flight-overlay/flight_overlay -> <prefix>/bin/flight-overlay
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exe = os.path.join(os.path.dirname(os.path.dirname(root)), "bin", "flight-overlay")
    if os.path.basename(root) == "flight-overlay" and os.access(exe, os.X_OK):
        return [exe]
    exe = shutil.which("flight-overlay")
    if exe:
        return [exe]
    if IS_WIN or IS_MAC:
        return [sys.executable, "-m", "flight_overlay"]
    return ["env", "PYTHONPATH=" + root, sys.executable, "-m", "flight_overlay"]



def desktop_exec(args):
    """Exec= value per the Desktop Entry spec (double quotes, then the file's own escaping)."""
    out = []
    for a in args:
        a = a.replace("%", "%%")
        if a and not any(c in a for c in ' \t\n"\'\\><~|&;$*?#()`'):
            out.append(a)
            continue
        q = "".join("\\" + c if c in '"`$\\' else c for c in a)
        out.append('"%s"' % q.replace("\\", "\\\\"))
    return " ".join(out)


def integrate_appimage():
    """An AppImage is a single file: put it in the applications menu so it can be found again.
    Runs on every start, so the entry follows the file if it is moved."""
    image = os.environ.get("APPIMAGE")
    if not (IS_LINUX and image and os.path.isfile(image)):
        return
    data = GLib.get_user_data_dir()
    desktop = os.path.join(data, "applications", APP_ID + ".desktop")
    exe = desktop_exec([image])
    text = ("[Desktop Entry]\nType=Application\nName=%s\n"
            "Comment=Live Infinite Flight data in a small always-on-top bar\n"
            "Exec=%s\nTryExec=%s\nIcon=%s\nTerminal=false\nCategories=Game;Simulation;\n"
            "Keywords=infinite flight;flight;simulator;overlay;hud;atc;\n"
            "StartupWMClass=flight-overlay\nX-AppImage-Integrated=true\n" % (APP_NAME, exe, image, APP_ID))
    try:
        with open(desktop) as f:
            old = f.read()
        if old == text:
            return
        if "X-AppImage-Integrated=true" not in old:
            return              # a menu entry from a real package (or the user's own): leave it
    except OSError:
        pass
    try:
        for n in (48, 128, 256, 512):
            src = data_path("icons", "icon-%d.png" % n)
            dst = os.path.join(data, "icons", "hicolor", "%dx%d" % (n, n), "apps", APP_ID + ".png")
            if os.path.exists(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
        os.makedirs(os.path.dirname(desktop), exist_ok=True)
        tmp = desktop + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, desktop)
    except OSError:
        pass

# ---------------------------------------------------------------- start at login
def _linux_autostart_file():
    return os.path.join(GLib.get_user_config_dir(), "autostart", APP_ID + ".desktop")


def _mac_agent_file():
    return os.path.expanduser("~/Library/LaunchAgents/%s.plist" % APP_ID)


def autostart_enabled(cfg):
    if IN_FLATPAK:
        return bool(cfg.get("autostart"))
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, APP_NAME)
                return True
        except OSError:
            return False
    if IS_MAC:
        return os.path.exists(_mac_agent_file())
    return os.path.exists(_linux_autostart_file())


def set_autostart(on, cfg):
    """Returns True if the change was applied."""
    cmd = launch_command() + ["--background"]
    try:
        if IN_FLATPAK:
            return _portal_background(on, cmd)
        if IS_WIN:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                                0, winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
                else:
                    try:
                        winreg.DeleteValue(k, APP_NAME)
                    except OSError:
                        pass
            return True
        if IS_MAC:
            path = _mac_agent_file()
            if on:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                args = "".join("<string>%s</string>" % GLib.markup_escape_text(a) for a in cmd)
                with open(path, "w") as f:
                    f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                            '<plist version="1.0"><dict><key>Label</key><string>%s</string>'
                            '<key>ProgramArguments</key><array>%s</array>'
                            '<key>RunAtLoad</key><true/></dict></plist>\n' % (APP_ID, args))
            elif os.path.exists(path):
                os.remove(path)
            return True
        path = _linux_autostart_file()
        if on:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            exe = desktop_exec(cmd)
            with open(path, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nIcon=%s\n"
                        "X-GNOME-Autostart-enabled=true\nNoDisplay=true\n" % (APP_NAME, exe, APP_ID))
        elif os.path.exists(path):
            os.remove(path)
        return True
    except OSError:
        return False


def _portal_background(on, cmd):
    """Flatpak: ask the Background portal (the sandbox can't write autostart files)."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        opts = {
            "reason": GLib.Variant("s", "Show the flight bar when Infinite Flight is found"),
            "autostart": GLib.Variant("b", bool(on)),
            "commandline": GLib.Variant("as", ["flight-overlay", "--background"]),
            "dbus-activatable": GLib.Variant("b", False),
        }
        bus.call_sync("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                      "org.freedesktop.portal.Background", "RequestBackground",
                      GLib.Variant("(sa{sv})", ("", opts)), None, Gio.DBusCallFlags.NONE, 5000, None)
        return True
    except GLib.Error:
        return False


# ---------------------------------------------------------------- notifications
def notify(app, title, body, nid="flight-overlay"):
    """Desktop notification. Fire-and-forget; never raises."""
    try:
        if IS_WIN:
            _win_toast(title, body)
        elif IS_MAC:
            script = 'display notification %s with title %s' % (_osa(body), _osa(title))
            subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            if app is not None and app.get_is_registered():
                n = Gio.Notification.new(title)
                n.set_body(body)
                n.set_icon(Gio.ThemedIcon.new(APP_ID))
                app.send_notification(nid, n)
            elif shutil.which("notify-send"):
                subprocess.Popen(["notify-send", "-a", APP_NAME, "-i", APP_ID, title, body])
    except Exception:  # noqa: BLE001 - a missed notification must never break the overlay
        pass


def _osa(s):
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')


def _win_toast(title, body):
    esc = lambda s: (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                     .replace("'", "&apos;").replace('"', "&quot;"))
    xml = ("<toast><visual><binding template='ToastGeneric'><text>%s</text><text>%s</text>"
           "</binding></visual></toast>") % (esc(title), esc(body))
    # PowerShell's own AppUserModelID is always registered, so no installer step is needed
    ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null;"
          "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null;"
          "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml('%s');"
          "$t = [Windows.UI.Notifications.ToastNotification]::new($x);"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
          "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($t)") % xml
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                     creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- click-through (Windows / macOS)
def _gobject_ptr(obj):
    get = ctypes.pythonapi.PyCapsule_GetPointer
    get.restype = ctypes.c_void_p
    get.argtypes = [ctypes.py_object, ctypes.c_char_p]
    return get(obj.__gpointer__, None)


class PointerPassThrough:
    """Windows/macOS have no X11-style input shapes, so the window is made fully
    click-through and switched back to clickable only while the pointer is over the grip."""

    def __init__(self, gdk_window):
        self.ok = False
        self.state = None
        try:
            if IS_WIN:
                gdk = ctypes.CDLL("libgdk-3-0.dll")
                gdk.gdk_win32_window_get_handle.restype = ctypes.c_void_p
                gdk.gdk_win32_window_get_handle.argtypes = [ctypes.c_void_p]
                self.hwnd = gdk.gdk_win32_window_get_handle(_gobject_ptr(gdk_window))
                self.user32 = ctypes.windll.user32
                self.user32.GetWindowLongW.restype = ctypes.c_long
                self.ok = bool(self.hwnd)
            elif IS_MAC:
                gdk = ctypes.CDLL(_find_mac_gdk())
                gdk.gdk_quartz_window_get_nswindow.restype = ctypes.c_void_p
                gdk.gdk_quartz_window_get_nswindow.argtypes = [ctypes.c_void_p]
                self.nswin = gdk.gdk_quartz_window_get_nswindow(_gobject_ptr(gdk_window))
                self.objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
                self.objc.sel_registerName.restype = ctypes.c_void_p
                self.objc.sel_registerName.argtypes = [ctypes.c_char_p]
                self.sel = self.objc.sel_registerName(b"setIgnoresMouseEvents:")
                self.ok = bool(self.nswin)
        except (OSError, AttributeError, TypeError, ValueError):
            self.ok = False

    def set_passthrough(self, on):
        if not self.ok or self.state == on:
            return
        self.state = on
        if IS_WIN:
            GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TRANSPARENT = -20, 0x80000, 0x20
            style = self.user32.GetWindowLongW(ctypes.c_void_p(self.hwnd), GWL_EXSTYLE)
            style = (style | WS_EX_LAYERED | WS_EX_TRANSPARENT) if on else (style & ~WS_EX_TRANSPARENT)
            self.user32.SetWindowLongW(ctypes.c_void_p(self.hwnd), GWL_EXSTYLE, ctypes.c_long(style))
        elif IS_MAC:
            send = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(
                ("objc_msgSend", self.objc))
            send(self.nswin, self.sel, bool(on))


def _find_mac_gdk():
    for d in filter(None, [getattr(sys, "_MEIPASS", None), "/opt/homebrew/lib", "/usr/local/lib"]):
        for name in ("libgdk-3.0.dylib", "libgdk-3.0.0.dylib"):
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
    return "libgdk-3.0.dylib"


# ---------------------------------------------------------------- fonts
FONT_FAMILY = "Inter, Segoe UI, SF Pro Text, Helvetica Neue, Cantarell, Noto Sans, sans-serif"


def register_fonts():
    """Use the bundled Inter (Windows/macOS builds ship it) if the system lacks it."""
    d = data_path("fonts")
    if not os.path.isdir(d):
        return
    files = [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith((".ttf", ".otf"))]
    try:
        import gi
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import PangoCairo
        fm = PangoCairo.FontMap.get_default()
        if hasattr(fm, "add_font_file"):          # Pango >= 1.56
            for f in files:
                try:
                    fm.add_font_file(f)
                except GLib.Error:
                    pass
            return
    except (ImportError, ValueError):
        pass
    if IS_WIN:
        for f in files:
            ctypes.windll.gdi32.AddFontResourceExW(f, 0x10, 0)   # FR_PRIVATE
