"""A simulated printer for the firmware tests: Moonraker/Klipper answers,
GitHub, and ACE units on serial cables that speak the ACE 2 update protocol.
The real web backend, flasher and patcher run against it. Nothing leaves the
process: every HTTP client in the backend gets a simulated transport.

The images are synthetic. They have the real size and layout (hook sites,
trailer), but random content, so no firmware is needed. The tests with the
real files are in test_images.py and in test_batch.RealFiles."""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import logging
import os
import random
import re
import shutil
import sys
import tempfile
import time as real_time
import types
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
BACKEND = os.path.join(REPO, "multiace", "web", "backend")
CLI = os.path.join(REPO, "multiace", "tools", "ace_firmware.py")
# Folder with the real .bin files, for the tests that want them (optional).
REAL_DIR = os.environ.get("MULTIACE_ACEFW_DIR", "")

TMP = tempfile.mkdtemp(prefix="acefw-test-")
import atexit  # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
os.environ.update(
    MOONRAKER_URL="http://moonraker.test:7125", MULTIACE_MOCK_MODE="",
    MULTIACE_CONFIG_DIR=TMP + "/config", MULTIACE_PRINTER_DATA=TMP,
    MULTIACE_DATA_DIR=TMP + "/data", MULTIACE_SNAPSHOT_DIR=TMP + "/snap",
    MULTIACE_OVERRIDE_FILE=TMP + "/config/slot_overrides.json",
    MULTIACE_HOMING_FLAG=TMP + "/homing",
    MULTIACE_FILAMENT_PARAMS=TMP + "/filament_parameters.py",
    MULTIACE_FRONTEND_DIR=TMP + "/none")
os.makedirs(TMP + "/config", exist_ok=True)
sys.dont_write_bytecode = True
sys.path.insert(0, BACKEND)
logging.disable(logging.CRITICAL)

import httpx  # noqa: E402
import ace1_flash as pro  # noqa: E402
import ace2_ota as ota  # noqa: E402
import acefw_auto as auto  # noqa: E402

REAL_CLIENT = httpx.AsyncClient
REAL_KNOWN = copy.deepcopy(ota.KNOWN_FIRMWARE)
REAL_SPECS = dict(ota.PATCH_SPECS)
REAL_PRO = copy.deepcopy(pro.KNOWN_FIRMWARE)
with open(os.path.join(BACKEND, REAL_SPECS[auto.OPEN]), encoding="utf-8") as _f:
    SPEC = json.load(_f)


def load_main():
    spec = importlib.util.spec_from_file_location(
        "mace_web_main", os.path.join(BACKEND, "main.py"))
    m = importlib.util.module_from_spec(spec)
    sys.modules["mace_web_main"] = m
    with contextlib.redirect_stdout(io.StringIO()):
        spec.loader.exec_module(m)
    m._ACEFW_DIR = m.Path(TMP) / "staging"
    return m


main = load_main()
REAL_RELEASES = dict(main._ACEFW_OPEN_RELEASES)
REAL_PRO_URL = main._ACEFW_PRO


# ------------------------------------------------------------------ images

def synthetic():
    """(baseline, stock, open) with the layout of the real ones."""
    rnd = random.Random(1131)
    magic = ota._UID_PATCH_MAGIC
    body = bytearray(rnd.getrandbits(8) for _ in range(SPEC["base_size"] - 8))
    base = bytearray(body)
    sites = [(o, a, b) for o, a, b in auto.RESTORE] + [
        (h["file_offset"], h["replace_hex"], h["expect_hex"])
        for h in SPEC["hooks"]]
    for off, there, stock in sites:
        a, b = bytes.fromhex(there), bytes.fromhex(stock)
        body[off:off + len(b)] = b
        base[off:off + len(a)] = a
    tail = bytes(rnd.getrandbits(8) for _ in range(79660 - len(base) - 8))
    return bytes(base) + tail + magic, bytes(body) + magic


BASELINE, STOCK = synthetic()
OPEN, STOCKV = auto.OPEN, auto.STOCK
PRO = bytes(random.Random(871).getrandbits(8) for _ in range(114632))


