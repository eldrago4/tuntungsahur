"""Turns raw Connect API snapshots into display-ready flight info."""

import json
import math
import os
import re
import threading
import time

MS_TO_KT = 1.943844
MS_TO_FPM = 196.8504
NM = 1852.0

_DATA = os.path.join(os.path.dirname(__file__), "data", "airports.json")


def haversine_nm(lat1, lon1, lat2, lon2):
    r = 3440.065
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


class Airports:
    """~34k airports (OurAirports, public domain), loaded in the background so startup stays instant."""

    def __init__(self, path=_DATA, background=True):
        self.db, self.grid = {}, {}
        self.path = path
        if background:
            threading.Thread(target=self._load, daemon=True).start()
        else:
            self._load()

    def _load(self):
        try:
            with open(self.path) as f:
                db = json.load(f)
        except (OSError, ValueError):
            return
        grid = {}
        for icao, v in db.items():
            grid.setdefault((int(math.floor(v[0])), int(math.floor(v[1]))), []).append(icao)
        self.grid = grid
        self.db = db

    def get(self, icao):
        return self.db.get((icao or "").upper())

    def nearest(self, lat, lon, max_nm=6.0):
        best, bd = None, max_nm
        gy, gx = int(math.floor(lat)), int(math.floor(lon))
        db = self.db
        if not db:
            return None
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for icao in self.grid.get((gy + dy, gx + dx), ()):
                    v = db[icao]
                    d = haversine_nm(lat, lon, v[0], v[1])
                    if d < bd:
                        best, bd = icao, d
        return best


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def parse_flightplan(raw):
    """Pull an ordered list of (ident, lat, lon) out of full_info JSON, whatever its exact shape."""
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    pts = []

    def coords(d):
        lo = {k.lower(): v for k, v in d.items()}
        loc = lo.get("location")
        if isinstance(loc, dict):
            ll = {k.lower(): v for k, v in loc.items()}
            if _num(ll.get("latitude")) and _num(ll.get("longitude")):
                return ll["latitude"], ll["longitude"]
        if _num(lo.get("latitude")) and _num(lo.get("longitude")):
            return lo["latitude"], lo["longitude"]
        if _num(lo.get("lat")) and _num(lo.get("lon")):
            return lo["lat"], lo["lon"]
        return None

    def ident(d):
        for k in ("identifier", "ident", "name", "Identifier", "Name"):
            v = d.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        return ""

    def walk(node):
        if isinstance(node, dict):
            kids = next((v for k, v in node.items()
                         if k.lower() == "children" and isinstance(v, list) and v), None)
            if kids is not None:          # procedure (SID/STAR/approach): its children are the fixes
                walk(kids)
                return
            c = coords(node)
            if c and not (abs(c[0]) < 1e-6 and abs(c[1]) < 1e-6):
                pts.append((ident(node), float(c[0]), float(c[1])))
                return
            for v in node.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    def find_items(node, depth=0):
        if depth > 4:
            return None
        if isinstance(node, dict):
            for k, v in node.items():
                if k.lower() == "flightplanitems" and isinstance(v, list):
                    return v
            for v in node.values():
                r = find_items(v, depth + 1)
                if r is not None:
                    return r
        return None

    if isinstance(data, dict):
        lists = {k: v for k, v in data.items() if isinstance(v, (list, dict))}
        # IF 26.x: {"...": .., "detailedInfo": {"flightPlanItems": [...]}}
        pref = find_items(data)
        if pref is not None:
            walk(pref)
        else:
            # several parallel lists may describe the same route: keep the richest one
            best = []
            for v in lists.values():
                pts.clear()
                walk(v)
                if len(pts) > len(best):
                    best = list(pts)
            pts[:] = best
    else:
        walk(data)
    out = []
    for p in pts:
        if not out or (out[-1][1], out[-1][2]) != (p[1], p[2]):
            out.append(p)
    return out


def parse_coords(raw):
    """aircraft/0/flightplan/coordinates: pull (lat, lon) pairs out of whatever text format it uses."""
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw)
        return [(n, la, lo) for n, la, lo in parse_flightplan(json.dumps({"flightPlanItems": data}))] \
            if isinstance(data, list) and data and isinstance(data[0], dict) else \
            [("", float(p[0]), float(p[1])) for p in data if isinstance(p, (list, tuple)) and len(p) >= 2]
    except (ValueError, TypeError):
        pass
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", raw)]
    pts = []
    for i in range(0, len(nums) - 1, 2):
        la, lo = nums[i], nums[i + 1]
        if -90 <= la <= 90 and -180 <= lo <= 180 and not (la == 0 and lo == 0):
            pts.append(("", la, lo))
    return pts


