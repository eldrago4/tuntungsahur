"""Render docs/screenshot.png and docs/states.png offscreen (no IF needed)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
import cairo  # noqa: E402

from flight_overlay import ui  # noqa: E402

DOCS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs")


class Dummy:
    def start(self):
        pass

    def stop(self):
        pass


w = ui.Overlay(lambda *a: Dummy(), background=True)
w.cfg["notify"] = False
w.on_status("connected", "demo")
base = dict(phase="CRUISE", alt=37000, vs=0, gs=485, ias=279, hdg=27, mach=0.85, agl=36900, on_ground=False,
            aircraft="B789", livery="Air India", server="Expert", origin="VABB", dest="VIDP",
            origin_name="Mumbai", dest_name="New Delhi", total_nm=616, ap=True, ap_plus=True, gear_down=False,
            flaps=0, spoilers=0, atc_wait=False, com_name="Mumbai Control", com_freq=127.9, warning=False)


def frame(p, phase, nf, **kw):
    info = dict(base, phase=phase, progress=p, remaining_nm=616 * (1 - p), next_fix=nf,
                ete_s=616 * (1 - p) / 485 * 3600 if p < 1 else None)
    info.update(kw)
    w.info_sig = None
    w.on_info(info)
    w.t_prog.v = p
    w.t_warn.v = 1.0 if info.get("warning") else 0.0
    w.static = None
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, ui.W, ui.H)
    w.compose(cairo.Context(s), 1)
    return s


def sheet(rows, path, scale=2, pad=14):
    img = cairo.ImageSurface(cairo.FORMAT_ARGB32, (ui.W + 2 * pad) * scale,
                             (len(rows) * (ui.H + pad) + pad) * scale)
    c = cairo.Context(img)
    c.scale(scale, scale)
    g = cairo.LinearGradient(0, 0, ui.W, len(rows) * ui.H)
    g.add_color_stop_rgb(0, 0.27, 0.36, 0.48)
    g.add_color_stop_rgb(1, 0.42, 0.33, 0.45)
    c.set_source(g)
    c.paint()
    for k, s in enumerate(rows):
        c.set_source_surface(s, pad, pad + k * (ui.H + pad))
        c.paint()
    img.write_to_png(path)
    print("wrote", path)


ground = dict(on_ground=True, gs=16, ias=16, alt=40, agl=0, mach=None, gear_down=True, flaps=1, ap=False,
              ap_plus=False, com_name="Mumbai Ground", com_freq=121.7)
sheet([frame(0.47, "CRUISE", "BUBIT", atc_wait=True)], os.path.join(DOCS, "screenshot.png"))
sheet([frame(0.0, "TAXI", "AKTIV", **ground),
       frame(0.18, "CLIMB", "AKTIV", alt=15850, vs=2600, mach=0.73, ias=357, gs=470),
       frame(0.47, "CRUISE", "BUBIT", atc_wait=True),
       frame(0.81, "DESCENT", "BUTOP", alt=28000, vs=-2200, warning=True),
       frame(1.0, "ARRIVED", None, on_ground=True, gs=0, ias=0, alt=777, agl=0, mach=None, gear_down=True,
             ap=False, ap_plus=False, com_name="Delhi Ground", com_freq=121.75)],
      os.path.join(DOCS, "states.png"))
w.client.stop()