def use_synthetic():
    spec = dict(SPEC, base_md5=hashlib.md5(STOCK).hexdigest())
    path = os.path.join(TMP, "patch.json")
    with open(path, "w") as f:
        json.dump(spec, f)
    ota.PATCH_SPECS[auto.OPEN] = path          # absolute: join() keeps it
    known = copy.deepcopy(REAL_KNOWN)

    def put(ver, data):
        known[ver].update(size=len(data), crc=ota.crc16_kermit(data),
                          md5=hashlib.md5(data).hexdigest())
    put(auto.BASELINE, BASELINE)
    put(auto.STOCK, STOCK)
    put(auto.OPEN, ota.apply_open_patch(STOCK, auto.OPEN).data)
    ota.KNOWN_FIRMWARE.clear()
    ota.KNOWN_FIRMWARE.update(known)
    main._ACEFW_OPEN_RELEASES["v" + auto.BASELINE] = (
        "ACE2-Open-V1.1.61O-baseline.bin", len(BASELINE),
        hashlib.sha256(BASELINE).hexdigest())
    pro.KNOWN_FIRMWARE[auto.PRO_IMAGE].update(
        size=len(PRO), crc=pro.crc16_mcrf4xx(PRO),
        md5=hashlib.md5(PRO).hexdigest())
    main._ACEFW_PRO = (REAL_PRO_URL[0], len(PRO),
                       hashlib.sha256(PRO).hexdigest())


def use_real():
    ota.KNOWN_FIRMWARE.clear()
    ota.KNOWN_FIRMWARE.update(copy.deepcopy(REAL_KNOWN))
    ota.PATCH_SPECS.update(REAL_SPECS)
    main._ACEFW_OPEN_RELEASES.update(REAL_RELEASES)
    pro.KNOWN_FIRMWARE.update(copy.deepcopy(REAL_PRO))
    main._ACEFW_PRO = REAL_PRO_URL


def real_file(name):
    """Bytes of a real image, or None when it is not here."""
    try:
        with open(os.path.join(REAL_DIR, name), "rb") as f:
            return f.read() if REAL_DIR else None
    except OSError:
        return None


# -------------------------------------------------------------- the cables

