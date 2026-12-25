"""A simulated printer (Moonraker with the spool commands of Klipper) and a
simulated Spoolman for the tests of the web backend. Nothing leaves the
process, except that test_spoolman.py can also talk to a real Spoolman on this
computer: MULTIACE_SPOOLMAN_URL=http://127.0.0.1:7912 (it creates spools)."""
import asyncio
import atexit
import contextlib
import importlib.util
import io
import json
import logging
import os
import re
import shlex
import shutil
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
BACKEND = os.path.join(REPO, "multiace", "web", "backend")
DECODER = os.path.join(REPO, "multiace", "klipper", "extras",
                       "ace_tag_formats.py")
REAL_SPOOLMAN = os.environ.get("MULTIACE_SPOOLMAN_URL", "").rstrip("/")

TMP = tempfile.mkdtemp(prefix="backend-test-")
atexit.register(shutil.rmtree, TMP, True)
CONFIG = os.path.join(TMP, "config")
os.environ.update(
    MOONRAKER_URL="http://moonraker.test:7125", MULTIACE_MOCK_MODE="",
    MULTIACE_CONFIG_DIR=CONFIG, MULTIACE_PRINTER_DATA=TMP,
    MULTIACE_DATA_DIR=TMP + "/data", MULTIACE_SNAPSHOT_DIR=TMP + "/snap",
    MULTIACE_OVERRIDE_FILE=CONFIG + "/slot_overrides.json",
    MULTIACE_HOMING_FLAG=TMP + "/homing", MULTIACE_TAG_DECODER=DECODER,
    MULTIACE_FILAMENT_PARAMS=TMP + "/filament_parameters.py",
    MULTIACE_FRONTEND_DIR=TMP + "/none")
os.makedirs(CONFIG)
with open(TMP + "/filament_parameters.py", "w") as _f:
    _f.write("FILAMENT_PARA_CFG_DEFAULT = {'version': 1,\n"
             " 'PLA': {'generic': {'generic': 1, 'Matte': 1, 'Silk': 1}},\n"
             " 'PETG': {'generic': {'generic': 1, 'HF': 1}}}\n")
sys.dont_write_bytecode = True
sys.path.insert(0, BACKEND)
logging.disable(logging.CRITICAL)

import httpx  # noqa: E402

REAL_CLIENT = httpx.AsyncClient


def _load_main():
    spec = importlib.util.spec_from_file_location(
        "mace_web_main_tags", os.path.join(BACKEND, "main.py"))
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    with contextlib.redirect_stdout(io.StringIO()):
        spec.loader.exec_module(m)
    return m


main = _load_main()


