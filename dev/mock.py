#!/usr/bin/env python3
"""Local stand-in for the MultiAce Pro web service, for work on the page.

Serves multiace/web/frontend with a simulated printer. Nothing here talks to a
printer: every command is accepted and dropped. Python standard library only.

    python3 dev/mock.py [port]            then open http://127.0.0.1:8765/

The scene is chosen in the page address and kept in a cookie, so two browsers
can look at two scenes at the same time:

    ?n=1..4          number of ACE units (default MOCK_UNITS or 1)
    ?gen1=3,4        these units are Gen 1 ACE Pro
    ?offline=2       these units are offline
    ?dry=1           these units are drying
    ?old=1,2         these units run the original ACE 2 Pro firmware
    ?new=1           these units run a newer firmware than the target
    ?place=1         unit names are set (long ones, to test the layout)
    ?print=1         a print is running;  ?print=paused  it is paused
    ?mode=head       multi (default), head or normal
    ?fail=2          the firmware update of this unit fails
    ?chained=3       this unit is on a daisy chain (not supported, with a reason)
    ?fw=running      the firmware update is running;  done, error  finished
    ?noapi=1         the firmware service is missing (older backend)
    ?noimg=1         the product pictures are missing
    ?idle=1          all toolheads are fed by the first unit
    ?head=2          this toolhead is active (0 to 3); none  an older server that does not report it
    ?load=3          this toolhead is loading
    ?empty=1         this toolhead is unloaded; all  every toolhead

Environment: MOCK_UNITS, MOCK_IMG (folder with the product pictures, used
before frontend/img), MOCK_STEP (seconds per firmware step, default 1.5).
"""
import base64
import copy
import hashlib
import json
import mimetypes
import os
import re
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "multiace", "web", "frontend")
I18N = os.path.join(ROOT, "multiace", "i18n")
CONFIG = os.path.join(ROOT, "multiace", "config", "extended", "ace.cfg")
IMG = os.path.expanduser(os.environ.get("MOCK_IMG", ""))
STEP = float(os.environ.get("MOCK_STEP", "1.5"))
TARGET, STOCK = "1.1.60O", "1.1.31"

SPOOLS = [
    [("PLA", "Bambu Lab", "Basic", "#d4af37", "rfid"), ("PETG", "Overture", "Basic", "#7a4a1e", "override"),
     ("PLA", "Bambu Lab", "Glow", "#22a03c", "rfid"), ("PLA", "Bambu Lab", "Matte", "#26292c", "rfid")],
    [("PLA", "Generic", "Basic", "#f4f4f0", "override"), ("ABS", "Generic", "Basic", "#1b1b1b", "override"),
     ("PETG-CF", "Bambu Lab", "Carbon Fiber", "#c0392b", "rfid"), None],
    [("PLA", "Anycubic", "Silk", "#2d6cdf", "rfid"), None, ("TPU", "Overture", "95A High Flow", "#e67e22", "override"),
     ("ASA", "Generic", "Basic", "#8e9396", "override")],
    [("PLA", "Bambu Lab", "Silk+", "#b06fd1", "rfid"), ("PLA", "Overture", "Rock PLA", "#8b8f93", "override"),
     ("PETG", "Generic", "Translucent", "#7fd1d8", "override"), ("PA6-CF", "Bambu Lab", "Carbon Fiber", "#3b3f42", "rfid")],
]
NAMES = ["Workshop", "Engineering materials", "Colours for the display case", "Spare"]


def ids(text):
    """'1,3' -> {0, 2}"""
    return {int(x) - 1 for x in re.findall(r"\d+", text or "")}