class Clock:
    """time for the flasher: a wait passes at once."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        real_time.sleep(0)


class Unit:
    def __init__(self, n, firmware="V1.1.31", kind="v2"):
        self.uid = (0x11110000 + n, 0x2222, 0x3333)
        self.kind, self.firmware = kind, firmware
        self.path = "/dev/serial/by-path/usb-%d" % n
        self.online = True          # powered and plugged in
        self.connected = True       # Klipper's view
        self.hold = False
        self.seen_fw = firmware     # what Klipper read at the last connect
        self.dryer = "stop"
        self.slots = ["ready"] * 4
        self.boot = False           # in the bootloader
        self.flash = None
        self.writes = 0             # update frames that changed something
        self.fail_chunk = None      # (n, "reject" | "unplug")
        self.reports = None         # another version text after the flash
        self.mute = False           # app does not run after the flash
        self.on_flash = None        # called at the first update frame
        self.key = "uid:" + "-".join("%08x" % x for x in self.uid)

    @property
    def shown_key(self):
        return (self.key if self.kind == "v2"
                else "port:" + os.path.basename(self.path))

    # The first ACE Pro: JSON-RPC and 0x55 chunks in FF AA frames.
    def handle_pro(self, payload):
        if not self.online:
            return None
        if payload[0] == 0x55:
            self.writes += 1
            self.flash["n"] += 1
            if self.fail_chunk and self.flash["n"] == self.fail_chunk[0]:
                self.online = False
                return None
            addr = int.from_bytes(payload[1:5], "little")
            self.flash["data"][addr] = payload[6:6 + payload[5]]
            return None
        q = json.loads(payload)
        m, p = q["method"], q.get("params") or {}
        if self.boot and m == "get_status" or self.mute and m == "get_status" \
                and self.writes:
            return None
        res = {}
        if m == "get_info":
            res = {"model": "Anycubic Color Engine Pro",
                   "firmware": self.firmware}
        elif m == "iap_upgrade":
            if self.on_flash:
                self.on_flash()
            self.writes += 1
            self.boot = True
            self.flash = {"size": p["size"], "crc": p["crc"], "data": {},
                          "n": 0}
        elif m == "iap_upgrade_finish":
            data = b"".join(self.flash["data"][a]
                            for a in sorted(self.flash["data"]))
            if (len(data) == self.flash["size"] and
                    pro.crc16_mcrf4xx(data) == self.flash["crc"]):
                self.firmware = self.reports or next(
                    e["reports"] for e in (dict(v, reports=(
                        "CV1.3.871" if k == auto.PRO_IMAGE else "V1.3.863"))
                        for k, v in pro.KNOWN_FIRMWARE.items())
                    if e["md5"] == hashlib.md5(data).hexdigest())
                self.boot = False
            return None                         # reboots, no answer
        return json.dumps({"id": q["id"], "code": 0, "msg": "success",
                           "result": res}).encode()

    def handle(self, cmd, payload):
        if not self.online:
            return None
        f = ota.pb_decode(payload)
        ok = ota._field_uint32(1, 0)
        if cmd == 0:
            return None if self.boot else b"".join(
                ota._field_uint32(i + 1, w) for i, w in enumerate(self.uid))
        if cmd == ota.CMD_GET_INFO:
            return (ota._field_string(1, self.firmware)
                    + ota._field_string(2, "V1.0.2"))
        if cmd == ota.CMD_GET_STATUS:
            return None if self.boot or self.mute else b"\x18\x19"
        if cmd == ota.CMD_IAP_UPGRADE:
            if self.on_flash:
                self.on_flash()
            self.writes += 1
            self.boot = True
            self.flash = {"size": ota.get_field(f, 1),
                          "crc": ota.get_field(f, 2), "data": {}, "n": 0}
            return ok
        if cmd == ota.CMD_IAP_FIRMWARE:
            self.writes += 1
            self.flash["n"] += 1
            if self.fail_chunk and self.flash["n"] == self.fail_chunk[0]:
                if self.fail_chunk[1] == "unplug":
                    self.online = False
                    return None
                return ota._field_uint32(1, 7)
            self.flash["data"][ota.get_field(f, 1)] = ota.get_field(f, 2, b"")
            return ok
        if cmd == ota.CMD_IAP_FINISH:
            data = b"".join(self.flash["data"][a]
                            for a in sorted(self.flash["data"]))
            if (len(data) != self.flash["size"]
                    or ota.crc16_kermit(data) != self.flash["crc"]):
                return ota._field_uint32(1, 9)
            md5 = hashlib.md5(data).hexdigest()
            self.firmware = next(
                "V" + v for v, e in ota.KNOWN_FIRMWARE.items()
                if e["md5"] == md5)
            self.boot = False
            return None                         # reboots, no answer
        raise AssertionError("unexpected command %d" % cmd)


class Port:
    """serial.Serial on a cable with one or more units."""
    printer = None

    def __init__(self, port, baud=0, timeout=0, **kw):
        self.units = [u for u in self.printer.units if u.path == port]
        if not self.units or not any(u.online for u in self.units):
            raise OSError("could not open port %s" % port)
        for u in self.units:
            if u.connected or not u.hold:
                raise AssertionError("port opened while Klipper has it")
        self.printer.opened.append(port)
        self.rx, self.shared = bytearray(), self.printer.wire.get(port)

    in_waiting = property(lambda self: len(self.rx))

    def reset_input_buffer(self):
        self.rx.clear()

    def write(self, data):
        speaks = self.shared or self.units
        if len(data) > 5 and data[4] in b"{\x55" and data[:2] == pro.PREAMBLE:
            payload = data[4:4 + int.from_bytes(data[2:4], "little")]
            for u in speaks:
                out = u.handle_pro(payload) if u.kind == "v1" else None
                if out is not None:
                    self.rx += pro.frame(out)
            return
        cmd, seq = data[5], data[3] | data[4] << 8
        payload = data[7:7 + data[6]]
        for u in speaks:
            if u.kind == "v1":
                continue
            out = u.handle(cmd, payload)
            if out is None:
                continue
            inner = bytes([0x80, seq & 255, seq >> 8, cmd, len(out)]) + out
            crc = ota.crc16_kermit(inner)
            self.rx += (ota.PREAMBLE + inner
                        + bytes([crc & 255, crc >> 8, ota.END_MARKER]))

    def flush(self):
        pass

    def read(self, n):
        if not self.rx:
            ota.time.now += 0.05                # the read timeout
        out = bytes(self.rx[:n])
        del self.rx[:n]
        return out

    def close(self):
        pass


# ------------------------------------------------------------- the printer

class Printer:
    """Klipper + Moonraker + GitHub as the backend sees them."""

    def __init__(self, units):
        self.units = units
        self.order = list(range(len(units)))   # index -> unit
        self.wire = {}              # port -> units that really answer there
        self.print_state = "standby"
        self.idle = "Ready"
        self.ace = {}               # extra fields of the ace status
        self.tag_busy = 0           # state queries with a running tag read
        self.klipper_up = True
        self.github = 200
        self.release = BASELINE
        self.pro_release = PRO
        self.downloads = 0
        self.scripts, self.opened = [], []
        self.on_script = None
        self.resume_fails = False
        self.bad_queries = []       # "timeout" | HTTP code, one per query
        self.extruder = "extruder"
        Port.printer = self
        serial = types.ModuleType("serial")
        serial.Serial = Port
        sys.modules["serial"] = serial
        ota.time = pro.time = Clock()
        main.httpx = types.SimpleNamespace(**{
            k: getattr(httpx, k) for k in dir(httpx) if not k.startswith("_")})
        main.httpx.AsyncClient = lambda **kw: REAL_CLIENT(
            transport=httpx.MockTransport(self.answer), **kw)

    def unit(self, i):
        return self.units[self.order[i]]

    # Moonraker and GitHub
    def answer(self, req):
        url = req.url
        if url.host in ("github.com", "raw.githubusercontent.com"):
            self.downloads += 1
            if self.github == "down":
                raise httpx.ConnectError("no internet", request=req)
            if url.host != "github.com":
                assert str(url) == main._ACEFW_PRO[0]
                return httpx.Response(self.github, content=self.pro_release)
            return httpx.Response(self.github, content=self.release)
        assert url.host == "moonraker.test", "request to %s" % url
        if not self.klipper_up:
            return httpx.Response(503, json={"error": "Klippy not ready"})
        if url.path == "/printer/objects/query":
            if self.bad_queries:
                bad = self.bad_queries.pop(0)
                if bad == "timeout":
                    raise httpx.ReadTimeout("slow", request=req)
                return httpx.Response(bad, json={"error": "not now"})
            return httpx.Response(200, json={"result": {
                "status": self.status()}})
        if url.path == "/printer/gcode/script":
            return self.script(json.loads(req.content)["script"])
        return httpx.Response(404)

    def script(self, line):
        self.scripts.append(line)
        m = re.match(r"ACE_FW_(RELEASE|RESUME) ACE=(\d)$", line)
        if m:
            u = self.unit(int(m[2]))
            if m[1] == "RELEASE":
                if self.print_state == "printing":
                    return httpx.Response(400, text="print is running")
                u.hold, u.connected = True, False
            else:
                u.hold = False
                if not u.online or u.boot or self.resume_fails:
                    return httpx.Response(400, text="did not come back")
                u.connected, u.seen_fw = True, u.firmware
        if self.on_script:
            self.on_script(line)
        return httpx.Response(200, json={"result": "ok"})

    def status(self):
        aces = []
        for i in range(len(self.order)):
            u = self.unit(i)
            if not u.online:
                u.connected = False
            engine = {"v2": "ota_v2", "v1": "iap_v1", "ace2k": "ace2k",
                      "cfs": "none"}[u.kind]
            aces.append({
                "idx": i, "connected": u.connected, "protocol": u.kind,
                "caps": {"flash_engine": engine} if u.connected else {},
                "model": {"v1": "ACE Pro"}.get(u.kind, "ACE 2 Pro"),
                "firmware": u.seen_fw, "status": "ready",
                "dryer_status": {"status": u.dryer}, "unit_place": i,
                "unit_key": u.shown_key, "serial_path": u.path,
                "fw_hold": u.hold, "gate_status": [1] * 4,
                "slots": [{"index": n, "status": s}
                          for n, s in enumerate(u.slots)]})
        busy = self.tag_busy > 0
        self.tag_busy -= busy
        return {
            "print_stats": {"state": self.print_state},
            "idle_timeout": {"state": self.idle},
            "toolhead": {"extruder": self.extruder},
            "ace": dict({"device_count": len(aces), "aces": aces,
                         "tag_op": {"busy": busy}}, **self.ace)}


def printer(*units):
    """A fresh printer and a fresh batch update with short waits."""
    shutil.rmtree(TMP + "/data", True)
    shutil.rmtree(TMP + "/staging", True)
    with contextlib.suppress(OSError):
        os.remove(TMP + "/homing")
    use_synthetic()
    p = Printer(list(units))
    main._LAST_STATUS, main._LAST_STATUS_TS = {}, 0.0
    main._acefw.clear()
    main._acefw.update(state="idle", pct=None, msg="", ace=None, result=None,
                       error="", file="", size=0, calibration="")
    b = main._acefw_batch = auto.AutoUpdate(main._AcefwBatchIO)
    b.POLL_S, b.SETTLE_S, b.OFFLINE_S, b.ONLINE_S = 0.01, 0.5, 0.2, 0.5
    return p


def client():
    return REAL_CLIENT(transport=httpx.ASGITransport(app=main.app),
                       base_url="http://web.test")
