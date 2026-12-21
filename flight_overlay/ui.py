"""Always-on-top header strip, drawn with Cairo on a transparent override-redirect window."""

import json
import math
import re
import os
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from . import APP_NAME, osint  # noqa: E402

CONFIG_DIR = osint.config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
MANIFEST_PATH = os.path.join(CONFIG_DIR, "last_manifest.txt")

W, H = 764, 62
GRIP = 24
RADIUS = 15

# x-ranges of the three sections
A_X, A_W = 32, 148
B_X, B_W = 198, 270
C_X, C_COL = 486, 67

FONT = osint.FONT_FAMILY

WHITE = (0.96, 0.97, 0.99, 1.0)
DIM = (0.62, 0.66, 0.73, 1.0)
FAINT = (0.45, 0.49, 0.56, 1.0)
GHOST = (1, 1, 1, 0.10)
ACCENT = (0.36, 0.78, 0.98, 1.0)
GREEN = (0.32, 0.86, 0.52, 1.0)
AMBER = (1.0, 0.72, 0.28, 1.0)
RED = (1.0, 0.42, 0.38, 1.0)
GROUND = (0.62, 0.70, 0.82, 1.0)
APPLUS = (0.68, 0.90, 1.0, 1.0)      # a shade lighter than the GEAR blue
VIOLET = (0.76, 0.60, 1.0, 1.0)      # ATC awaiting reply

# on the amber warning background, low-contrast colours swap to warm pale tones
WARN_REMAP = {
    FAINT: (1.0, 0.86, 0.66, 0.85), DIM: (1.0, 0.93, 0.82, 1.0), AMBER: (1.0, 0.95, 0.80, 1.0),
    ACCENT: (0.80, 0.94, 1.0, 1.0), GROUND: (1.0, 0.93, 0.82, 1.0),
}

PHASE_COLORS = {
    "PARKED": GROUND, "TAXI": GROUND, "TAKEOFF": GREEN, "CLIMB": GREEN, "CRUISE": ACCENT,
    "DESCENT": AMBER, "APPROACH": AMBER, "FINAL": (1.0, 0.55, 0.35, 1.0), "ROLLOUT": AMBER,
    "ARRIVED": GREEN, "PAUSED": DIM,
}

DEFAULTS = {
    "x": None, "y": 6, "opacity": 0.94, "click_through": True, "hover_fade": True, "host": None,
    "last_host": None, "notify": True, "auto_hide": True, "autostart": False,
}

HIDE_GRACE = 20      # seconds the bar stays after Infinite Flight goes away
PEEK_SECS = 12       # a manual launch shows the bar this long while still searching


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cfg, f, indent=1)
        os.replace(tmp, CONFIG_PATH)
    except OSError:
        pass


class Tween:
    """Exponential ease toward a target; optional angular wrap for headings."""

    def __init__(self, tau=0.22, angular=False, eps=0.05):
        self.v = None
        self.t = None
        self.tau = tau
        self.angular = angular
        self.eps = eps

    def set(self, target):
        self.t = target
        if target is None:
            self.v = None
        elif self.v is None:
            self.v = target

    def step(self, dt):
        if self.v is None or self.t is None:
            return False
        d = self.t - self.v
        if self.angular:
            d = (d + 180) % 360 - 180
        if abs(d) <= self.eps:
            self.v = self.t
            return False
        self.v += d * (1 - math.exp(-dt / self.tau))
        if self.angular:
            self.v %= 360
        return True


def rrect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


PLANE_HALF = [(7.5, 0), (6.2, -0.95), (2.0, -1.05), (-1.6, -6.9), (-3.1, -6.9), (-1.0, -1.05),
              (-4.9, -1.0), (-6.3, -3.1), (-7.3, -3.1), (-6.4, 0)]


def plane_path(cr, x, y, scale=1.0, angle=0.0):
    cr.save()
    cr.translate(x, y)
    cr.rotate(angle)
    cr.scale(scale, scale)
    pts = PLANE_HALF + [(px, -py) for px, py in reversed(PLANE_HALF[1:-1])]
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()
    cr.restore()


def fmt_int(v):
    return "{:,}".format(int(round(v)))