class Scene:
    """One simulated printer."""

    def __init__(self, q):
        self.q = q
        self.n = max(1, min(4, int(q.get("n") or os.environ.get("MOCK_UNITS", "1"))))
        self.gen1, self.offline = ids(q.get("gen1")), ids(q.get("offline"))
        self.dry, self.fail, self.chained = ids(q.get("dry")), ids(q.get("fail")), ids(q.get("chained"))
        self.fw = {}
        for i in range(self.n):
            self.fw[i] = ("V1.3.863" if i in self.gen1 else "V1.1.64O" if i in ids(q.get("new"))
                          else "V" + STOCK if i in ids(q.get("old")) else "V" + TARGET)
        self.lock = threading.Lock()
        self.start = time.time()
        self.job = {"state": "idle", "ace": None, "index": 0, "total": 0, "pct": None, "msg": "", "results": []}
        preset = q.get("fw")
        if preset:
            units = [i for i in range(self.n) if i not in self.gen1 and i not in self.offline]
            done = [{"ace": i, "ok": True, "from": STOCK, "to": TARGET, "msg": "Updated."} for i in units[:-1]]
            last = units[-1]
            if preset == "running":
                self.job.update(state="flashing", ace=last, index=len(units), total=len(units), pct=42,
                                msg="Writing the firmware.", results=done)
            elif preset == "done":
                self.job.update(state="done", total=len(units), index=len(units), pct=100, msg="All selected units are up to date.",
                                results=done + [{"ace": last, "ok": True, "from": STOCK, "to": TARGET, "msg": "Updated."}])
            else:
                self.job.update(state="error", ace=last, total=len(units), index=len(units), msg="The unit did not answer in time.",
                                results=done + [{"ace": last, "ok": False, "from": STOCK, "to": None, "msg": "The unit did not answer in time."}])

    @property
    def printer(self):
        p = self.q.get("print")
        return "printing" if p == "1" else p if p in ("paused", "error") else "standby"

    def flashing(self):
        return self.job["state"] in ("preparing", "flashing", "waiting")

    # ---- /api/state ----
    def unit(self, i):
        g1, off, dry = i in self.gen1, i in self.offline, i in self.dry
        slots = []
        for s, sp in enumerate(SPOOLS[i]):
            m, b, sub, col, src = sp or ("", "", "", "", "")
            slots.append({"idx": s, "state": "ready" if sp else "empty", "raw": 1 if sp else 0, "status": "unknown",
                          "rfid": 2 if src == "rfid" else 0, "material": m, "brand": b, "sku": "", "subtype": sub, "color": col,
                          "color_rgb": None, "uid": "", "tag_format": "", "ident_src": "", "rfid_data": None, "source": src})
        dryer = {"status": "drying" if dry else "stop", "target_temp": 50 if dry else 0, "duration": 240 if dry else 0,
                 "remain_time": 131 if dry else 0}
        return {"idx": i, "connected": not off, "connect_error": "no answer on the USB port" if off else "",
                "protocol": "v1" if g1 else "v2", "kind": "v1" if g1 else "v2", "caps": None, "unit_place": i,
                "unit_name": NAMES[i] if self.q.get("place") else "", "unit_key": f"unit-{i + 1}", "unit_present": not off,
                "unit_removed": False, "presence_sensor": True, "flash_engine": "iap_v1" if g1 else "ota_v2", "has_dryer": True,
                "has_decoder": not g1, "has_humidity": not g1, "model": "Anycubic Color Engine Pro" if g1 else "ACE 2 Pro",
                "firmware": self.fw[i], "open_fw": self.fw[i].endswith("O"), "tag_read": self.fw[i].endswith("O"), "community_fw": "",
                "status": "drying" if dry else "ready", "temp": 48 if dry else 27 + i, "humidity": None if g1 else 24 + 3 * i,
                "external_humidity": None, "external_humidity_age": None, "external_humidity_fresh": False,
                "external_humidity_cycle": False, "humidity_source": None if g1 else "internal",
                "humidity_effective": None if g1 else 24.0 + 3 * i,
                "auto_dry": {"enabled": False, "rh_start": 45.0, "rh_end": 35.0, "temp": 50, "master": -1, "add_time": 60},
                "auto_dry_running": False, "dryer": dryer, "feed_assist": 0 if (self.printer == "printing" and i == 0) else -1,
                "serial_path": f"/dev/serial/by-path/example-usb-0:1.{i + 1}:1.0", "chained": False, "chain_units": 0,
                "fw_hold": self.flashing() and self.job["ace"] == i, "slots": slots}

    def state(self):
        mode = self.q.get("mode") or "multi"
        aces = [self.unit(i) for i in range(self.n)]
        heads, wiring = [], []
        for h in range(4):
            # with several units every unit feeds a head; ?idle=1 feeds all heads from the first unit
            a, s = (h, h) if (mode == "head" and h < self.n) else (h % self.n, h)
            if not SPOOLS[a][s] or self.q.get("idle"):
                a = 0
            m, b, sub, col, _ = SPOOLS[a][s]
            heads.append({"idx": h, "name": f"T{h}", "ace": a, "slot": s, "filament_detected": True, "filament_in_ace": True,
                          "filament_in_toolhead": False, "filament_at_extruder": True, "channel_state": "load_finish",
                          "channel_error": "ok", "module_exist": True, "color": col, "material": m, "subtype": sub, "sku": "",
                          "brand": b, "head_source_known": True, "load_failed": False, "manual": False, "feeder": False,
                          "reader_spool_id": 0, "source": "override"})
            if self.q.get("load") == str(h):
                heads[-1]["channel_state"] = "preload_feeding"
            if self.q.get("empty") in (str(h), "all"):
                heads[-1].update(ace=None, slot=None, head_source_known=False, filament_detected=False, filament_at_extruder=False,
                                 channel_state="unload_finish", color="", material="", subtype="", brand="")
                continue
            wiring.append({"ace": a, "slot": s, "toolhead": h, "color": col, "material": m})
        four = {str(i): False for i in range(4)}
        devices = [{"place": i, "key": a["unit_key"], "name": a["unit_name"], "kind": a["kind"],
                    "path": "" if i in self.offline else f"example-usb-0:1.{i + 1}:1.0", "present": i not in self.offline,
                    "connected": i not in self.offline, "removed": False} for i, a in enumerate(aces)]
        kinds = {a["kind"] for a in aces}
        drivers = [{"name": n, "label": lb, "enabled": k in kinds, "active": k in kinds, "tested": True,
                    "places": [a["idx"] for a in aces if a["kind"] == k]}
                   for n, lb, k in (("ace_v1", "ACE Pro (Gen 1)", "v1"), ("ace_v2", "ACE 2 Pro", "v2"))]
        return {
            "ace_status": "ready", "ace_temp": 27, "printer_state": self.printer, "active_device": 0,
            "active_head": None if self.q.get("head") == "none" else int(self.q.get("head") or 0), "device_count": self.n,
            "mode": mode, "pickup_cleaning": False, "confirm_commands": False, "airprint_detection": True, "quad_replenish": False,
            "purge_matrix": True, "purge_scale": 100, "purge_custom": False, "purge_floor": 0, "purge_cap": 0,
            "preflight_max_copies": 1, "preflight_copies_strict": False, "tool_map": {}, "pa_sync": True, "remember_filament": False,
            "cut_heads": [], "eject_lock": [], "rc522": False, "devices": devices, "units_restart_needed": False,
            "driver_switches": drivers, "chain_switch": {"enabled": False, "active": False, "available": True, "chained_cables": 0},
            "locate_busy": False, "tag_write_format": "openspool", "tag_write_uid_sku": True,
            "tag_op": {"busy": False, "kind": "", "seq": 0, "result": {}}, "nozzle_keys": ["0.4_standard"], "quad_first": True,
            "auto_dry_masters": [0], "spools": {}, "spool_binding": {}, "head_tag_seen": {}, "head_tag_uid": {}, "spoolman_url": "",
            "spoolman_auto": False, "spool_mode": "local", "spoollink": False, "spoollink_agent": False, "ace_head": 3,
            "ace_heads": list(range(self.n)) if mode == "head" else [0, 1, 2, 3], "head_feeder": dict(four),
            "head_ace": {str(i): i for i in range(4)}, "language": self.q.get("lang") or "en", "display_index_base": 1,
            "dryer": copy.deepcopy(aces[0]["dryer"]), "swap_in_progress": False, "aces": aces, "toolheads": heads, "wiring": wiring,
            "save_variables": {}, "bg_swap": {"available": True, "version": "v0.9", "enabled_heads": [0, 1, 2, 3], "busy": [],
                                              "load_mode": None, "initial_load": None},
            "tipform": {"available": True, "mode": "stock", "tables": [], "stock_pull": {}},
            "preflight_inbox": {"pending": False, "name": None, "size": 0, "ts": 0},
        }

    # ---- /api/acefw/auto ----
    def fw_state(self, i):
        if i in self.gen1:
            return "unsupported"
        if i in self.offline:
            return "offline"
        if i in self.chained:
            return "unsupported"
        if self.printer != "standby" or i in self.dry:
            return "busy"
        v = self.fw[i].lstrip("V")
        num = tuple(int(x) for x in re.findall(r"\d+", v))
        want = tuple(int(x) for x in re.findall(r"\d+", TARGET))
        return "current" if v == TARGET else "newer" if num > want else "can_update"

    def fw_reason(self, i):
        st = self.fw_state(i)
        if st == "unsupported" and i in self.gen1:
            return "This is an ACE Pro (Gen 1). ACE2-Open is only for the ACE 2 Pro."
        if st == "unsupported":
            return ("This unit is on an ACE 2 daisy chain. Connect the unit alone on its cable, "
                    "switch the daisy chain off under Devices and restart the firmware.")
        if st == "offline":
            return "This unit is not connected."
        if st != "busy":
            return ""
        return "A print is running." if self.printer != "standby" else "The dryer of this unit is on. Stop it first."

    def fw_auto(self):
        return {"target": TARGET, "stock": STOCK, "source_ready": False, "running": self.flashing(), "note": "",
                "units": [{"ace": i, "model": "Anycubic Color Engine Pro" if i in self.gen1 else "ACE 2 Pro",
                           "firmware": "" if i in self.offline else self.fw[i], "state": self.fw_state(i), "reason": self.fw_reason(i),
                           "unit_key": f"unit-{i + 1}"} for i in range(self.n)]}

    def fw_start(self, body):
        if body.get("confirm") is not True:
            return 400, {"detail": "confirm is required"}
        aces, target = body.get("aces") or [], body.get("target")
        if target not in ("open", "stock") or not aces:
            return 400, {"detail": "nothing selected"}
        if any(body.get("keys", {}).get(str(a), f"unit-{a + 1}") != f"unit-{a + 1}" for a in aces if isinstance(a, int)):
            return 409, {"detail": "The units changed their places. Check the list again."}
        with self.lock:
            if self.flashing():
                return 409, {"detail": "a firmware update is already running"}
            for a in aces:
                if a not in self.fw or self.fw_state(a) in ("unsupported", "offline", "busy"):
                    return 409, {"detail": f"MMU {a + 1 if isinstance(a, int) else a} cannot be updated now"}
            self.job = {"state": "preparing", "ace": aces[0], "index": 1, "total": len(aces), "pct": None,
                        "msg": "Downloading and checking the firmware.", "results": []}
        threading.Thread(target=self.fw_run, args=(aces, STOCK if target == "stock" else TARGET), daemon=True).start()
        return 200, {"ok": True}

    def fw_run(self, aces, version):
        job = self.job
        time.sleep(STEP)
        for n, a in enumerate(aces):
            old = self.fw[a].lstrip("V")
            for pct in (0, 20, 40, 60, 80, 100):
                job.update(state="flashing", ace=a, index=n + 1, pct=pct, msg="Writing the firmware.")
                time.sleep(STEP / 2)
                if a in self.fail and pct == 60:
                    msg = "The unit did not answer in time."
                    job["results"].append({"ace": a, "ok": False, "from": old, "to": None, "msg": msg})
                    job.update(state="error", msg=msg)
                    return
            job.update(state="waiting", pct=None, msg="Waiting for the unit to restart.")
            time.sleep(STEP)
            self.fw[a] = "V" + version
            job["results"].append({"ace": a, "ok": True, "from": old, "to": version, "msg": "Updated."})
        job.update(state="done", pct=100, msg="Finished.")

    def print_control(self):
        on = self.printer in ("printing", "paused")
        p = min(99.0, 37.0 + (time.time() - self.start) / 60)
        return {"speed_factor": 100, "extrude_factor": 100, "fan": 40 if on else 0, "z_offset": 0.0, "light": 100, "detection": True,
                "enclosure": None, "nozzle": {"temp": 220.0 if on else 27.0, "target": 220 if on else 0},
                "bed": {"temp": 60.0 if on else 26.0, "target": 60 if on else 0}, "progress": round(p, 1) if on else 0.0,
                "message": "", "state": self.printer, "filename": "example.gcode" if on else ""}


