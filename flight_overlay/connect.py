"""Infinite Flight Connect API v2 client.

Wire format (all little-endian):
  request  : int32 state_id, uint8 is_set(0/1) [, value if set]
  response : int32 state_id, int32 payload_len, payload
  manifest : request id -1 -> payload = int32 str_len + utf8 text,
             lines of "id,type,path".
  types    : 0 bool(1B) 1 int32 2 float32 3 float64 4 string(int32 len + utf8) 5 int64
Discovery: the device broadcasts JSON on UDP 15000 containing "Addresses".
"""

import ipaddress
import json
import os
import re
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

DISCOVERY_PORT = 15000
API_PORT = 10112

T_BOOL, T_INT, T_FLOAT, T_DOUBLE, T_STRING, T_LONG = 0, 1, 2, 3, 4, 5

# logical name -> candidate manifest paths (exact match first, then regex fallback)
FAST_STATES = {
    "alt_msl": ["aircraft/0/altitude_msl"],
    "alt_agl": ["aircraft/0/altitude_agl"],
    "gs": ["aircraft/0/groundspeed"],
    "ias": ["aircraft/0/indicated_airspeed"],
    "tas": ["aircraft/0/true_airspeed"],
    "vs": ["aircraft/0/vertical_speed"],
    "mach": ["aircraft/0/mach_speed", "aircraft/0/mach"],
    "hdg": ["aircraft/0/heading_magnetic", "aircraft/0/heading_true"],
    "lat": ["aircraft/0/latitude"],
    "lon": ["aircraft/0/longitude"],
    "on_ground": ["aircraft/0/is_on_ground"],
    "warn": ["aircraft/0/has_active_warnings"],
    # overspeed / stall are separate from has_active_warnings
    "overspeed": ["aircraft/0/is_over_speed_warning_on"],
    "overspeed2": ["aircraft/0/warning_overspeed"],
    "stall": ["aircraft/0/is_stall_warning_on"],
    "stall2": ["aircraft/0/warning_stalling"],
    "master_warn": ["aircraft/0/systems/reliability/master_warning"],
    "atc_wait": ["infiniteflight/atc/message_awaiting_reply"],
}
SLOW_STATES = {
    "name": ["aircraft/0/name"],
    "livery": ["aircraft/0/livery"],
    "callsign": ["aircraft/0/callsign", "infiniteflight/callsign"],
    "fpl": ["aircraft/0/flightplan/full_info"],
    "fp_origin": ["aircraft/0/flightplan/origin_airport"],
    "fp_dest": ["aircraft/0/flightplan/destination_waypoint_name"],
    "fp_next": ["aircraft/0/flightplan/next_waypoint_name"],
    "fp_coords": ["aircraft/0/flightplan/coordinates"],
    "flaps": ["aircraft/0/systems/flaps/state"],
    "flaps_count": [re.compile(r"^aircraft/0/systems/flaps/(stops|stop_count|count)$")],
    "gear": ["aircraft/0/systems/landing_gear/state",
             re.compile(r"^aircraft/0/systems/landing_gear/.*state$")],
    "spoilers": ["aircraft/0/systems/spoilers/state"],
    "ap_on": ["aircraft/0/systems/autopilot/on", "aircraft/0/systems/autopilot/enabled",
              "aircraft/0/systems/autopilot/master"],
    "app_state": ["infiniteflight/app_state"],
    "user": ["infiniteflight/current_user"],
    "server": ["infiniteflight/live/current_server/name"],
    "can_save": ["infiniteflight/flight_continuation/can_save_current_flight"],
    "com_name": ["aircraft/0/systems/comm_radios/com_1/name"],
    "com_freq": ["aircraft/0/systems/comm_radios/com_1/frequency"],
}
# available even on IF's main menu (aircraft/0/* only appears once you spawn)
MENU_STATES = {
    "app_state": ["infiniteflight/app_state"],
    "app_version": ["infiniteflight/app_version"],
    "user": ["infiniteflight/current_user"],
    "server": ["infiniteflight/live/current_server/name"],
}


def is_private_lan(ip):
    try:
        a = ipaddress.ip_address(str(ip).strip())
        return a.version == 4 and a.is_private and not a.is_loopback
    except ValueError:
        return False