def fmt_dur(sec):
    if sec is None or sec < 0 or sec > 99 * 3600:
        return None
    m = int(sec // 60)
    h, m = divmod(m, 60)
    return "%dh %02dm" % (h, m) if h else "%dm" % m


def short_livery(liv):
    if not liv:
        return ""
    for sep in (" - ", " (", " – "):
        if sep in liv:
            liv = liv.split(sep)[0]
    return liv.strip()


class Overlay(Gtk.Window):
    def __init__(self, client_factory, initial_host=None, app=None, background=False):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.app = app
        self.cfg = load_config()
        self.cli_host = initial_host   # a --host flag is for this run only, never saved
        self.set_title(APP_NAME)
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.set_default_size(W, H)
        self.set_size_request(W, H)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        self.composited = visual is not None and screen.is_composited()
        if visual is not None:
            self.set_visual(visual)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK
                        | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("enter-notify-event", lambda *a: self._grip_hover(True))
        self.connect("leave-notify-event", lambda *a: self._grip_hover(False))
        self.connect("realize", lambda *a: self.apply_input_shape())
        self.connect("destroy", lambda *a: self.quit())
        self.x11 = "X11" in type(Gdk.Display.get_default()).__name__
        self.passthru = None           # Windows/macOS click-through helper, made on first show

        # state
        self.status = "searching"
        self.status_detail = ""
        self.info = {}
        self.layouts = {}
        self.tcache = {}
        self.bg_cache = None
        self.frame = None
        self.warn_cache = None
        self.static = None
        self.dyn_led = None
        self.dyn_atc = None
        self.dyn_pass = False
        self.dyn_track = None
        self.dyn_hdg = None
        self.clip = (0, 0, W, H)
        self.info_sig = None
        self.stage = None
        self.win_pos = (0, 0)
        self.drawn_sig = None
        self.warn_mode = False
        self.grip_hot = False
        self.drag = None
        self.t_prog = Tween(0.5, eps=0.0004)
        self.t_hdg = Tween(0.18, angular=True, eps=0.2)
        self.t_alt = Tween(0.12, eps=0.3)   # below FL180 the altitude counts foot by foot
        self.alt_ref = None                 # (alt ft, vs fpm, time) of the last sample
        self.dyn_alt = None
        self.t_warn = Tween(0.12, eps=0.01)
        self.t_warn.set(0.0)
        self.t_op = Tween(0.16, eps=0.005)
        self.t_op.set(self.cfg["opacity"])
        self.anim_id = None
        self.last_tick = time.monotonic()
        self.pulse_id = None
        self.pulse_ms = None
        self.last_data = 0.0
        # visibility: shown while IF is connected, for a short peek after a manual launch,
        # and for a grace period after IF goes away
        self.peek_until = 0.0 if background else time.monotonic() + PEEK_SECS
        self.lost_at = None
        self.user_hidden = False
        self.told_hidden = False
        self.ever_connected = False
        # notifications: last values + last time sent, to fire on rising edges only
        self.prev = {}
        self.sent = {}
        self.quitting = False

        self.place()
        self.client = client_factory(self.cli_host or self.cfg.get("host"), MANIFEST_PATH,
                                     lambda i: GLib.idle_add(self.on_info, i),
                                     lambda s, d: GLib.idle_add(self.on_status, s, d),
                                     self.cfg.get("last_host"),
                                     lambda h: GLib.idle_add(self._remember_host, h))
        self.client.relaxed = background
        self.client.start()
        GLib.timeout_add(140, self.poll_pointer)
        GLib.timeout_add(1000, self.watchdog)
        self.update_visibility()
        self.ensure_pulse()

    # ---------------------------------------------------------------- placement
    def place(self):
        geo = self.monitor_geo()
        x = self.cfg.get("x")
        y = self.cfg.get("y")
        if x is None:
            x = geo.x + (geo.width - W) // 2
        if y is None:
            y = geo.y + 6
        x = max(geo.x - W + 60, min(x, geo.x + geo.width - 60))
        y = max(geo.y, min(y, geo.y + geo.height - H))
        self.move(int(x), int(y))

    def move(self, x, y):
        self.win_pos = (int(x), int(y))
        super().move(int(x), int(y))

    def monitor_geo(self):
        """Work area of the primary monitor (excludes the system panel, so the clock stays visible)."""
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        return mon.get_workarea()

    def snap(self, where):
        geo = self.monitor_geo()
        m = 6
        pos = {
            "top": (geo.x + (geo.width - W) // 2, geo.y + m),
            "top-left": (geo.x + m, geo.y + m),
            "top-right": (geo.x + geo.width - W - m, geo.y + m),
            "bottom": (geo.x + (geo.width - W) // 2, geo.y + geo.height - H - m),
        }[where]
        self.move(*pos)
        self.cfg["x"], self.cfg["y"] = pos
        save_config(self.cfg)

    def apply_input_shape(self):
        win = self.get_window()
        if not win:
            return
        if self.cfg["click_through"]:
            region = cairo.Region(cairo.RectangleInt(0, 0, GRIP + 2, H))
            self.input_shape_combine_region(region)
        else:
            self.input_shape_combine_region(None)

    # ---------------------------------------------------------------- data
    def on_status(self, status, detail):
        was = self.status
        self.status = status
        self.status_detail = detail or ""
        self.info_sig = None
        if status == "connected" and was != "connected":
            self._connected()
        elif status != "connected" and was == "connected":
            self.lost_at = time.monotonic()
            self.prev = {}
        if status != "connected":
            self.info = {}
            self.t_prog.set(None)
            self.t_hdg.set(None)
            self.t_alt.set(None)
            self.alt_ref = None
            self.t_warn.set(0.0)
            self.kick()
        self.ensure_pulse()
        self.queue_draw()
        return False

    def _connected(self):
        self.lost_at = None
        if not self.ever_connected or time.monotonic() - self.sent.get("found", -1e9) > 120:
            self.alert("Infinite Flight connected", self.status_detail or "Flight data is live", key="found")
        self.ever_connected = True
        self.user_hidden = False
        self.peek_until = 0.0        # from now on the bar follows the connection
        self.update_visibility()

    def on_info(self, info):
        self.info = info
        self.last_data = time.monotonic()
        if self.status != "connected":
            self.status = "connected"
            self._connected()
            self.ensure_pulse()
        if not info.get("menu"):
            self._edges(info)
        if info.get("menu"):
            self.t_prog.set(None)
            self.t_hdg.set(None)
            self.t_alt.set(None)
            self.alt_ref = None
            self.t_warn.set(0.0)
            self.kick()
            self.ensure_pulse()
            sig = ("menu", info.get("app_state"), info.get("user"), info.get("server"), info.get("app_version"))
            if sig != self.info_sig:
                self.info_sig = sig
                self.queue_draw()
            return False
        p = info.get("progress")
        if p is None and info.get("on_ground") and info.get("phase") in ("PARKED", "TAXI", "TAKEOFF"):
            p = 0.0
        self.t_prog.set(p)
        self.t_hdg.set(info.get("hdg"))
        alt = info.get("alt")
        self.alt_ref = (alt, info.get("vs") or 0.0, time.monotonic()) if alt is not None else None
        if alt is not None and self.t_alt.v is not None and abs(alt - self.t_alt.v) > 1500:
            self.t_alt.v = alt          # new flight or teleport: jump, don't roll through the gap
        self.t_alt.set(alt)
        self.ensure_pulse()
        self.t_warn.set(1.0 if info.get("warning") else 0.0)
        # only repaint when something visible changed
        r = lambda k, q=1: None if info.get(k) is None else int(round(info[k] / q))
        alt = info.get("alt")
        alt_sig = None if alt is None else (round(alt / 100) if alt >= 18000 else "ft")
        sig = (info.get("phase"), alt_sig, r("vs", 10), r("gs"), r("ias"), r("hdg"), r("agl", 10),
               r("mach", 0.01), info.get("origin"), info.get("dest"), r("remaining_nm"), r("ete_s", 60),
               info.get("gear_down"), info.get("flaps"), info.get("ap"), info.get("spoilers"),
               info.get("callsign"), info.get("aircraft"), info.get("livery"), info.get("next_fix"),
               info.get("on_ground"), info.get("ap_plus"), info.get("warning"), info.get("atc_wait"),
               info.get("com_name"), r("com_freq", 0.005), time.strftime("%H:%M"))
        if sig != self.info_sig:
            self.info_sig = sig
            self.queue_draw()
        self.kick()
        return False

    def _remember_host(self, host):
        self.cfg["last_host"] = host
        save_config(self.cfg)
        return False

    def watchdog(self):
        # data stalled while "connected": show it, without dropping the last values
        if self.status == "connected" and self.last_data and time.monotonic() - self.last_data > 4:
            self.queue_draw()
        self.update_visibility()
        return True

    # ---------------------------------------------------------------- show / hide
    def want_visible(self):
        now = time.monotonic()
        if self.user_hidden:
            return False
        if not self.cfg["auto_hide"] or now < self.peek_until:
            return True
        if self.status == "connected":
            return True
        return self.lost_at is not None and now - self.lost_at < HIDE_GRACE

    def update_visibility(self):
        want = self.want_visible()
        if want == self.get_visible():
            return
        if want:
            self.show_all()
            self.place()
            self.set_keep_above(True)
            if not self.x11 and self.passthru is None and self.get_window():
                self.passthru = osint.PointerPassThrough(self.get_window())
            self.queue_draw()
        else:
            self.hide()
            if (self.status != "connected" and not self.ever_connected and not self.told_hidden
                    and self.peek_until):
                self.told_hidden = True
                self.alert("Waiting for Infinite Flight",
                            "The bar will show up when a flight is found on your network.", force=True)
        self.client.relaxed = not want
        self.ensure_pulse()
        if self.app and hasattr(self.app, "on_visibility"):
            self.app.on_visibility(want)

    def show_bar(self):
        """Tray / launcher: show now. Stays while searching until hidden again."""
        self.user_hidden = False
        self.peek_until = time.monotonic() + (10 ** 9 if self.status != "connected" else PEEK_SECS)
        self.update_visibility()

    def hide_bar(self):
        self.user_hidden = True
        self.peek_until = 0.0
        self.update_visibility()

    # ---------------------------------------------------------------- notifications
    def alert(self, title, body, key=None, every=0, force=False):
        if not (self.cfg["notify"] or force):
            return
        now = time.monotonic()
        if key and now - self.sent.get(key, -1e9) < every:
            return
        if key:
            self.sent[key] = now
        osint.notify(self.app, title, body, key or "flight-overlay")

    def _edges(self, info):
        """Notify on things turning on (not while they stay on)."""
        p = self.prev
        if info.get("atc_wait") and not p.get("atc_wait"):
            self.alert("ATC is waiting for your reply", info.get("com_name") or "Open the ATC menu in Infinite Flight",
                        key="atc", every=45)
        if info.get("warning") and not p.get("warning"):
            self.alert(info.get("warning_kind") or "Aircraft warning", "Infinite Flight reports an active warning.",
                        key="warn", every=120)
        if info.get("phase") == "ARRIVED" and p.get("phase") not in (None, "ARRIVED"):
            dest = info.get("dest") or ""
            self.alert("Arrived" + (" at " + dest if dest else ""), info.get("dest_name") or "Flight complete",
                        key="arrived", every=300)
        self.prev = {k: info.get(k) for k in ("atc_wait", "warning", "phase")}

    # ---------------------------------------------------------------- animation
    def kick(self):
        if self.anim_id is None:
            self.last_tick = time.monotonic()
            self.anim_id = GLib.timeout_add(50, self.tick)   # 20 fps is plenty for a glide

    def tick(self):
        # 20 fps, only while something is actually gliding; repaint only the region that changed
        now = time.monotonic()
        dt = min(0.1, now - self.last_tick)
        self.last_tick = now
        moving = self.t_prog.step(dt)
        moving |= self.t_hdg.step(dt)
        if self.alt_ref:
            # glide between 5 Hz samples: aim where the climb/descent rate says we are now
            a, vs, t0 = self.alt_ref
            self.t_alt.t = a + vs / 60.0 * min(now - t0, 0.6)
            moving |= self.t_alt.step(dt) or (abs(vs) >= 30 and a < 18500)
        moving |= self.t_warn.step(dt)
        if self.t_op.step(dt):
            moving = True
            if self.composited:
                self.set_opacity(self.t_op.v)
        sig = self.anim_sig()
        old = self.drawn_sig
        if sig != old:
            if old is None or sig[2] != old[2]:
                self.queue_draw()                                       # warning crossfade: whole bar
            else:
                if sig[0] != old[0]:
                    self.queue_draw_area(B_X - 4, 6, B_W + 8, 28)       # progress track only
                if sig[1] != old[1]:
                    self.queue_draw_area(C_X + 2 * C_COL - 2, 18, 28, 28)  # heading dial only
                if sig[3] != old[3]:
                    self.queue_draw_area(C_X - 3, 20, C_COL - 2, 24)       # altitude digits only
            self.drawn_sig = sig
        if not moving:
            self.anim_id = None
            return False
        return True

    def anim_sig(self):
        a = self.t_alt.v
        return (round((self.t_prog.v or 0) * B_W * 3), round((self.t_hdg.v or 0) * 2),
                round((self.t_warn.v or 0) * 40), round(a) if a is not None and a < 18000 else None)

    def ensure_pulse(self):
        # searching: 20 fps LED pulse · ATC awaiting reply: 12.5 fps breathing · otherwise no timer
        if not self.get_visible():
            want = None
        elif self.status != "connected":
            want = 50
        elif self.info.get("atc_wait") and not self.info.get("menu"):
            want = 100
        else:
            want = None
        if want == self.pulse_ms:
            return
        if self.pulse_id is not None:
            GLib.source_remove(self.pulse_id)
            self.pulse_id = None
        if want:
            self.pulse_id = GLib.timeout_add(want, self._pulse)
        self.pulse_ms = want

    def _pulse(self):
        # repaint only the animated spot; the rest of the window is untouched
        if self.status == "connected" and self.dyn_atc:
            x, y, _ = self.dyn_atc
            self.queue_draw_area(int(x) - 4, int(y) - 4, 44, 24)
        elif self.dyn_led:
            lx, ly, _ = self.dyn_led
            self.queue_draw_area(int(lx) - 8, int(ly) - 8, 16, 16)
        else:
            self.queue_draw()
        return True

    def poll_pointer(self):
        if not self.get_visible():
            return True
        inside = False
        if self.cfg["click_through"] and not self.drag:
            seat = Gdk.Display.get_default().get_default_seat()
            _, px, py = seat.get_pointer().get_position()
            wx, wy = self.win_pos
            inside = wx + GRIP + 2 <= px < wx + W and wy <= py < wy + H
        if self.passthru is not None:
            # no input shapes off X11: let clicks through everywhere except the grip
            self.passthru.set_passthrough(inside)
        if not (self.cfg["hover_fade"] and self.cfg["click_through"]) or self.drag:
            target = self.cfg["opacity"]
        else:
            target = 0.12 if inside else self.cfg["opacity"]
        if self.t_op.t != target:
            self.t_op.set(target)
            self.kick()
        return True

    # ---------------------------------------------------------------- input
    def _grip_hover(self, on):
        self.grip_hot = on
        self.queue_draw()

    def on_press(self, w, ev):
        in_grip = ev.x < GRIP + 2 or not self.cfg["click_through"]
        if not in_grip:
            return False
        if ev.button == 1 and ev.type == Gdk.EventType._2BUTTON_PRESS:
            self.drag = None
            self.snap("top")
            return True
        if ev.button == 1:
            wx, wy = self.win_pos
            self.drag = (ev.x_root - wx, ev.y_root - wy)
            return True
        if ev.button == 3:
            self.popup_menu(ev)
            return True
        return False

    def on_motion(self, w, ev):
        if self.drag:
            nx, ny = int(ev.x_root - self.drag[0]), int(ev.y_root - self.drag[1])
            geo = self.monitor_geo()
            cx = geo.x + (geo.width - W) // 2
            if abs(nx - cx) < 24:
                nx = cx  # magnetic centre line
            if abs(ny - (geo.y + 6)) < 14:
                ny = geo.y + 6
            self.move(nx, ny)
        return False

    def on_release(self, w, ev):
        if self.drag and ev.button == 1:
            self.drag = None
            self.cfg["x"], self.cfg["y"] = self.win_pos
            save_config(self.cfg)
        return False

    def popup_menu(self, ev):
        m = Gtk.Menu()

        def item(label, cb):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda *_: cb())
            m.append(it)

        def check(label, key, after=None):
            it = Gtk.CheckMenuItem(label=label)
            it.set_active(bool(self.cfg[key]))

            def toggled(w):
                self.cfg[key] = w.get_active()
                save_config(self.cfg)
                if after:
                    after()
            it.connect("toggled", toggled)
            m.append(it)

        hdr = Gtk.MenuItem(label=self._status_line())
        hdr.set_sensitive(False)
        m.append(hdr)
        m.append(Gtk.SeparatorMenuItem())
        check("Click-through (only the grip takes clicks)", "click_through", self._click_through_changed)
        check("Fade when the pointer is over it", "hover_fade")
        check("Hide when Infinite Flight isn't found", "auto_hide", self.update_visibility)
        check("Notifications", "notify")
        auto = Gtk.CheckMenuItem(label="Start at login")
        auto.set_active(osint.autostart_enabled(self.cfg))
        auto.connect("toggled", lambda w: self.set_autostart(w.get_active()))
        m.append(auto)

        op = Gtk.MenuItem(label="Opacity")
        sub = Gtk.Menu()
        group = None
        for pct in (100, 94, 85, 75, 60):
            r = Gtk.RadioMenuItem.new_with_label_from_widget(group, "%d%%" % pct)
            group = group or r
            r.set_active(abs(self.cfg["opacity"] - pct / 100) < 0.005)
            r.connect("toggled", self._set_opacity, pct / 100)
            sub.append(r)
        op.set_submenu(sub)
        m.append(op)

        pos = Gtk.MenuItem(label="Snap to")
        sub2 = Gtk.Menu()
        for label, key in (("Top centre", "top"), ("Top left", "top-left"),
                           ("Top right", "top-right"), ("Bottom centre", "bottom")):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda _w, k=key: self.snap(k))
            sub2.append(it)
        pos.set_submenu(sub2)
        m.append(pos)

        m.append(Gtk.SeparatorMenuItem())
        item("Connect to device IP…", self.ask_host)
        if self.cfg.get("host"):
            item("Use auto-discovery", lambda: self.set_host(None))
        if os.path.exists(MANIFEST_PATH):
            item("Open last state manifest", lambda: osint.open_path(MANIFEST_PATH))
        m.append(Gtk.SeparatorMenuItem())
        item("Hide bar", self.hide_bar)
        item("Quit", self.quit)
        m.show_all()
        m.popup_at_pointer(ev)

    def _click_through_changed(self):
        self.apply_input_shape()
        if self.passthru is not None and not self.cfg["click_through"]:
            self.passthru.set_passthrough(False)

    def set_autostart(self, on):
        if osint.set_autostart(on, self.cfg):
            self.cfg["autostart"] = bool(on)
            save_config(self.cfg)

    def _set_opacity(self, w, val):
        if w.get_active():
            self.cfg["opacity"] = val
            save_config(self.cfg)
            self.t_op.set(val)
            self.kick()

    def _status_line(self):
        return {
            "connected": "Connected · %s" % self.status_detail,
            "connecting": "Connecting to %s…" % self.status_detail,
            "searching": "Searching the LAN for Infinite Flight…",
            "lost": "Connection lost · retrying",
        }.get(self.status, self.status)

    def ask_host(self):
        d = Gtk.Dialog(title="Infinite Flight device", flags=0)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Connect", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        d.set_keep_above(True)
        box = d.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)
        box.add(Gtk.Label(label="Phone/tablet IP address (port 10112 is used by default):", xalign=0))
        e = Gtk.Entry()
        e.set_text(self.cfg.get("host") or "192.168.")
        e.set_activates_default(True)
        box.add(e)
        d.show_all()
        if d.run() == Gtk.ResponseType.OK and e.get_text().strip():
            self.set_host(e.get_text().strip())
        d.destroy()

    def set_host(self, host):
        self.cfg["host"] = host
        save_config(self.cfg)
        self.client.set_host(host)

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.client.stop()
        if self.app is not None:
            self.app.quit()
        else:
            Gtk.main_quit()

    # ---------------------------------------------------------------- drawing helpers
    def layout(self, cr, role, size, weight=Pango.Weight.NORMAL, spacing=0.0, tnum=True):
        lay = self.layouts.get(role)
        if lay is None:
            lay = PangoCairo.create_layout(self._stage(self.get_scale_factor())[0])
            fd = Pango.FontDescription()
            fd.set_family(FONT)
            fd.set_absolute_size(size * Pango.SCALE)
            fd.set_weight(weight)
            lay.set_font_description(fd)
            attrs = Pango.AttrList()
            if tnum:
                attrs.insert(Pango.attr_font_features_new("tnum 1, cv11 1"))
            if spacing:
                attrs.insert(Pango.attr_letter_spacing_new(int(spacing * Pango.SCALE)))
            lay.set_attributes(attrs)
            self.layouts[role] = lay
        return lay

    def text(self, cr, lay, s, x, baseline, color, align="l", maxw=None):
        """Draw text from a bitmap cache: Pango shaping only happens when a string first appears."""
        if self.warn_mode:
            color = WARN_REMAP.get(color, color)
        surf, w, base = self._entry(lay, s, color, maxw)
        if align == "r":
            x -= w
        elif align == "c":
            x -= w / 2
        cr.set_source_surface(surf, round(x) - 2, round(baseline - base) - 2)
        cr.paint()
        return w

    def _entry(self, lay, s, color, maxw=None):
        sc = self.get_scale_factor()
        key = (id(lay), s, color, maxw, sc)
        ent = self.tcache.get(key)
        if ent is None:
            ent = self._render_text(lay, s, color, maxw, sc)
            if len(self.tcache) > 600:
                self.tcache.clear()
            self.tcache[key] = ent
        return ent

    def _render_text(self, lay, s, color, maxw, sc):
        lay.set_text(s, -1)
        if maxw:
            lay.set_width(int(maxw * Pango.SCALE))
            lay.set_ellipsize(Pango.EllipsizeMode.END)
        else:
            lay.set_width(-1)
            lay.set_ellipsize(Pango.EllipsizeMode.NONE)
        _ink, logical = lay.get_pixel_extents()
        w, h = logical.width, logical.height
        # shape + rasterise on one long-lived context (a fresh context per string forces
        # HarfBuzz/cairo font re-setup, ~15 ms each), then copy the pixels out
        st, sc_ = self._stage(sc)
        st.save()
        st.set_operator(cairo.OPERATOR_CLEAR)
        st.paint()
        st.restore()
        st.set_source_rgba(*color)
        st.move_to(2 - logical.x, 2 - logical.y)
        PangoCairo.show_layout(st, lay)
        st.get_target().flush()
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int((w + 4) * sc), int((h + 4) * sc))
        surf.set_device_scale(sc, sc)
        c = cairo.Context(surf)
        c.set_operator(cairo.OPERATOR_SOURCE)
        c.set_source_surface(st.get_target(), 0, 0)
        c.paint()
        surf.flush()
        return surf, w, lay.get_baseline() / Pango.SCALE - logical.y

    def _stage(self, sc):
        if self.stage is None or self.stage[1] != sc:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(W * sc), int(H * sc))
            surf.set_device_scale(sc, sc)
            cr = cairo.Context(surf)
            fo = cairo.FontOptions()
            fo.set_antialias(cairo.ANTIALIAS_GRAY)
            fo.set_hint_metrics(cairo.HINT_METRICS_OFF)
            PangoCairo.context_set_font_options(PangoCairo.create_context(cr), fo)
            self.stage = (cr, sc)
            for lay in self.layouts.values():
                PangoCairo.update_layout(cr, lay)
            self.tcache.clear()
        return self.stage

    def L(self, cr, name):
        lay = self.layouts.get(name)
        if lay is not None:
            return lay
        spec = {
            "tiny": (9, Pango.Weight.BOLD, 1.1),
            "phase": (10, Pango.Weight.BOLD, 1.4),
            "small": (10.5, Pango.Weight.MEDIUM, 0),
            "smallb": (10.5, Pango.Weight.SEMIBOLD, 0),
            "mid": (14, Pango.Weight.SEMIBOLD, 0),
            "icao": (17, Pango.Weight.BOLD, 0.6),
            "val": (16.5, Pango.Weight.SEMIBOLD, 0),
            "pill": (8.5, Pango.Weight.BOLD, 0.6),
        }[name]
        return self.layout(cr, name, *spec)

    def tri(self, cr, cx, baseline, way, color):
        """Small solid triangle sitting on a text baseline: 'up', 'down' or 'right'."""
        if self.warn_mode:
            color = WARN_REMAP.get(color, color)
        cy = baseline - 3.6
        pts = {"up": ((cx - 3.6, cy + 3.1), (cx + 3.6, cy + 3.1), (cx, cy - 3.3)),
               "down": ((cx - 3.6, cy - 3.1), (cx + 3.6, cy - 3.1), (cx, cy + 3.3)),
               "right": ((cx - 2.6, cy - 3.4), (cx - 2.6, cy + 3.4), (cx + 3.2, cy))}[way]
        cr.move_to(*pts[0])
        for p in pts[1:]:
            cr.line_to(*p)
        cr.close_path()
        cr.set_source_rgba(*color)
        cr.fill()

    def pill(self, cr, x, y, label, state):
        """state: True on, False off, 'warn' amber."""
        lay = self.L(cr, "pill")
        if state is True:
            fill, fg = (GREEN[0], GREEN[1], GREEN[2], 0.18), GREEN
        elif state == "warn":
            fill, fg = (AMBER[0], AMBER[1], AMBER[2], 0.18), AMBER
        elif state == "info":
            fill, fg = (ACCENT[0], ACCENT[1], ACCENT[2], 0.16), ACCENT
        elif state == "plus":
            fill, fg = (APPLUS[0], APPLUS[1], APPLUS[2], 0.22), APPLUS
        elif state == "atc" and not self.dyn_pass:
            self.dyn_atc = (x, y, label)          # breathing badge: painted per-frame in compose
            return self._entry(lay, label, VIOLET)[1] + 10
        elif state == "atc":
            b = 0.5 + 0.5 * math.sin(time.monotonic() * 2 * math.pi / 1.6)   # 1.6 s breathing
            fill, fg = (VIOLET[0], VIOLET[1], VIOLET[2], 0.20 + 0.30 * b), VIOLET
            halo_w = self._entry(lay, label, fg)[1] + 10
            cr.set_source_rgba(VIOLET[0], VIOLET[1], VIOLET[2], 0.10 + 0.18 * b)
            rrect(cr, x - 2, y - 2, halo_w + 4, 18, 6)
            cr.fill()
        else:
            fill, fg = (1, 1, 1, 0.05), FAINT
        if self.warn_mode:
            fill = (0, 0, 0, 0.18) if fill[3] < 0.1 else (fill[0], fill[1], fill[2], fill[3] + 0.1)
        w, h = self._entry(lay, label, WARN_REMAP.get(fg, fg) if self.warn_mode else fg)[1] + 10, 14
        rrect(cr, x, y, w, h, 4)
        cr.set_source_rgba(*fill)
        cr.fill()
        self.text(cr, lay, label, x + 5, y + 10.5, fg)
        return w

    # ---------------------------------------------------------------- draw
    def on_draw(self, _w, wcr):
        # compose the frame in client memory, then push it to X in a single upload
        sc = self.get_scale_factor()
        if self.frame is None or self.frame[0] != sc:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * sc, H * sc)
            surf.set_device_scale(sc, sc)
            self.frame = (sc, surf)
        surf = self.frame[1]
        cr = cairo.Context(surf)
        x1, y1, x2, y2 = wcr.clip_extents()       # GTK hands us only the invalidated area
        self.clip = (x1, y1, x2, y2)
        cr.rectangle(x1, y1, x2 - x1, y2 - y1)
        cr.clip()
        self.compose(cr, sc)
        surf.flush()
        wcr.set_operator(cairo.OPERATOR_SOURCE)
        wcr.set_source_surface(surf, 0, 0)
        wcr.paint()
        return True

    def _hit(self, x, y, w, h):
        """Does this box touch the area being repainted?"""
        x1, y1, x2, y2 = self.clip
        return x < x2 and x + w > x1 and y < y2 and y + h > y1

    def compose(self, cr, sc):
        """Static content is rendered once per visible change; animated bits (searching LED,
        ATC badge breathing) are painted on top, so pulse frames cost a blit + two small shapes."""
        stale = self.status == "connected" and self.last_data and time.monotonic() - self.last_data > 4
        sig = (sc, self.status, self.status_detail, self.info_sig, round((self.t_warn.v or 0) * 40), self.grip_hot,
               bool(self.drag), bool(stale), self.cfg.get("host"))
        if self.static is None or self.static[0] != sig:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * sc, H * sc)
            surf.set_device_scale(sc, sc)
            self.dyn_led = None
            self.dyn_atc = None
            self.dyn_track = None
            self.dyn_hdg = None
            self.dyn_alt = None
            self.compose_static(cairo.Context(surf), sc)
            surf.flush()
            self.static = (sig, surf, self.warn_mode)
        self.warn_mode = self.static[2]
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_surface(self.static[1], 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        # animated layers, each only if it lies inside the repainted area
        if self.dyn_track and self._hit(B_X - 4, 6, B_W + 8, 28):
            self.draw_track(cr)
        if self.dyn_hdg and self._hit(self.dyn_hdg[0] - 14, self.dyn_hdg[1] - 15, 28, 30):
            hx, hy, hraw = self.dyn_hdg
            self.draw_heading(cr, hx, hy, self.t_hdg.v if self.t_hdg.v is not None else hraw)
        if self.dyn_alt and self.t_alt.v is not None and self._hit(C_X - 3, 20, C_COL - 2, 24):
            x, y, c = self.dyn_alt
            self.text(cr, self.L(cr, "val"), fmt_int(self.t_alt.v), x, y, c)
        if self.dyn_led and self._hit(self.dyn_led[0] - 8, self.dyn_led[1] - 8, 16, 16):
            lx, ly, led = self.dyn_led
            glow = 0.5 + 0.5 * math.sin(time.monotonic() * 4)
            cr.set_source_rgba(led[0], led[1], led[2], 0.25 * glow)
            cr.arc(lx, ly, 5.5, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(led[0], led[1], led[2], 0.55 + 0.45 * glow)
            cr.arc(lx, ly, 3, 0, 2 * math.pi)
            cr.fill()
        if self.dyn_atc and self._hit(self.dyn_atc[0] - 4, self.dyn_atc[1] - 4, 44, 24):
            x, y, label = self.dyn_atc
            self.dyn_pass = True
            self.pill(cr, x, y, label, "atc")
            self.dyn_pass = False

    def compose_static(self, cr, sc):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        if self.bg_cache is None or self.bg_cache[0] != sc:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * sc, H * sc)
            surf.set_device_scale(sc, sc)
            self.draw_background(cairo.Context(surf))
            self.bg_cache = (sc, surf)
        cr.set_source_surface(self.bg_cache[1], 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        wv = self.t_warn.v or 0.0
        if wv > 0.01:
            if self.warn_cache is None or self.warn_cache[0] != sc:
                ws = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * sc, H * sc)
                ws.set_device_scale(sc, sc)
                self.draw_background(cairo.Context(ws), warn=True)
                self.warn_cache = (sc, ws)
            cr.set_source_surface(self.warn_cache[1], 0, 0)
            cr.paint_with_alpha(wv)
        self.warn_mode = wv > 0.5
        self.draw_grip(cr)
        self.drawn_sig = self.anim_sig()

        if self.status == "connected" and self.info.get("menu"):
            self.draw_menu(cr)
            return
        connected = self.status == "connected" and self.info
        self.draw_identity(cr, connected)
        self.draw_route(cr, connected)
        self.draw_metrics(cr, connected)

    def draw_background(self, cr, warn=False):
        # body
        rrect(cr, 0.5, 0.5, W - 1, H - 1, RADIUS)
        g = cairo.LinearGradient(0, 0, 0, H)
        if warn:   # IF reports active warnings: amber
            g.add_color_stop_rgba(0, 0.70, 0.43, 0.05, 0.985)
            g.add_color_stop_rgba(1, 0.56, 0.32, 0.02, 0.985)
        else:
            g.add_color_stop_rgba(0, 0.085, 0.10, 0.135, 0.975)
            g.add_color_stop_rgba(1, 0.055, 0.065, 0.09, 0.975)
        cr.set_source(g)
        cr.fill_preserve()
        cr.set_line_width(1.5 if warn else 1)
        if warn:
            cr.set_source_rgba(1.0, 0.80, 0.40, 0.9)
        else:
            cr.set_source_rgba(1, 1, 1, 0.09)
        cr.stroke()
        # top sheen
        rrect(cr, 1.5, 1.5, W - 3, H - 3, RADIUS - 1)
        sg = cairo.LinearGradient(0, 0, 0, 10)
        sg.add_color_stop_rgba(0, 1, 1, 1, 0.05)
        sg.add_color_stop_rgba(1, 1, 1, 1, 0.0)
        cr.set_source(sg)
        cr.set_line_width(1)
        cr.stroke()
        for x in (B_X - 10, C_X - 10):
            cr.set_source_rgba(1, 1, 1, 0.07)
            cr.rectangle(x, 12, 1, H - 24)
            cr.fill()

    def draw_grip(self, cr):
        a = 0.6 if (self.grip_hot or self.drag) else 0.26
        cr.set_source_rgba(1, 1, 1, a)
        for cx in (10.5, 15.5):
            for cy in (H / 2 - 6, H / 2, H / 2 + 6):
                cr.arc(cx, cy, 1.35, 0, 2 * math.pi)
                cr.fill()

    def draw_menu(self, cr):
        """Connected to IF, but not in a flight yet."""
        i = self.info
        lx, ly = A_X + 4, 15.5
        cr.set_source_rgba(*GREEN)
        cr.arc(lx, ly, 3, 0, 2 * math.pi)
        cr.fill()
        self.text(cr, self.L(cr, "phase"), "CONNECTED", A_X + 13, 19.5, GREEN)
        self.text(cr, self.L(cr, "mid"), i.get("user") or "Infinite Flight", A_X, 38.5, WHITE, maxw=A_W)
        ver = i.get("app_version") or ""
        ver = "IF " + ".".join(ver.split(".")[:2]) if ver else "Infinite Flight"
        sub = " · ".join(x for x in (ver, self.status_detail) if x)
        self.text(cr, self.L(cr, "small"), sub, A_X, 53, FAINT, maxw=A_W)

        x0, x1 = B_X, B_X + B_W
        state = i.get("app_state") or ""
        nice = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", state) or "Not in a flight"
        self.text(cr, self.L(cr, "smallb"), "Spawn into a flight to start", (x0 + x1) / 2, 25, DIM, align="c")
        self.text(cr, self.L(cr, "small"), "IF is on: %s" % nice, (x0 + x1) / 2, 42, FAINT, align="c", maxw=B_W)
        self.text(cr, self.L(cr, "small"), "Flight data appears once you're in the cockpit",
                  (x0 + x1) / 2, 55, FAINT, align="c", maxw=B_W)
        self.draw_metrics(cr, False)

    def draw_identity(self, cr, connected):
        i = self.info
        stale = connected and time.monotonic() - self.last_data > 4
        if connected and not stale:
            phase = i.get("phase") or "—"
            col = PHASE_COLORS.get(phase, ACCENT)
            led, glow = col, 0.0
        else:
            phase = {"searching": "SEARCHING", "connecting": "CONNECTING",
                     "lost": "RECONNECTING"}.get(self.status, "SEARCHING")
            if stale:
                phase = "NO DATA"
            col = AMBER if self.status != "lost" else RED
            led = col
            glow = 1.0  # pulsing LED drawn per-frame

        # LED (pulsing variant is drawn per-frame in compose)
        lx, ly = A_X + 4, 15.5
        if glow:
            self.dyn_led = (lx, ly, led)
        else:
            cr.set_source_rgba(*led)
            cr.arc(lx, ly, 3, 0, 2 * math.pi)
            cr.fill()
        self.text(cr, self.L(cr, "phase"), phase, A_X + 13, 19.5, col)

        if connected:
            call = i.get("callsign") or ""
            ac = i.get("aircraft") or ""
            liv = short_livery(i.get("livery"))
            main = call or ac or "Aircraft"
            rest = " · ".join(x for x in ((ac if call else ""), liv) if x)
            w = self.text(cr, self.L(cr, "mid"), main, A_X, 38.5, WHITE, maxw=A_W)
            if rest and w < A_W - 24:
                self.text(cr, self.L(cr, "small"), rest, A_X + w + 6, 38.5, DIM, maxw=A_W - w - 6)
            # COM1 station · frequency · ATC badge (violet + breathing while ATC awaits a reply)
            cn, cf = i.get("com_name"), i.get("com_freq")
            aw = i.get("atc_wait")
            waiting = bool(aw)
            sm, smb = self.L(cr, "small"), self.L(cr, "smallb")
            freq = "%.2f" % cf if cf else ""
            fw = self._entry(sm, freq, FAINT)[1] + 6 if freq else 0
            pw = self._entry(self.L(cr, "pill"), "ATC", VIOLET)[1] + 10 if aw is not None else 0
            x = A_X
            if cn:
                room = A_W - fw - (pw + 6 if pw else 0)
                if room > 24:
                    x += self.text(cr, smb, cn, x, 53, VIOLET if waiting else DIM, maxw=room) + 6
            if freq:
                x += self.text(cr, sm, freq, x, 53, VIOLET if waiting else FAINT) + 6
            if aw is not None:
                self.pill(cr, x, 42.5, "ATC", "atc" if waiting else False)
        else:
            self.text(cr, self.L(cr, "mid"), "Infinite Flight", A_X, 38.5, WHITE, maxw=A_W)
            sub = self.status_detail if self.status in ("connecting",) else \
                (self.cfg.get("host") or "Auto-discover · LAN")
            self.text(cr, self.L(cr, "small"), sub, A_X, 53, FAINT, maxw=A_W)

    def draw_route(self, cr, connected):
        i = self.info
        x0, x1 = B_X, B_X + B_W
        icao = self.L(cr, "icao")
        if not connected:
            self.text(cr, self.L(cr, "smallb"), "Waiting for your flight", (x0 + x1) / 2, 25, DIM, align="c")
            self.text(cr, self.L(cr, "small"), "Spawn in · Settings › General › IF Connect",
                      (x0 + x1) / 2, 42, FAINT, align="c", maxw=B_W)
            self.text(cr, self.L(cr, "small"), "Same Wi-Fi as this PC · no VPN · not guest Wi-Fi",
                      (x0 + x1) / 2, 55, FAINT, align="c", maxw=B_W)
            return

        org = i.get("origin") or "····"
        dst = i.get("dest") or "····"
        wl = self.text(cr, icao, org, x0, 26, WHITE if i.get("origin") else FAINT)
        wr = self.text(cr, icao, dst, x1, 26, WHITE if i.get("dest") else FAINT, align="r")

        # track
        tx0, tx1, ty = x0 + wl + 12, x1 - wr - 12, 19.5
        # the track itself is drawn per frame on top of the cached frame (see draw_track)
        self.dyn_track = (tx0, tx1, ty, i.get("on_ground") is False)

        # cities
        sm = self.L(cr, "small")
        half = B_W / 2 - 6
        if i.get("origin_name"):
            self.text(cr, sm, i["origin_name"], x0, 41, FAINT, maxw=half)
        if i.get("dest_name"):
            self.text(cr, sm, i["dest_name"], x1, 41, FAINT, align="r", maxw=half)

        # remaining / ETE / ETA
        parts = []
        rem = i.get("remaining_nm")
        ete = i.get("ete_s")
        phase = i.get("phase")
        if phase == "ARRIVED":
            parts.append("Arrived")
        else:
            if rem is not None:
                parts.append("%s nm" % fmt_int(rem))
            d = fmt_dur(ete)
            if d:
                parts.append("ETE " + d)
                parts.append("ETA " + time.strftime("%H:%M", time.localtime(time.time() + ete)))
            if not parts:
                if i.get("dest"):
                    parts.append("Ready")
                else:
                    parts.append("No flight plan filed")
        nf = i.get("next_fix")
        line = "  ·  ".join(parts)
        lay = self.L(cr, "smallb")
        if nf and phase not in ("ARRIVED", "PARKED") and nf != i.get("dest") and rem is not None:
            # next fix, led by a drawn triangle (font coverage of ▸ differs between systems)
            line = "%s   %s" % (nf, line)
            w = self._entry(lay, line, DIM, B_W - 9)[1]
            sx = (x0 + x1) / 2 - (w + 9) / 2
            self.tri(cr, sx + 2.5, 55, "right", DIM)
            self.text(cr, lay, line, sx + 9, 55, DIM, maxw=B_W - 9)
        else:
            self.text(cr, lay, line, (x0 + x1) / 2, 55, DIM, align="c", maxw=B_W)

    def draw_metrics(self, cr, connected):
        i = self.info
        tiny = self.L(cr, "tiny")
        val = self.L(cr, "val")
        sm = self.L(cr, "small")
        cols = [C_X + k * C_COL for k in range(4)]

        def col(k, label, value, sub=None, sub_col=DIM, vcol=WHITE, arrow=None):
            x = cols[k]
            self.text(cr, tiny, label, x, 17, FAINT)
            if value is not None:
                self.text(cr, val, value, x, 37.5, vcol if connected else FAINT)
            if arrow:
                self.tri(cr, x + 3.5, 53, arrow, sub_col)
                x += 10
            if sub:
                self.text(cr, sm, sub, x, 53, sub_col, maxw=C_COL - 4)

        # ALT
        alt = i.get("alt") if connected else None
        if alt is None:
            col(0, "ALT", "—")
        else:
            if alt >= 18000:
                a = "FL%03d" % round(alt / 100)
            else:
                a = None                      # counted foot by foot in compose()
                self.dyn_alt = (cols[0], 37.5, WHITE)
            vs = i.get("vs")
            if vs is None:
                col(0, "ALT", a)
            elif abs(vs) < 100:
                col(0, "ALT", a, "level", FAINT)
            else:
                up = vs > 0
                col(0, "ALT", a, fmt_int(round(abs(vs) / 10) * 10), GREEN if up else AMBER,
                    arrow="up" if up else "down")

        # SPEED
        gs = i.get("gs") if connected else None
        if gs is None:
            col(1, "GS  KT", "—")
        else:
            ias = i.get("ias")
            col(1, "GS  KT", fmt_int(max(0, gs)), ("IAS %s" % fmt_int(max(0, ias))) if ias is not None else None)

        # HEADING
        hdg = i.get("hdg") if connected else None
        if hdg is None:
            col(2, "HDG", "—")
        else:
            h = int(round(hdg)) % 360 or 360
            agl = i.get("agl")
            mach = i.get("mach")
            sub = None
            if agl is not None and not i.get("on_ground") and agl < 2500:
                sub = "AGL %s" % fmt_int(max(0, agl))
            elif mach is not None and mach >= 0.3:
                sub = "M .%02d" % round(mach * 100) if mach < 1 else "M %.2f" % mach
            x = cols[2]
            self.text(cr, tiny, "HDG", x, 17, FAINT)
            self.dyn_hdg = (x + 11, 32.5, hdg)      # arrow drawn per frame (smooth rotation)
            self.text(cr, self.L(cr, "smallb"), "%03d°" % h, x + 26, 36.5, DIM)
            if sub:
                self.text(cr, sm, sub, x, 53, DIM, maxw=C_COL - 4)

        # SYSTEMS
        x = cols[3]
        if not connected:
            self.text(cr, tiny, "SYS", x, 17, FAINT)
            self.text(cr, val, "—", x, 37.5, FAINT)
            return
        row1, row2, row3 = [], [], []
        if i.get("ap") is not None:
            row1.append(("AP", True if i["ap"] else False))
        if i.get("ap_plus") is not None:
            row1.append(("AP+", "plus" if i["ap_plus"] else False))
        gd = i.get("gear_down")
        if gd is not None:
            row2.append(("GEAR", "info" if gd else False))
        fl = i.get("flaps")
        if fl is not None:
            row2.append(("F%d" % fl if fl else "F0", "warn" if fl else False))
        if i.get("spoilers"):
            row3.append(("SPLR", "warn"))
        rows = [r for r in (row1, row2, row3) if r]
        if not rows:
            self.text(cr, tiny, "SYS", x, 17, FAINT)
            self.text(cr, sm, "n/a", x, 37.5, FAINT)
            return
        gap = 3 if len(rows) == 3 else 4
        y = (H - (len(rows) * 14 + (len(rows) - 1) * gap)) / 2
        for row in rows:
            xx = x
            for label, st in row:
                xx += self.pill(cr, xx, y, label, st) + 4
            y += 14 + gap

    def draw_track(self, cr):
        """Progress track: faint line still to fly, rounded dashes flown, circle marker."""
        tx0, tx1, ty, airborne = self.dyn_track
        prog = self.t_prog.v
        has_route = prog is not None
        p = max(0.0, min(1.0, prog or 0.0))
        px = tx0 + (tx1 - tx0) * p

        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        # still to fly: a faint hairline
        cr.set_line_width(1.5)
        cr.set_source_rgba(1, 1, 1, 0.13 if has_route else 0.08)
        marker = has_route or airborne
        gap = 5.0 if (marker and has_route) else 0.0      # keep lines out of the see-through marker
        if tx1 > px + gap:
            cr.move_to(max(px + gap, tx0), ty)
            cr.line_to(tx1, ty)
            cr.stroke()
        # flown: smooth broken line, rounded dashes anchored at the origin (they don't crawl as
        # progress grows), fading in from the origin up to the marker
        if has_route and px - gap > tx0 + 1:
            lg = cairo.LinearGradient(tx0, 0, px, 0)
            lg.add_color_stop_rgba(0, ACCENT[0], ACCENT[1], ACCENT[2], 0.30)
            lg.add_color_stop_rgba(1, ACCENT[0], ACCENT[1], ACCENT[2], 1.0)
            cr.set_source(lg)
            cr.set_line_width(2.4)
            cr.set_dash([4.0, 4.2], 0)
            cr.move_to(tx0, ty)
            cr.line_to(px - gap, ty)
            cr.stroke()
            cr.set_dash([])
        # end caps
        for ex, on in ((tx0, True), (tx1, p >= 0.999)):
            if marker and has_route and abs(ex - px) < 6:
                continue                      # hidden under the marker
            cr.set_source_rgba(*(ACCENT if (on and has_route) else (1, 1, 1, 0.35)))
            cr.arc(ex, ty, 2.6, 0, 2 * math.pi)
            cr.fill()
        # position marker: just the circle
        if marker:
            if not has_route:
                px = (tx0 + tx1) / 2
            cr.set_source_rgba(ACCENT[0], ACCENT[1], ACCENT[2], 0.16)     # soft halo
            cr.arc(px, ty, 7.5, 0, 2 * math.pi)
            cr.fill()
            cr.arc(px, ty, 4.3, 0, 2 * math.pi)
            cr.set_source_rgba(1, 1, 1, 0.72)                               # white, semi-transparent core
            cr.fill_preserve()
            cr.set_source_rgba(ACCENT[0], ACCENT[1], ACCENT[2], 0.95)     # thin ring
            cr.set_line_width(1.3)
            cr.stroke()

    def draw_heading(self, cr, cx, cy, hdg):
        """North-up compass dial with an arrow pointing along the aircraft heading."""
        r = 10
        ring = (1, 1, 1, 0.14) if not self.warn_mode else (1, 1, 1, 0.35)
        cr.set_source_rgba(*ring)
        cr.set_line_width(1)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.stroke()
        tick = WARN_REMAP[FAINT] if self.warn_mode else FAINT
        cr.set_source_rgba(*tick)          # north tick
        cr.rectangle(cx - 0.75, cy - r - 2.5, 1.5, 3.5)
        cr.fill()
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(math.radians(hdg))
        cr.move_to(0, -8)
        cr.line_to(5.2, 6)
        cr.line_to(0, 3)
        cr.line_to(-5.2, 6)
        cr.close_path()
        cr.set_source_rgba(*WHITE)
        cr.fill()
        cr.restore()