def _along_route_remaining(pts, lat, lon):
    """Distance (nm) from the aircraft to the last fix, following the route from the nearest leg."""
    if len(pts) < 2:
        if pts:
            return haversine_nm(lat, lon, pts[0][1], pts[0][2]), 0
        return None, 0
    legs = [haversine_nm(pts[i][1], pts[i][2], pts[i + 1][1], pts[i + 1][2]) for i in range(len(pts) - 1)]
    # choose the leg whose "detour" (a->ac->b minus a->b) is smallest
    best_i, best_cost = 0, float("inf")
    for i, L in enumerate(legs):
        da = haversine_nm(pts[i][1], pts[i][2], lat, lon)
        db = haversine_nm(lat, lon, pts[i + 1][1], pts[i + 1][2])
        cost = da + db - L
        if cost < best_cost - 1e-6:
            best_i, best_cost = i, cost
    rem = haversine_nm(lat, lon, pts[best_i + 1][1], pts[best_i + 1][2]) + sum(legs[best_i + 1:])
    return rem, best_i + 1


class Flight:
    def __init__(self, airports):
        self.ap = airports
        self.reset()

    def reset(self):
        self.prev = None
        self.speed_factor = MS_TO_KT     # raw -> kt   (auto-calibrated)
        self.vs_factor = MS_TO_FPM       # raw -> fpm  (auto-calibrated)
        self._spd_votes = []
        self._vs_votes = []
        self.vs_smooth = 0.0
        self.spawn_origin = None
        self.was_airborne = False
        self.takeoff_time = None
        self.landed_time = None
        self.fpl_raw = None
        self.route = []
        self.route_total = None
        self.max_progress = 0.0
        self.aircraft_key = None
        self.gear_down_value = None

    # ---- unit calibration -------------------------------------------------
    def _calibrate(self, s, prev):
        dt = s["_t"] - prev["_t"]
        if dt < 0.15 or dt > 3:
            return
        # vertical speed: compare with altitude rate
        if _num(s.get("vs")) and _num(s.get("alt_msl")) and _num(prev.get("alt_msl")):
            fpm = (s["alt_msl"] - prev["alt_msl"]) / dt * 60
            if abs(fpm) > 600 and abs(s["vs"]) > 1e-3:
                r = fpm / s["vs"]
                if r > 0:
                    self._vs_votes.append(r)
                    self._vs_votes = self._vs_votes[-15:]
                    if len(self._vs_votes) >= 8:
                        med = sorted(self._vs_votes)[len(self._vs_votes) // 2]
                        self.vs_factor = 1.0 if med < 14 else MS_TO_FPM
        # ground speed: compare with position change
        if all(_num(s.get(k)) and _num(prev.get(k)) for k in ("lat", "lon")) and _num(s.get("gs")):
            kt = haversine_nm(prev["lat"], prev["lon"], s["lat"], s["lon"]) / dt * 3600
            if kt > 60 and s["gs"] > 1:
                r = kt / s["gs"]
                self._spd_votes.append(r)
                self._spd_votes = self._spd_votes[-15:]
                if len(self._spd_votes) >= 8:
                    med = sorted(self._spd_votes)[len(self._spd_votes) // 2]
                    self.speed_factor = 1.0 if med < 1.45 else MS_TO_KT

    # ---- main --------------------------------------------------------------
    def update(self, s):
        if s.get("_menu"):
            self.reset()   # next spawn is a new flight
            return {"menu": True, "app_state": s.get("app_state") or "", "user": s.get("user") or "",
                    "server": s.get("server") or "", "app_version": s.get("app_version") or ""}
        prev = self.prev
        key = (s.get("name"), s.get("livery"))
        if self.aircraft_key is not None and key != self.aircraft_key and all(key):
            self.reset()
            prev = None
        self.aircraft_key = key
        if prev:
            self._calibrate(s, prev)
        self.prev = s

        out = {}
        g = lambda k: s.get(k) if _num(s.get(k)) else None

        alt = g("alt_msl")
        agl = g("alt_agl")
        gs = g("gs")
        ias = g("ias")
        vs = g("vs")
        hdg = g("hdg")
        lat, lon = g("lat"), g("lon")

        out["alt"] = alt
        out["agl"] = agl
        out["gs"] = gs * self.speed_factor if gs is not None else None
        out["ias"] = ias * self.speed_factor if ias is not None else None
        out["mach"] = g("mach")
        if vs is not None:
            fpm = vs * self.vs_factor
            self.vs_smooth += (fpm - self.vs_smooth) * 0.35
            out["vs"] = fpm
        else:
            out["vs"] = None
        if hdg is not None:
            deg = math.degrees(hdg) if abs(hdg) <= 2 * math.pi + 0.01 else hdg
            out["hdg"] = deg % 360
        else:
            out["hdg"] = None

        # IF can report is_on_ground=False for an aircraft parked at a gate (seen on a real XCub),
        # so also call it "on the ground" when it's slow, level and within a few feet of the surface
        on_ground = bool(s.get("on_ground"))
        if not on_ground and agl is not None and agl < 40 and (out["gs"] or 0) < 35 \
                and abs(out["vs"] or 0) < 300:
            on_ground = True
        out["on_ground"] = on_ground

        # aircraft / livery
        name = s.get("name") or ""
        livery = s.get("livery") or ""
        out["aircraft"] = short_aircraft(name)
        out["livery"] = livery
        out["callsign"] = s.get("callsign") or ""
        out["user"] = s.get("user") or ""
        out["server"] = s.get("server") or ""

        # systems
        out["flaps"] = s.get("flaps") if isinstance(s.get("flaps"), int) else None
        out["gear"] = s.get("gear") if isinstance(s.get("gear"), (int, bool)) else None
        gear = out["gear"]
        if gear is not None and out["on_ground"]:
            self.gear_down_value = gear          # on the ground the gear is down, whatever the encoding
        if gear is None:
            out["gear_down"] = None
        elif self.gear_down_value is not None:
            out["gear_down"] = gear == self.gear_down_value
        else:
            out["gear_down"] = gear in (1, True)
        out["spoilers"] = s.get("spoilers") if isinstance(s.get("spoilers"), (int, bool)) else None
        out["ap"] = s.get("ap_on") if isinstance(s.get("ap_on"), bool) else None
        if s.get("overspeed") is True or s.get("overspeed2") is True:
            kind = "Overspeed"
        elif s.get("stall") is True or s.get("stall2") is True:
            kind = "Stall warning"
        elif s.get("master_warn") is True:
            kind = "Master warning"
        elif s.get("warn") is True:
            kind = "Aircraft warning"
        else:
            kind = ""
        out["warning"] = bool(kind)
        out["warning_kind"] = kind
        out["atc_wait"] = s.get("atc_wait") if isinstance(s.get("atc_wait"), bool) else None
        cn, cf = s.get("com_name"), s.get("com_freq")
        out["com_name"] = cn.strip() if isinstance(cn, str) else ""
        out["com_freq"] = cf if _num(cf) and 100 < cf < 140 else None
        out["ap_plus"] = s.get("can_save") if isinstance(s.get("can_save"), bool) else None
        out["paused"] = isinstance(s.get("app_state"), str) and "pause" in s["app_state"].lower()

        # route
        fpl_key = (s.get("fpl"), s.get("fp_coords"))
        if fpl_key != self.fpl_raw:
            self.fpl_raw = fpl_key
            self.route = parse_flightplan(s.get("fpl")) or parse_coords(s.get("fp_coords"))
            self.route_total = None
            self.max_progress = 0.0
            if len(self.route) >= 2:
                self.route_total = sum(
                    haversine_nm(self.route[i][1], self.route[i][2], self.route[i + 1][1], self.route[i + 1][2])
                    for i in range(len(self.route) - 1))

        if lat is not None and lon is not None and self.spawn_origin is None and out["on_ground"]:
            self.spawn_origin = self.ap.nearest(lat, lon)

        origin = dest = None
        if self.route:
            first, last = self.route[0], self.route[-1]
            origin = first[0] if self.ap.get(first[0]) else self.ap.nearest(first[1], first[2])
            dest = last[0] if self.ap.get(last[0]) else self.ap.nearest(last[1], last[2])
            if not dest and re.match(r"^[A-Z]{4}$", last[0] or ""):
                dest = last[0]
        icao = lambda x: x.strip().upper() if isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9]{3,4}", x.strip()) else None
        origin = icao(s.get("fp_origin")) or origin
        dest = icao(s.get("fp_dest")) or dest
        origin = origin or self.spawn_origin
        out["origin"] = origin
        out["dest"] = dest
        out["origin_name"] = (self.ap.get(origin) or [0, 0, "", ""])[3] if origin else ""
        out["dest_name"] = (self.ap.get(dest) or [0, 0, "", ""])[3] if dest else ""

        remaining = None
        next_fix = None
        if lat is not None and self.route:
            remaining, idx = _along_route_remaining(self.route, lat, lon)
            if idx < len(self.route):
                next_fix = self.route[idx][0]
        elif lat is not None and dest and self.ap.get(dest):
            d = self.ap.get(dest)
            remaining = haversine_nm(lat, lon, d[0], d[1])
        out["remaining_nm"] = remaining
        nf = s.get("fp_next")
        out["next_fix"] = nf.strip() if isinstance(nf, str) and nf.strip() else next_fix
        out["total_nm"] = self.route_total

        progress = None
        if remaining is not None and self.route_total:
            progress = max(0.0, min(1.0, 1 - remaining / self.route_total))
        if progress is not None:
            # don't let the plane jump backwards on route-matching jitter
            if progress < self.max_progress - 0.05:
                self.max_progress = progress
            self.max_progress = max(self.max_progress, progress)
            progress = self.max_progress
        out["progress"] = progress

        # timing
        now = s.get("_t", time.time())
        if not out["on_ground"] and (agl is None or agl > 50):
            if not self.was_airborne:
                self.takeoff_time = now
            self.was_airborne = True
            self.landed_time = None
        elif self.was_airborne and out["on_ground"] and self.landed_time is None:
            self.landed_time = now
        out["airborne_s"] = (now - self.takeoff_time) if self.takeoff_time and not self.landed_time else None
        gsk = out["gs"]
        out["ete_s"] = (remaining / gsk * 3600) if (remaining is not None and gsk and gsk > 50) else None

        out["phase"] = self._phase(out, progress)
        return out

    def _phase(self, o, progress):
        if o.get("paused"):
            return "PAUSED"
        gs = o["gs"] or 0
        vs = self.vs_smooth
        agl = o["agl"]
        if o["on_ground"]:
            if self.landed_time:
                return "ARRIVED" if gs < 30 else "ROLLOUT"
            if gs < 1.5:
                return "PARKED"
            if gs < 45:
                return "TAXI"
            return "TAKEOFF"
        rem = o.get("remaining_nm")
        near_dest = rem is not None and rem < 40
        if agl is not None and agl < 2500 and vs < -200 and (near_dest or o.get("gear_down")):
            return "FINAL" if agl < 1200 else "APPROACH"
        if vs > 400:
            return "CLIMB"
        if vs < -400:
            return "APPROACH" if near_dest and (agl or 99999) < 6000 else "DESCENT"
        return "CRUISE"


def short_aircraft(name):
    if not name:
        return ""
    table = [
        (r"A220-300", "A223"), (r"A318", "A318"), (r"A319", "A319"), (r"A320", "A320"), (r"A321", "A321"),
        (r"A330-200F", "A332F"), (r"A330-300", "A333"), (r"A330-900", "A339"), (r"A340-600", "A346"),
        (r"A350", "A359"), (r"A380", "A388"), (r"717", "B712"), (r"737-700", "B737"), (r"737-800", "B738"),
        (r"737-900", "B739"), (r"737.?8 ?MAX|737 MAX 8", "B38M"), (r"747-200", "B742"), (r"747-400", "B744"),
        (r"747-8", "B748"), (r"757", "B752"), (r"767", "B763"), (r"777-200LR", "B77L"),
        (r"777-200ER", "B772"), (r"777-300ER", "B77W"), (r"777F", "B77F"), (r"787-8", "B788"),
        (r"787-9", "B789"), (r"787-10", "B78X"), (r"Q400", "DH8D"), (r"CRJ-?200", "CRJ2"),
        (r"CRJ-?700", "CRJ7"), (r"CRJ-?900", "CRJ9"), (r"CRJ-?1000", "CRJX"), (r"E175", "E175"),
        (r"E190", "E190"), (r"MD-11F", "MD11F"), (r"MD-11", "MD11"), (r"DC-10F", "DC10F"), (r"DC-10", "DC10"),
        (r"Cessna 172|C172", "C172"), (r"Cessna 208|C208", "C208"), (r"TBM", "TBM9"), (r"SR22", "SR22"),
        (r"Challenger 350", "CL35"), (r"XCub", "XCUB"), (r"C-17", "C17"), (r"C-130J-30", "C30J"),
        (r"C-130", "C130"), (r"F-16", "F16"), (r"F-22", "F22"), (r"F-14", "F14"), (r"F/A-18|F-18", "F18"),
    ]
    for pat, code in table:
        if re.search(pat, name, re.I):
            return code
    return name[:10]
