"""Tray icon. AppIndicator on Linux when available, otherwise Gtk.StatusIcon."""

import gi
from gi.repository import Gtk

from . import APP_NAME, osint


def _indicator_lib():
    for name in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(name, "0.1")
            return __import__("gi.repository", fromlist=[name]).__dict__[name]
        except (ValueError, ImportError, KeyError):
            continue
    return None


class Tray:
    def __init__(self, app):
        self.app = app
        self.menu = Gtk.Menu()
        self.toggle = Gtk.MenuItem(label="Show bar")
        self.toggle.connect("activate", lambda *_: app.toggle_bar())
        self.menu.append(self.toggle)
        self.menu.append(Gtk.SeparatorMenuItem())
        self.auto = Gtk.CheckMenuItem(label="Start at login")
        self.auto.connect("toggled", lambda w: self._guard or app.win.set_autostart(w.get_active()))
        self.menu.append(self.auto)
        self.note = Gtk.CheckMenuItem(label="Notifications")
        self.note.connect("toggled", lambda w: self._guard or app.set_cfg("notify", w.get_active()))
        self.menu.append(self.note)
        self.hide = Gtk.CheckMenuItem(label="Hide when Infinite Flight isn't found")
        self.hide.connect("toggled", lambda w: self._guard or app.set_cfg("auto_hide", w.get_active()))
        self.menu.append(self.hide)
        self.menu.append(Gtk.SeparatorMenuItem())
        quit_ = Gtk.MenuItem(label="Quit")
        quit_.connect("activate", lambda *_: app.win.quit())
        self.menu.append(quit_)
        self.menu.show_all()
        self.menu.connect("show", lambda *_: self.sync())
        self._guard = False

        icon = osint.data_path("icons", "tray.png")
        lib = _indicator_lib() if osint.IS_LINUX else None
        self.ind = self.status = None
        if lib is not None:
            self.ind = lib.Indicator.new(APP_NAME, icon, lib.IndicatorCategory.APPLICATION_STATUS)
            self.ind.set_title(APP_NAME)
            self.ind.set_status(lib.IndicatorStatus.ACTIVE)
            self.ind.set_menu(self.menu)
            self.ind.set_secondary_activate_target(self.toggle)   # middle click
        else:
            self.status = Gtk.StatusIcon.new_from_file(icon)
            self.status.set_tooltip_text(APP_NAME)
            self.status.set_title(APP_NAME)
            self.status.connect("activate", lambda *_: app.toggle_bar())
            self.status.connect("popup-menu", self._popup)
        self.sync()

    def _popup(self, icon, button, time):
        self.sync()
        self.menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, button, time)

    def sync(self):
        win = self.app.win
        self._guard = True
        self.toggle.set_label("Hide bar" if win.get_visible() else "Show bar")
        self.auto.set_active(osint.autostart_enabled(win.cfg))
        self.note.set_active(bool(win.cfg["notify"]))
        self.hide.set_active(bool(win.cfg["auto_hide"]))
        self._guard = False
