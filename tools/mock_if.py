#!/usr/bin/env python3
"""Fake Infinite Flight device speaking Connect API v2, for testing the overlay without a phone.

Simulates VABB -> VIDP: parked, taxi, takeoff, climb, cruise, descent, approach, landing.
  --timescale N   sim seconds per real second (default 25)
  --kt            report speeds in knots / fpm instead of m/s (to test unit auto-detection)
"""
import argparse
import json
import math
import socket
import struct
import threading
import time

ROUTE = [("VABB", 19.0887, 72.8679), ("AKTIV", 19.95, 73.10), ("GUDUM", 21.40, 73.62),
         ("BUBIT", 23.20, 74.60), ("IGOLU", 25.30, 75.70), ("BUTOP", 27.20, 76.55),
         ("VIDP", 28.5665, 77.1031)]

STATES = [
    ("aircraft/0/altitude_msl", 2), ("aircraft/0/altitude_agl", 2), ("aircraft/0/groundspeed", 2),
    ("aircraft/0/indicated_airspeed", 2), ("aircraft/0/true_airspeed", 2), ("aircraft/0/vertical_speed", 2),
    ("aircraft/0/mach_speed", 2), ("aircraft/0/heading_magnetic", 2), ("aircraft/0/heading_true", 2),
    ("aircraft/0/latitude", 3), ("aircraft/0/longitude", 3), ("aircraft/0/is_on_ground", 0),
    ("aircraft/0/name", 4), ("aircraft/0/livery", 4), ("aircraft/0/flightplan/full_info", 4),
    ("aircraft/0/systems/flaps/state", 1), ("aircraft/0/systems/landing_gear/state", 1),
    ("aircraft/0/systems/spoilers/state", 1), ("aircraft/0/systems/autopilot/on", 0),
    ("infiniteflight/app_state", 4), ("aircraft/0/systems/engines/0/n1", 2),
    ("aircraft/0/has_active_warnings", 0), ("infiniteflight/atc/message_awaiting_reply", 0),
    ("aircraft/0/systems/comm_radios/com_1/name", 4), ("aircraft/0/systems/comm_radios/com_1/frequency", 2), ("infiniteflight/flight_continuation/can_save_current_flight", 0),
    ("aircraft/0/is_over_speed_warning_on", 0),
]
OVERSPEED = False
COMMANDS = ["commands/FlapsDown", "commands/FlapsUp", "commands/LandingGear", "commands/Autopilot.Toggle"]