SCENES, SCENES_LOCK = {}, threading.Lock()
KEYS = ("n", "gen1", "offline", "dry", "old", "new", "place", "print", "mode", "fail", "chained", "fw", "noapi", "noimg", "idle", "head", "load", "empty", "lang", "id")


def scene(key):
    with SCENES_LOCK:
        if key not in SCENES:
            SCENES[key] = Scene({k: v[0] for k, v in parse_qs(key).items()})
        return SCENES[key]


def catalog(lang):
    with open(os.path.join(I18N, "en.json"), encoding="utf-8") as f:
        out = json.load(f)
    path = os.path.join(I18N, lang + ".json")
    if lang != "en" and re.fullmatch(r"[a-z]{2}", lang) and os.path.isfile(path):
        def merge(a, b):
            for k, v in b.items():
                a[k] = merge(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else v
            return a
        with open(path, encoding="utf-8") as f:
            merge(out, json.load(f))
    return out


def version():
    try:
        with open(os.path.join(ROOT, "multiace", "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "0"


MATERIALS = {m: {"Generic": ["Basic"], "Bambu Lab": ["Basic", "Matte", "Silk"], "Overture": ["Basic"]}
             for m in ("PLA", "PETG", "ABS", "ASA", "TPU")}


def api(sc, path, method, body):
    """(status, json) of one request; unknown reads give {} and unknown writes ok."""
    if path.startswith("/api/acefw/auto") and sc.q.get("noapi"):
        return 404, {"detail": "Not Found"}
    if method == "GET":
        if path == "/api/i18n":
            out = []
            for f in sorted(os.listdir(I18N)):
                if f.endswith(".json"):
                    with open(os.path.join(I18N, f), encoding="utf-8") as h:
                        out.append({"code": f[:-5], "name": json.load(h)["_meta"].get("name", f[:-5])})
            return 200, {"languages": out}
        if path.startswith("/api/i18n/"):
            return 200, catalog(path.rsplit("/", 1)[1])
        if path == "/api/config":
            text = ""
            if os.path.isfile(CONFIG):
                with open(CONFIG, encoding="utf-8") as f:
                    text = f.read()
            return 200, {"path": "ace.cfg", "content": text, "params": {}, "per_ace_params": {},
                         "sha1": hashlib.sha1(text.encode()).hexdigest()}
        return 200, {
            "/api/state": sc.state, "/api/print-control": sc.print_control, "/api/acefw/auto": sc.fw_auto,
            "/api/acefw/auto/status": lambda: sc.job,
            "/api/version": lambda: {"web": version(), "printer": {"device_name": "Example U1", "machine_type": "Snapmaker U1",
                                                                   "firmware_version": "1.6.0"}},
            "/api/materials": lambda: {"materials": list(MATERIALS), "db": MATERIALS},
            "/api/tipform": lambda: {"supported": True, "mode": "stock", "tables": {}},
            "/api/snapshots": lambda: {"snapshots": []}, "/api/notifications": lambda: {"notifications": []},
            "/api/notify-settings": lambda: {"url": "", "level": "error"}, "/api/integrations": lambda: {"plugins": []},
            "/api/debug-mode": lambda: {"enabled": True}, "/api/update/status": lambda: {"managed": False},
            "/api/update/check": lambda: {"ok": True, "status_lines": [f"up_to_date current={version()} latest={version()}"], "stdout": ""},
            "/api/restart": lambda: {"firmware": True, "printer": True}, "/api/screen-available": lambda: {"available": False},
            "/api/acefw/versions": lambda: {"versions": [{"version": STOCK, "size": 71592, "swu": "ACE2_V1.1.31.swu", "source": "stock.bin"}],
                                            "patch_target": TARGET, "patch_targets": [{"version": TARGET, "size": 79582, "tested": "2026-12-24"}],
                                            "gen1_versions": [], "ace2k_versions": [], "open_releases": []},
            "/api/acefw/calibrations": lambda: {"files": []}, "/api/acefw/status": lambda: {"state": "idle"},
            "/api/history": lambda: {"jobs": []}, "/api/history/favorites": lambda: {"favorites": []},
            "/api/history/stats/swaps": lambda: {"stats": {}, "min_samples": 3}, "/api/queue": lambda: {"queue": []},
            "/api/console-logs": lambda: {"lines": []}, "/api/webcam/info": lambda: {"available": False, "reason": "no camera", "cameras": []},
            "/api/print-control/limits": lambda: {"ranges": {"speed": {"min": 10, "max": 300}, "flow": {"min": 50, "max": 150}, "fan": {"min": 0, "max": 100}},
                                                  "nozzle": {"min": 0, "max": 300}, "bed": {"min": 0, "max": 110},
                                                  "babystep": {"step": 0.05, "total": 0.5, "used": 0}},
        }.get(path, dict)()
    if path == "/api/acefw/auto/start":
        return sc.fw_start(body or {})
    return 200, {"ok": True, "result": "ok"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        if os.environ.get("MOCK_LOG"):
            super().log_message(*a)

    def key(self):
        m = re.search(r"mockscene=([\w\-.]+)", self.headers.get("Cookie") or "")
        return base64.urlsafe_b64decode(m.group(1).replace(".", "=")).decode() if m else ""

    def send(self, code, data, ctype="application/json", extra=()):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"), *extra):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):
        u = urlsplit(self.path)
        path = u.path[9:] or "/" if u.path.startswith("/multiace") else u.path
        if path == "/ws":
            return self.websocket()
        if path.startswith("/api/"):
            return self.send(*api(scene(self.key()), path, "GET", None))
        if path in ("/", "/index.html"):
            q = parse_qs(u.query)
            key = urlencode({k: q[k][0] for k in KEYS if k in q})
            with SCENES_LOCK:
                SCENES.pop(key, None)                    # a reload starts the scene again
            cookie = base64.urlsafe_b64encode(key.encode()).decode().replace("=", ".")
            with open(os.path.join(PAGE, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8",
                                 [("Set-Cookie", f"mockscene={cookie}; Path=/; SameSite=Lax" if key else "mockscene=; Path=/; Max-Age=0")])
        rel = os.path.normpath(path.lstrip("/"))
        if rel.startswith(("..", "/")):
            return self.send(404, {"detail": "Not Found"})
        places = [os.path.join(PAGE, rel)]
        if rel.startswith("img" + os.sep):
            if scene(self.key()).q.get("noimg"):
                places = []
            elif IMG:
                places.insert(0, os.path.join(IMG, rel[4:]))
        for p in places:
            if os.path.isfile(p):
                kind = {".webp": "image/webp", ".woff2": "font/woff2", ".js": "text/javascript", ".webmanifest": "application/manifest+json"}
                ext = os.path.splitext(p)[1]
                with open(p, "rb") as f:
                    return self.send(200, f.read(), kind.get(ext) or mimetypes.guess_type(p)[0] or "application/octet-stream")
        self.send(404, {"detail": "Not Found"})

    do_HEAD = do_GET

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        path = urlsplit(self.path).path
        path = path[9:] if path.startswith("/multiace") else path
        self.send(*api(scene(self.key()), path, self.command, body if isinstance(body, dict) else {}))

    do_PUT = do_DELETE = do_POST

    def websocket(self):
        """Server to browser only: the state, once a second."""
        accept = base64.b64encode(hashlib.sha1((self.headers.get("Sec-WebSocket-Key", "")
                                                + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101)
        for k, v in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", accept)):
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        sc = scene(self.key())
        try:
            while True:
                data = json.dumps(dict(sc.state(), type="state", ts=time.time())).encode()
                head = b"\x81" + (struct.pack("!BH", 126, len(data)) if len(data) < 65536 else struct.pack("!BQ", 127, len(data)))
                self.wfile.write(head + data)
                self.wfile.flush()
                time.sleep(1)
        except OSError:
            pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    print(f"MultiAce Pro page with a simulated printer: http://127.0.0.1:{port}/?n=4")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
