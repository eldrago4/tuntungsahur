"""Entry point: single-instance Gtk.Application, tray icon, background mode, self-test."""

import argparse
import os
import signal
import sys

if sys.platform.startswith("linux"):
    os.environ.setdefault("GDK_BACKEND", "x11")   # input shapes and window placement need X11

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

GLib.set_prgname("flight-overlay")              # window class, matches the .desktop file

from . import APP_ID, APP_NAME, __version__, osint  # noqa: E402


def make_factory(airports):
    from .connect import Client
    from .flight import Flight

    def factory(host, manifest_path, on_info, on_status, last_host=None, on_found=None):
        flight = Flight(airports)

        def on_update(snap):
            try:
                on_info(flight.update(snap))
            except Exception as e:  # noqa: BLE001 - one bad sample must not kill the poller
                print("flight model error:", e, file=sys.stderr)

        def status(s, d):
            if s != "connected":
                flight.reset()
            on_status(s, d)

        return Client(on_update, status, host=host, manifest_dump=manifest_path,
                      last_host=last_host, on_found=on_found)
    return factory


class App(Gtk.Application):
    def __init__(self, args):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.args = args
        self.win = None
        self.tray = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        from .flight import Airports
        from .ui import Overlay
        GLib.set_application_name(APP_NAME)
        Gtk.Window.set_default_icon_from_file(osint.data_path("icons", "icon-256.png"))
        self.hold()                       # keep running while the bar is hidden
        self.win = Overlay(make_factory(Airports()), initial_host=self.args.host, app=self,
                           background=self.args.background)
        self.add_window(self.win)
        if not self.args.no_tray:
            try:
                from .tray import Tray
                self.tray = Tray(self)
            except Exception as e:  # noqa: BLE001 - no tray is fine; the bar still works
                print("tray unavailable:", e, file=sys.stderr)
        if hasattr(GLib, "unix_signal_add"):
            for sig in (signal.SIGINT, signal.SIGTERM):
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.win.quit)

    def do_activate(self):
        # first launch: nothing extra. Launching again (menu, desktop icon): show the bar.
        if getattr(self, "_activated", False):
            self.win.show_bar()
        self._activated = True

    def toggle_bar(self):
        if self.win.get_visible():
            self.win.hide_bar()
        else:
            self.win.show_bar()

    def set_cfg(self, key, value):
        from .ui import save_config
        self.win.cfg[key] = value
        save_config(self.win.cfg)
        self.win.update_visibility()

    def on_visibility(self, visible):
        if self.tray:
            self.tray.sync()


def selftest(path):
    """Render one frame offscreen to a PNG. Used by CI to check a build starts and draws."""
    import cairo
    from . import ui

    class Dummy:
        def start(self):
            pass

        def stop(self):
            pass

    w = ui.Overlay(lambda *a: Dummy(), background=True)
    w.cfg["notify"] = False
    w.on_status("connected", "selftest")
    info = dict(phase="CRUISE", alt=37000, vs=0, gs=485, ias=279, hdg=27, mach=0.85, agl=36900,
                on_ground=False, aircraft="B789", livery="Demo", server="Expert", origin="VABB",
                dest="VIDP", origin_name="Mumbai", dest_name="New Delhi", total_nm=616, ap=True,
                ap_plus=True, gear_down=False, flaps=0, spoilers=0, atc_wait=True,
                com_name="Mumbai Control", com_freq=127.9, warning=False, progress=0.47,
                remaining_nm=326, next_fix="BUBIT", ete_s=2420)
    w.on_info(info)
    w.t_prog.v = info["progress"]
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, ui.W, ui.H)
    w.compose(cairo.Context(s), 1)
    s.write_to_png(path)
    w.quitting = True
    w.client.stop()
    # a blank frame means the drawing code is broken
    data = bytes(s.get_data())
    lit = sum(1 for i in range(3, len(data), 4) if data[i])
    print("selftest: wrote %s (%d px drawn)" % (path, lit))
    return 0 if lit > ui.W * ui.H // 4 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="flight-overlay",
                                 description="Small always-on-top bar with live Infinite Flight data.")
    ap.add_argument("--host", help="phone/tablet IP[:port] instead of auto-discovery")
    ap.add_argument("--background", action="store_true",
                    help="start hidden; show the bar when Infinite Flight is found")
    ap.add_argument("--no-tray", action="store_true", help="don't add a tray icon")
    ap.add_argument("--selftest", metavar="PNG", help="render one frame to PNG and exit")
    ap.add_argument("--version", action="version", version="%s %s" % (APP_NAME, __version__))
    args = ap.parse_args(argv)
    osint.register_fonts()
    if args.selftest:
        return selftest(args.selftest)
    osint.integrate_appimage()
    return App(args).run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