class Printer:
    """Moonraker. The spool commands do what ace_spool.py does with them."""

    def __init__(self, spoolman="http://spoolman.test"):
        self.spools, self.binding, self.gcode = {}, {}, []
        self.ace = {"spool_mode": "spoolman", "spoolman_url": spoolman,
                    "device_count": 1}
        self.slots = [{"material": "", "uid": "", "status": "ready"}
                      for _ in range(4)]
        self.server_config = {}
        self.fail = None        # a command name that answers with an error
        self.ignore = None      # one that is answered but does nothing
        self.on = {}            # command -> async function called before it
        self.imports = []       # the files of ACE_SPOOL_IMPORT

    def status(self):
        slots = [dict(s, index=i) for i, s in enumerate(self.slots)]
        return {"ace": dict(
            self.ace, spools=self.spools, spool_binding=self.binding,
            aces=[{"connected": True, "protocol": "v2", "slots": slots,
                   "gate_status": [1, 1, 1, 1]}])}

    async def answer(self, req):
        path = req.url.path
        if path == "/printer/objects/query":
            return httpx.Response(200, json={
                "result": {"status": self.status()}})
        if path == "/server/config":
            return httpx.Response(200, json={
                "result": {"config": self.server_config}})
        if path == "/printer/gcode/script":
            for line in json.loads(req.content)["script"].split("\n"):
                self.gcode.append(line)
                words = shlex.split(line)
                if words[0] in self.on:
                    await self.on[words[0]]()
                try:
                    if self.fail == words[0]:
                        raise ValueError("Unknown command")
                    if self.ignore != words[0]:
                        self.run(words[0],
                                 dict(w.split("=", 1) for w in words[1:]))
                except ValueError as e:
                    return httpx.Response(400, json={
                        "error": {"message": str(e)}})
            return httpx.Response(200, json={"result": "ok"})
        raise AssertionError("request to %s" % req.url)

    def codes(self, sid):
        return [c for c in self.spools[sid].get("sku", "").split(",") if c]

    def run(self, cmd, a):
        if cmd == "ACE_SPOOL_IMPORT":
            self.imports.append(a["PATH"])
            with open(a["PATH"]) as f:
                rows = json.load(f)["spools"]
            for row in rows.values():
                sid = next((k for k, v in self.spools.items()
                            if v.get("spoolman_id") == row["spoolman_id"]),
                           str(len(self.spools) + 1))
                self.spools.setdefault(sid, {}).update(row, id=sid)
        elif cmd == "ACE_SPOOL_ASSIGN":
            uid = self.slots[int(a["SLOT"])]["uid"]
            if a.get("UID", uid or "NONE") != (uid or "NONE"):
                raise ValueError("another roll")
            self.binding["%s_%s" % (a["ACE"], a["SLOT"])] = a["ID"]
        elif cmd == "ACE_SPOOL_TAG":
            want = a.get("REMOVE") or a["ADD"]
            roll = {want}       # the codes of one Bambu Lab roll go together
            for sp in self.spools.values():
                for tray, cards in sp.get("rolls", {}).items():
                    if want in [tray] + cards:
                        roll |= {tray, *cards}
            add = [] if "REMOVE" in a else [want]
            for sid, sp in self.spools.items():
                have = self.codes(sid)
                gone = [c for c in have if c in roll]
                if not gone or (sid == a["ID"]) != ("REMOVE" in a):
                    continue
                if add and a.get("MOVE") != "1":
                    return
                sp["sku"] = ",".join(c for c in have if c not in roll)
                if add:
                    add += gone
                    self.spools[a["ID"]].setdefault("rolls", {}).update(
                        sp.get("rolls", {}))
                sp.pop("rolls", None)
            self.spools[a["ID"]]["sku"] = ",".join(
                dict.fromkeys(self.codes(a["ID"]) + add))