def hav_nm(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 2 * 3440.065 * math.asin(math.sqrt(x))


def bearing(a, b, c, d):
    p1, p2, dl = math.radians(a), math.radians(c), math.radians(d - b)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.atan2(y, x) % (2 * math.pi)


class Sim:
    def __init__(self, timescale):
        self.ts = timescale
        self.lock = threading.Lock()
        self.legs = [hav_nm(ROUTE[i][1], ROUTE[i][2], ROUTE[i + 1][1], ROUTE[i + 1][2]) for i in range(len(ROUTE) - 1)]
        self.total = sum(self.legs)
        self.t = 0.0
        self.dist = 0.0
        self.alt = 37.0      # VABB elevation ft
        self.gs = 0.0        # kt
        self.vs = 0.0        # fpm
        self.phase = "parked"
        self.ph_t = 0.0
        self.flaps, self.gear, self.spoilers, self.ap = 1, 1, 0, False
        self.last = time.monotonic()

    def pos(self):
        d = min(self.dist, self.total)
        for i, L in enumerate(self.legs):
            if d <= L or i == len(self.legs) - 1:
                f = 0 if L == 0 else d / L
                a, b = ROUTE[i], ROUTE[i + 1]
                return a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f, bearing(a[1], a[2], b[1], b[2])
            d -= L

    def step(self):
        now = time.monotonic()
        dt = (now - self.last) * self.ts
        self.last = now
        with self.lock:
            self.t += dt
            self.ph_t += dt
            rem = self.total - self.dist
            p = self.phase

            def go(n):
                self.phase, self.ph_t = n, 0.0
            if p == "parked" and self.ph_t > 40:
                go("taxi")
            elif p == "taxi":
                self.gs = 16
                if self.ph_t > 120:
                    go("roll")
            elif p == "roll":
                self.gs = min(165, self.gs + 4 * dt)
                if self.gs >= 160:
                    go("climb"); self.gear = 1
            elif p == "climb":
                self.vs = 2600 if self.alt < 25000 else 1500
                self.gs = min(470, self.gs + 1.2 * dt)
                if self.alt > 1500:
                    self.gear = 0
                if self.alt > 3000:
                    self.flaps = 0; self.ap = True
                if self.alt >= 37000:
                    self.alt = 37000; self.vs = 0; go("cruise")
            elif p == "cruise":
                self.vs = 0; self.gs = 485
                if rem < 115:
                    go("descent")
            elif p == "descent":
                self.vs = -2200; self.gs = max(250, self.gs - 0.6 * dt)
                if self.alt < 4000:
                    go("approach")
            elif p == "approach":
                self.vs = -750 if self.alt > 800 else -650
                self.gs = max(140, self.gs - 0.8 * dt)
                self.flaps = 3 if self.alt < 3000 else 2
                if self.alt < 2500:
                    self.gear = 1; self.ap = False
                if self.alt <= 700 or rem <= 0.3:
                    self.alt = 700; self.vs = 0; go("rollout"); self.spoilers = 2
            elif p == "rollout":
                self.gs = max(15, self.gs - 3 * dt)
                if self.gs <= 15:
                    self.spoilers = 0; self.flaps = 0; go("taxi_in")
            elif p == "taxi_in":
                self.gs = 14
                if self.ph_t > 90:
                    self.gs = 0; go("done")
            self.alt = max(37 if self.phase in ("parked", "taxi", "roll") else 700 if self.phase in ("rollout", "taxi_in", "done") else 0,
                           self.alt + self.vs / 60 * dt)
            if self.phase not in ("parked", "done"):
                self.dist = min(self.total, self.dist + self.gs / 3600 * dt)

    def values(self, kt_units):
        with self.lock:
            lat, lon, brg = self.pos()
            ground = self.phase in ("parked", "taxi", "roll", "rollout", "taxi_in", "done")
            elev = 37 if self.dist < self.total / 2 else 700
            tas = self.gs
            ias = tas / (1 + self.alt / 1000 * 0.02)
            spd = (lambda k: k) if kt_units else (lambda k: k / 1.943844)
            vs = self.vs if kt_units else self.vs / 196.8504
            fp = {
                "bearing": 0, "desiredTrack": 0,
                "distanceToDestination": (self.total - self.dist) * 1852, "distanceToNext": 0,
                "flightPlanItems": [{"identifier": n, "name": n, "type": 0, "children": None,
                                     "location": {"Latitude": a, "Longitude": b, "AltitudeLight": 0}}
                                    for n, a, b in ROUTE],
                "nextWaypointIndex": 1,
                "waypoints": [n for n, _a, _b in ROUTE],
            }
            return {
                "aircraft/0/altitude_msl": self.alt, "aircraft/0/altitude_agl": max(0.0, self.alt - elev),
                "aircraft/0/groundspeed": spd(self.gs), "aircraft/0/indicated_airspeed": spd(ias),
                "aircraft/0/true_airspeed": spd(tas), "aircraft/0/vertical_speed": vs,
                "aircraft/0/mach_speed": tas / 573.0 if self.alt > 20000 else tas / 640.0,
                "aircraft/0/heading_magnetic": brg, "aircraft/0/heading_true": brg,
                "aircraft/0/latitude": lat, "aircraft/0/longitude": lon, "aircraft/0/is_on_ground": ground,
                "aircraft/0/name": "Boeing 787-9", "aircraft/0/livery": "Air India - 2023",
                "aircraft/0/flightplan/full_info": json.dumps(fp),
                "aircraft/0/systems/flaps/state": self.flaps, "aircraft/0/systems/landing_gear/state": self.gear,
                "aircraft/0/systems/spoilers/state": self.spoilers, "aircraft/0/systems/autopilot/on": self.ap,
                "infiniteflight/app_state": "Playing", "aircraft/0/systems/engines/0/n1": 0.86,
                "aircraft/0/has_active_warnings": self.phase == "descent" and self.alt > 25000 and not OVERSPEED,
                # IF reports overspeed on its own state, not through has_active_warnings
                "aircraft/0/is_over_speed_warning_on": OVERSPEED,
                "infiniteflight/atc/message_awaiting_reply": int(self.t / 60) % 3 == 0,
                "aircraft/0/systems/comm_radios/com_1/name": {"parked": "VABB Ground", "taxi": "VABB Ground",
                    "roll": "VABB Tower", "approach": "VIDP Tower", "rollout": "VIDP Ground", "taxi_in": "VIDP Ground",
                    "done": "VIDP Ground"}.get(self.phase, "Mumbai Center"),
                "aircraft/0/systems/comm_radios/com_1/frequency": 121.7 if self.phase in ("parked", "taxi") else 127.9,
                "infiniteflight/flight_continuation/can_save_current_flight": self.phase in ("climb", "cruise", "descent"),
            }


def enc(typ, v):
    if typ == 0:
        return struct.pack("<B", 1 if v else 0)
    if typ == 1:
        return struct.pack("<i", int(v))
    if typ == 2:
        return struct.pack("<f", float(v))
    if typ == 3:
        return struct.pack("<d", float(v))
    if typ == 4:
        b = str(v).encode()
        return struct.pack("<i", len(b)) + b
    if typ == 5:
        return struct.pack("<q", int(v))
    return b""


def serve_client(conn, sim, args):
    ids = {i + 100: (p, t) for i, (p, t) in enumerate(STATES)}
    for j, c in enumerate(COMMANDS):
        ids[1048600 + j] = (c, -1)
    ids[324] = ("infiniteflight/app_version", 4)
    ids[329] = ("infiniteflight/current_user", 4)
    ids[337] = ("infiniteflight/live/current_server/name", 4)

    def manifest():
        menu = time.monotonic() - args.t_start < args.menu_secs
        return "\n".join("%d,%d,%s" % (i, t, p) for i, (p, t) in ids.items()
                         if not (menu and p.startswith("aircraft/")))
    buf = b""
    try:
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                return
            buf += chunk
            out = b""
            while len(buf) >= 5:
                sid, flag = struct.unpack_from("<iB", buf)
                if flag:
                    t = ids.get(sid, (None, 1))[1]
                    size = {0: 1, 1: 4, 2: 4, 3: 8, 5: 8}.get(t)
                    if t == 4:
                        if len(buf) < 9:
                            break
                        size = 4 + struct.unpack_from("<i", buf, 5)[0]
                    if len(buf) < 5 + (size or 0):
                        break
                    buf = buf[5 + (size or 0):]
                    continue
                buf = buf[5:]
                if sid == -1:
                    payload = enc(4, manifest())
                    out += struct.pack("<ii", -1, len(payload)) + payload
                elif sid in ids and ids[sid][1] >= 0:
                    path, t = ids[sid]
                    vals = sim.values(args.kt)
                    menu = time.monotonic() - args.t_start < args.menu_secs
                    vals.update({"infiniteflight/app_version": "26.6.0.21239", "infiniteflight/current_user": "pilot",
                                 "infiniteflight/live/current_server/name": "Expert Server",
                                 "infiniteflight/app_state": "MainMenu" if menu else "Playing"})
                    payload = enc(t, vals[path])
                    out += struct.pack("<ii", sid, len(payload)) + payload
            if out:
                conn.sendall(out)
    except OSError:
        pass
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timescale", type=float, default=25)
    ap.add_argument("--kt", action="store_true")
    ap.add_argument("--no-broadcast", action="store_true")
    ap.add_argument("--port", type=int, default=10112)
    ap.add_argument("--climb", action="store_true", help="start airborne, climbing through 2,000 ft")
    ap.add_argument("--overspeed", action="store_true", help="report an overspeed warning the whole time")
    ap.add_argument("--menu-secs", type=float, default=0, help="stay on the main menu (no aircraft states) first")
    args = ap.parse_args()
    global OVERSPEED
    OVERSPEED = args.overspeed
    sim = Sim(args.timescale)
    if args.climb:
        sim.phase, sim.alt, sim.gs, sim.vs = "climb", 2000.0, 170.0, 2600.0
    args.t_start = time.monotonic()

    def ticker():
        while True:
            if time.monotonic() - args.t_start < args.menu_secs:
                sim.last = time.monotonic()
            else:
                sim.step()
            time.sleep(0.05)
    threading.Thread(target=ticker, daemon=True).start()

    def bcast():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.connect(("10.255.255.255", 1))
            me = probe.getsockname()[0]
        except OSError:
            me = "127.0.0.1"
        msg = json.dumps({"State": "Playing", "Port": args.port, "DeviceID": "mock", "Aircraft": "Boeing 787-9",
                          "Version": "24.x", "DeviceName": "Mock iPhone", "Addresses": ["fe80::1", me]}).encode()
        while True:
            for dst in (("255.255.255.255", 15000), ("127.0.0.1", 15000)):
                try:
                    s.sendto(msg, dst)
                except OSError:
                    pass
            time.sleep(1)
    if not args.no_broadcast:
        threading.Thread(target=bcast, daemon=True).start()

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", args.port))
    srv.listen(4)
    print("mock IF on :%d  route %.0f nm  timescale %gx" % (args.port, sim.total, args.timescale), flush=True)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=serve_client, args=(c, sim, args), daemon=True).start()


if __name__ == "__main__":
    main()