def port_open(ip, port=API_PORT, timeout=0.35):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((ip, port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def scan_subnet(port=API_PORT, stop_event=None, timeout=0.35):
    """TCP-probe the PC's own private /24 for the Connect port. Works where UDP broadcast is
    filtered (many routers/mesh systems). IF only listens once you've spawned into a flight."""
    mine = [ip for ip in local_ipv4s() if is_private_lan(ip)]
    for me in mine:
        prefix = me.rsplit(".", 1)[0] + "."
        targets = [prefix + str(i) for i in range(1, 255) if prefix + str(i) != me]
        ex = ThreadPoolExecutor(max_workers=64)
        try:
            futs = {ex.submit(port_open, ip, port, timeout): ip for ip in targets}
            for f in as_completed(futs):
                if stop_event and stop_event.is_set():
                    return None
                if f.result():
                    return futs[f], port, ""
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
    return None


class ProtocolError(Exception):
    pass


def local_ipv4s():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return ips


def discover(timeout=3.0, stop_event=None):
    """Listen for Infinite Flight's UDP broadcast. Returns (host, port) or None."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    except (AttributeError, OSError):
        pass
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        sock.bind(("", DISCOVERY_PORT))
    except OSError:
        sock.close()
        return None
    sock.settimeout(0.5)
    deadline = time.time() + timeout
    mine = local_ipv4s()
    try:
        while time.time() < deadline and not (stop_event and stop_event.is_set()):
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            try:
                info = json.loads(data.decode("utf-8", "replace"))
            except ValueError:
                continue
            addrs = [a for a in info.get("Addresses", []) if re.match(r"^\d+\.\d+\.\d+\.\d+$", str(a))]
            # prefer an address on the same /24 as this PC, else the packet source
            host = addr[0]
            prefixes = {ip.rsplit(".", 1)[0] for ip in mine}
            for a in addrs:
                if a.rsplit(".", 1)[0] in prefixes:
                    host = a
                    break
            port = int(info.get("Port", API_PORT) or API_PORT)
            return host, port, info.get("DeviceName") or info.get("Name") or ""
    finally:
        sock.close()
    return None


class Connection:
    def __init__(self, host, port=API_PORT, timeout=3.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(timeout)
        self.buf = bytearray()
        self.manifest = {}   # path -> (id, type)
        self.types = {}      # id -> type

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _fill(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("Infinite Flight closed the connection")
            self.buf += chunk

    def _read_frame(self):
        # bytes are only consumed once a whole frame is buffered, so a timeout
        # never leaves the stream half-read
        self._fill(8)
        sid, length = struct.unpack_from("<ii", self.buf)
        if length < 0 or length > 16 * 1024 * 1024:
            raise ProtocolError("bad frame length %d" % length)
        self._fill(8 + length)
        payload = bytes(self.buf[8:8 + length])
        del self.buf[:8 + length]
        return sid, payload

    def load_manifest(self):
        self.manifest = {}
        self.types = {}
        self.sock.sendall(struct.pack("<iB", -1, 0))
        while True:
            sid, payload = self._read_frame()
            if sid == -1:
                break
        if len(payload) >= 4:
            n = struct.unpack_from("<i", payload)[0]
            text = payload[4:4 + n].decode("utf-8", "replace") if 0 <= n <= len(payload) - 4 \
                else payload.decode("utf-8", "replace")
        else:
            text = payload.decode("utf-8", "replace")
        for line in text.splitlines():
            parts = line.strip().split(",", 2)
            if len(parts) != 3:
                continue
            try:
                sid, typ = int(parts[0]), int(parts[1])
            except ValueError:
                continue
            self.manifest[parts[2]] = (sid, typ)
            self.types[sid] = typ
        return text

    def resolve(self, wanted):
        out = {}
        for key, cands in wanted.items():
            for c in cands:
                if isinstance(c, str):
                    if c in self.manifest and self.manifest[c][1] >= 0:
                        out[key] = self.manifest[c]
                        break
                else:
                    hit = sorted(p for p in self.manifest if c.match(p) and self.manifest[p][1] >= 0)
                    if hit:
                        out[key] = self.manifest[hit[0]]
                        break
        return out

    @staticmethod
    def _decode(typ, p):
        if typ == T_BOOL:
            return bool(p[0]) if p else None
        if typ == T_INT:
            return struct.unpack_from("<i", p)[0]
        if typ == T_FLOAT:
            return struct.unpack_from("<f", p)[0]
        if typ == T_DOUBLE:
            return struct.unpack_from("<d", p)[0]
        if typ == T_LONG:
            return struct.unpack_from("<q", p)[0]
        if typ == T_STRING:
            if len(p) >= 4:
                n = struct.unpack_from("<i", p)[0]
                if 0 <= n <= len(p) - 4:
                    return p[4:4 + n].decode("utf-8", "replace")
            return p.decode("utf-8", "replace")
        return None

    def get_many(self, resolved):
        """Pipelined batch read: send all requests, then collect replies by id."""
        if not resolved:
            return {}
        by_id = {}
        req = bytearray()
        for key, (sid, typ) in resolved.items():
            by_id.setdefault(sid, []).append(key)
            req += struct.pack("<iB", sid, 0)
        self.sock.sendall(req)
        out = {}
        pending = set(by_id)
        while pending:
            try:
                sid, payload = self._read_frame()
            except socket.timeout:
                if not out:
                    raise
                # some states never answer: stop asking for them
                for sid in pending:
                    for key in by_id[sid]:
                        resolved.pop(key, None)
                break
            if sid in pending:
                pending.discard(sid)
                try:
                    val = self._decode(self.types.get(sid), payload)
                except struct.error:
                    val = None
                for key in by_id[sid]:
                    out[key] = val
        return out


class Client(threading.Thread):
    """Background thread: discover, connect, poll, hand snapshots to on_update."""

    FAST_HZ = 5.0
    SLOW_EVERY = 3.0
    MANIFEST_EVERY = 20.0

    def __init__(self, on_update, on_status, host=None, manifest_dump=None, last_host=None, on_found=None):
        super().__init__(daemon=True)
        self.last_host = last_host if last_host and is_private_lan(last_host) else None
        self.on_found = on_found
        self.on_update = on_update
        self.on_status = on_status
        self.manual_host = host
        self.manifest_dump = manifest_dump
        self.stop_event = threading.Event()
        self.conn = None
        self.relaxed = False      # bar hidden: listen for IF's broadcast, sweep the LAN less often
        self.last_sweep = 0.0

    def stop(self):
        self.stop_event.set()
        if self.conn:
            self.conn.close()

    def set_host(self, host):
        self.manual_host = host or None
        if self.conn:
            self.conn.close()

    def run(self):
        while not self.stop_event.is_set():
            target = None
            if self.manual_host:
                h, _, p = self.manual_host.partition(":")
                target = (h, int(p) if p else API_PORT, "")
                self.on_status("connecting", h)
            else:
                self.on_status("searching", "")
                target = self.find()
                if not target:
                    self.stop_event.wait(0.2 if self.relaxed else 1.0)
                    continue
                self.on_status("connecting", target[2] or target[0])
            try:
                self.session(target)
            except (OSError, ConnectionError, ProtocolError, struct.error) as e:
                self.on_status("lost", str(e))
            finally:
                if self.conn:
                    self.conn.close()
                    self.conn = None
            self.stop_event.wait(1.5)

    def _load(self, conn):
        text = conn.load_manifest()
        if self.manifest_dump and text != getattr(self, "_dumped", None):
            self._dumped = text
            try:
                os.makedirs(os.path.dirname(self.manifest_dump), exist_ok=True)
                with open(self.manifest_dump, "w") as f:
                    f.write(text)
            except OSError:
                pass
        return conn.resolve(FAST_STATES), conn.resolve(SLOW_STATES), conn.resolve(MENU_STATES)

    def find(self):
        # 1) the phone we used last time  2) IF's UDP broadcast  3) TCP sweep of the local /24
        if self.last_host and port_open(self.last_host, API_PORT, 0.6):
            return self.last_host, API_PORT, ""
        found = discover(timeout=3.0, stop_event=self.stop_event)
        if found or self.stop_event.is_set():
            return found
        if self.relaxed and time.monotonic() - self.last_sweep < 20:
            return None
        self.last_sweep = time.monotonic()
        return scan_subnet(stop_event=self.stop_event)

    def session(self, target):
        host, port, devname = target
        self.conn = conn = Connection(host, port)
        if not self.manual_host and host != self.last_host:
            self.last_host = host
            if self.on_found:
                self.on_found(host)
        fast, slow, menu = self._load(conn)
        self.on_status("connected", devname or host)
        snap = {}
        next_slow = 0.0
        next_manifest = time.monotonic() + self.MANIFEST_EVERY
        period = 1.0 / self.FAST_HZ
        while not self.stop_event.is_set():
            t0 = time.monotonic()
            if t0 >= next_manifest:
                # state ids are per aircraft: re-read the manifest so a new spawn keeps working
                fast, slow, menu = self._load(conn)
                snap = {}
                next_slow = 0.0
                next_manifest = t0 + (self.MANIFEST_EVERY if fast else 2.0)
            if not fast:
                # main menu / not spawned: report who's signed in and wait for a flight
                m = conn.get_many(menu)
                m["_menu"] = True
                m["_t"] = time.time()
                self.on_update(m)
                next_manifest = min(next_manifest, t0 + 2.0)
                self.stop_event.wait(2.0)
                continue
            snap.update(conn.get_many(fast))
            if t0 >= next_slow:
                snap.update(conn.get_many(slow))
                next_slow = t0 + self.SLOW_EVERY
            snap["_t"] = time.time()
            self.on_update(dict(snap))
            dt = time.monotonic() - t0
            self.stop_event.wait(max(0.0, period - dt))
