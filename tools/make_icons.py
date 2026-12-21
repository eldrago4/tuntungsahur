"""Draw the app icon (SVG + PNG sizes + tray PNG). Run: python3 tools/make_icons.py"""
import math
import os
import sys

import cairo

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "flight_overlay", "data")
BG, ACC, WHITE = (0x15 / 255, 0x1a / 255, 0x22 / 255), (0.36, 0.78, 0.98), (0.96, 0.97, 0.99)

SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs><linearGradient id="g" x1="22" x2="72" y1="0" y2="0" gradientUnits="userSpaceOnUse">
    <stop offset="0" stop-color="#5cc7fa" stop-opacity=".35"/><stop offset="1" stop-color="#5cc7fa"/></linearGradient></defs>
  <rect x="8" y="8" width="112" height="112" rx="28" fill="#151a22"/>
  <rect x="9" y="9" width="110" height="110" rx="27" fill="none" stroke="#fff" stroke-opacity=".12" stroke-width="2"/>
  <line x1="86" y1="64" x2="106" y2="64" stroke="#fff" stroke-opacity=".22" stroke-width="3" stroke-linecap="round"/>
  <line x1="22" y1="64" x2="68" y2="64" stroke="url(#g)" stroke-width="7" stroke-linecap="round" stroke-dasharray="7 8"/>
  <circle cx="78" cy="64" r="15" fill="#5cc7fa" fill-opacity=".18"/>
  <circle cx="78" cy="64" r="9" fill="#f4f7fb" fill-opacity=".85" stroke="#5cc7fa" stroke-width="3"/>
</svg>
"""


def rrect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def icon(size):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(s)
    cr.scale(size / 128, size / 128)
    rrect(cr, 8, 8, 112, 112, 28)
    cr.set_source_rgb(*BG)
    cr.fill()
    rrect(cr, 9, 9, 110, 110, 27)
    cr.set_source_rgba(1, 1, 1, 0.12)
    cr.set_line_width(2)
    cr.stroke()
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgba(1, 1, 1, 0.22)
    cr.set_line_width(3)
    cr.move_to(86, 64)
    cr.line_to(106, 64)
    cr.stroke()
    g = cairo.LinearGradient(22, 0, 72, 0)
    g.add_color_stop_rgba(0, *ACC, 0.35)
    g.add_color_stop_rgba(1, *ACC, 1)
    cr.set_source(g)
    cr.set_line_width(7)
    if size >= 48:
        cr.set_dash([7, 8])
    cr.move_to(22, 64)
    cr.line_to(68, 64)
    cr.stroke()
    cr.set_dash([])
    cr.arc(78, 64, 15, 0, 2 * math.pi)
    cr.set_source_rgba(*ACC, 0.18)
    cr.fill()
    cr.arc(78, 64, 9, 0, 2 * math.pi)
    cr.set_source_rgba(*WHITE, 0.85)
    cr.fill_preserve()
    cr.set_source_rgb(*ACC)
    cr.set_line_width(3)
    cr.stroke()
    return s


def tray(size=32):
    """Tray: no background, just the track and marker, readable on dark and light panels."""
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(s)
    cr.scale(size / 32, size / 32)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgb(*ACC)
    cr.set_line_width(4)
    cr.move_to(3, 16)
    cr.line_to(14, 16)
    cr.stroke()
    cr.set_source_rgba(*ACC, 0.55)
    cr.set_line_width(2.4)
    cr.move_to(26, 16)
    cr.line_to(29, 16)
    cr.stroke()
    cr.arc(20, 16, 5.2, 0, 2 * math.pi)
    cr.set_source_rgb(*WHITE)
    cr.fill_preserve()
    cr.set_source_rgb(*ACC)
    cr.set_line_width(2.4)
    cr.stroke()
    return s


def main():
    d = os.path.join(OUT, "icons")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(OUT, "icon.svg"), "w") as f:
        f.write(SVG)
    for n in (16, 24, 32, 48, 64, 128, 256, 512):
        icon(n).write_to_png(os.path.join(d, "icon-%d.png" % n))
    tray(32).write_to_png(os.path.join(d, "tray.png"))
    print("icons written to", d, file=sys.stderr)


if __name__ == "__main__":
    main()