class Spoolman:
    """The parts of the REST API the backend uses, with the checks and the
    answers of Spoolman 0.27.1 (None is left out, extra values are JSON). An
    old version has no tag table and ignores ?tag=."""

    def __init__(self, version="0.27.1"):
        self.version, self.up = version, True
        self.vendors, self.filaments, self.spools = {}, {}, {}
        self.tags = {}          # uid -> spool id
        self.fields = {"spool": {}, "filament": {}}     # key -> type
        self.refuse = None      # (path, status, message)
        self.calls = []

    @property
    def native(self):
        return main.spoolman_tags.has_native(self.version)

    def show(self, sid):
        s = dict(self.spools[sid])
        s["filament"] = self.show_filament(s.pop("filament_id"))
        if self.native:
            s["tags"] = [{"uid": u, "added": "2026-12-24T00:00:00Z"}
                         for u, o in self.tags.items() if o == sid]
        if s.get("initial_weight"):
            s["remaining_weight"] = s["initial_weight"] - s["used_weight"]
        return s

    def show_filament(self, fid):
        f = dict(self.filaments[fid])
        vid = f.pop("vendor_id", None)
        if vid is not None:
            f["vendor"] = self.vendors[vid]
        return f

    def answer(self, req):
        if not self.up:
            raise httpx.ConnectError("refused", request=req)
        path = req.url.path.removeprefix("/api/v1")
        body = json.loads(req.content) if req.content else {}
        self.calls.append("%s %s" % (req.method, path))
        code, data = self.handle(req.method, path, dict(
            urllib.parse.parse_qsl(req.url.query.decode())), body)
        return httpx.Response(code, content=b"" if code == 204
                              else json.dumps(data))

    def bad_extra(self, kind, body):
        for k, v in (body.get("extra") or {}).items():
            if k not in self.fields[kind]:
                return 400, {"message": "Unknown extra field %s." % k}
            json.loads(v)

    def handle(self, method, path, q, body):
        if self.refuse and self.refuse[0] == path and method == "POST":
            return self.refuse[1], {"message": self.refuse[2]}
        if path == "/info":
            return 200, {"version": self.version}
        m = re.fullmatch(r"/field/(spool|filament)(?:/([a-z0-9_]+))?", path)
        if m:
            if method == "POST":
                self.fields[m[1]][m[2]] = body["field_type"]
            return 200, [{"key": k, "field_type": t}
                         for k, t in self.fields[m[1]].items()]
        if path == "/vendor":
            if method == "GET":
                return 200, list(self.vendors.values())
            vid = len(self.vendors) + 1
            self.vendors[vid] = {"id": vid, **body, "extra": {}}
            return 200, self.vendors[vid]
        if path == "/filament":
            if method == "GET":
                want = int(q["vendor.id"])
                return 200, [self.show_filament(i)
                             for i, f in self.filaments.items()
                             if f.get("vendor_id", -1) == want]
            assert body["density"] > 0 and body["diameter"] > 0
            assert not (body.get("color_hex")
                        and body.get("multi_color_hexes"))
            assert bool(body.get("multi_color_hexes")) == bool(
                body.get("multi_color_direction"))
            bad = self.bad_extra("filament", body)
            if bad:
                return bad
            fid = len(self.filaments) + 1
            self.filaments[fid] = {"extra": {}, **body, "id": fid}
            return 200, self.show_filament(fid)
        if path == "/spool":
            if method == "GET":
                rows = [self.show(i) for i, s in self.spools.items()
                        if not s["archived"] or q.get("allow_archived")]
                if "tag" in q and self.native:
                    rows = [r for r in rows
                            if q["tag"] in [t["uid"] for t in r["tags"]]]
                return 200, rows
            sid = len(self.spools) + 1
            full = body.get("initial_weight") or self.filaments[
                body["filament_id"]].get("weight")
            left = body.get("remaining_weight")
            if left is not None and not full:
                return 400, {"message": "remaining_weight can only be used "
                             "if the initial_weight is defined or the "
                             "filament has a weight set."}
            self.spools[sid] = {
                "id": sid, "filament_id": body["filament_id"],
                "initial_weight": full, "archived": False, "extra": {},
                "used_weight": max(full - left, 0) if left is not None else 0}
            return 200, self.show(sid)
        m = re.fullmatch(r"/spool/(\d+)(?:/tag(?:/([0-9A-F]+))?)?", path)
        sid = int(m[1]) if m else 0
        if sid not in self.spools or ("/tag" in path and not self.native):
            return 404, {"message": "Not found"}
        if path.endswith("/tag"):
            held = self.tags.setdefault(body["uid"], sid)
            if held != sid:
                return 409, {"message": "taken", "spool_id": held}
            return 201, {"uid": body["uid"]}
        if m[2]:
            if self.tags.get(m[2]) != sid:
                return 404, {"message": "Not found"}
            del self.tags[m[2]]
            return 204, None
        if method == "PATCH":
            bad = self.bad_extra("spool", body)
            if bad:
                return bad
            self.spools[sid]["extra"].update(body.pop("extra", {}))
            self.spools[sid].update(body)
        return 200, self.show(sid)


class World:
    """Both together; every httpx client of the backend ends here."""

    def __init__(self, version="0.27.1", real=""):
        self.sm = None if real else Spoolman(version)
        self.printer = Printer(real or "http://spoolman.test")
        self.real = real
        self.wire = httpx.AsyncHTTPTransport() if real else None

    async def route(self, req):
        if req.url.host == "moonraker.test":
            return await self.printer.answer(req)
        if self.real and str(req.url).startswith(self.real + "/"):
            async with REAL_CLIENT() as c:
                r = await c.request(req.method, req.url, content=req.content,
                                    headers={"content-type":
                                             "application/json"})
                return httpx.Response(r.status_code, content=r.content)
        assert req.url.host == "spoolman.test" and self.sm, req.url
        return self.sm.answer(req)

    def __enter__(self):
        world = self

        class Client(REAL_CLIENT):
            def __init__(self, **kw):
                super().__init__(transport=httpx.MockTransport(world.route),
                                 **kw)
        main.httpx.AsyncClient = Client
        main._sm_info.update(base="", ts=0.0, version="", store="", down=None)
        main._sm_card_field_state.update(base="", ok=False)
        main._spoolman_cache.update(ts=0.0, base="", rows=[])
        main._sm_tag_conflicts.clear()
        main._sweep_tried.clear()
        # A lock belongs to the event loop of the test that waited for it
        main._spoolman_lock = asyncio.Lock()
        main._spoolman_create_lock = asyncio.Lock()
        return self

    def __exit__(self, *a):
        main.httpx.AsyncClient = REAL_CLIENT


async def call(method, path, body=None, **kw):
    """(status, JSON) of one request to the backend."""
    async with REAL_CLIENT(transport=httpx.ASGITransport(app=main.app),
                           base_url="http://web.test") as c:
        r = await c.request(method, "/api" + path, json=body, **kw)
        return r.status_code, r.json()
