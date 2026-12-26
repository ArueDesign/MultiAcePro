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
    ?spools=1        a table with several spools and tag codes
    ?newtag=1        slot 2 holds a tag nobody knows;  decoded  a TigerTag that was read
                     completely;  many  four new tags at once
    ?spoolman=1      Spoolman keeps the spools;  down  Spoolman does not answer
    ?held=1          with spoolman: an archived spool there has the new tag of slot 2
    ?conflict=1      with spoolman: a tag of spool 3 is on another spool there
    ?badformat=1     an own tag format has a mistake

Spools, tag codes and own tag formats can be changed; a reload of the page
starts again. Tag formats are checked and tested by the real module.

Environment: MOCK_UNITS, MOCK_IMG (folder with the product pictures, used
before frontend/img), MOCK_STEP (seconds per firmware step, default 1.5).
"""
import base64
import copy
import hashlib
import importlib.util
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
PRO = "CV1.3.871"      # community firmware of the first ACE Pro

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


# slot 0 to 3: (uid, format, tag memory from page 4 on, decoded data)
TIGER = ("5BF59264FFFFFFFF954B68FF8E38E120BCBCBCFF0003E81500BE00F032082D373162E429" + "00" * 108)
NEW_TAGS = {
    1: ("04A1B2C3D4E580", "unknown", "45584D50504C412B000000002D6CDFFF00BE00E603E8" + "00" * 122, None),
    0: ("04D45E6A7B1C90", "unknown", "", None),
    2: ("04C0FFEE123481", "unknown", "0103A00C340300FE" + "00" * 136, None),
    3: ("04B00B5512AB82", "unknown", "", None),
}
LIBRARY = [dict(zip(("id", "brand", "material", "subtype", "name", "color", "colors", "min_temp", "max_temp", "bed_min_temp",
                     "bed_max_temp", "density", "diameter_mm", "weight_g", "spool_g"), r)) for r in (
    ("elegoo-pla-grey", "Elegoo", "PLA", "Basic", "Grey", "8E9396", [], 190, 230, 45, 60, 1.24, 1.75, 1000, 160),
    ("elegoo-pla-red", "Elegoo", "PLA", "Basic", "Red", "C0392B", [], 190, 230, 45, 60, 1.24, 1.75, 1000, 160),
    ("elegoo-pla-silk", "Elegoo", "PLA", "Silk", "Silk Gold", "D4AF37", [], 200, 230, 45, 60, 1.24, 1.75, 1000, 160),
    ("overture-petg-brown", "Overture", "PETG", "Basic", "Brown", "7A4A1E", [], 230, 250, 70, 80, 1.27, 1.75, 1000, 237),
    ("overture-petg-black", "Overture", "PETG", "Basic", "Black", "1B1B1B", [], 230, 250, 70, 80, 1.27, 1.75, 1000, 237),
    ("polymaker-pla-matte-army", "Polymaker", "PLA", "Matte", "Army Blue", "36527A", [], 190, 230, 25, 60, 1.31, 1.75, 1000, 140),
    ("polymaker-pla-dual", "Polymaker", "PLA", "Silk", "Dual Crown", "D4AF37", ["D4AF37", "8E44AD"], 200, 230, 25, 60, 1.24, 1.75, 1000, 140),
    ("eryone-pla-tri", "Eryone", "PLA", "Silk", "Tricolour Red Green Blue", "C0392B", ["C0392B", "22A03C", "2D6CDF"], 200, 230, 50, 60, 1.24, 1.75, 1000, 180),
    ("esun-abs-white", "eSUN", "ABS", "Basic", "White", "F4F4F0", [], 230, 270, 95, 110, 1.04, 1.75, 1000, 224),
    ("sunlu-tpu-blue", "SUNLU", "TPU", "95A", "Blue", "2D6CDF", [], 210, 230, 40, 60, 1.21, 1.75, 1000, 130),
    ("generic-pla", "Generic", "PLA", "", "", "", [], None, None, None, None, 1.24, 1.75, 1000, None))]
# The number both tags of a Bambu Lab spool share
TRAY = "TRAY-5C3AA424EC4B439C8C199CCA89027249"
TABLE = [
    # id, label, brand, material, subtype, colours, grams, codes, slot
    ("1", "Gold", "Bambu Lab", "PLA", "Basic", ["D4AF37"], 742, "7A1B2C3D," + TRAY + ",8A1B2C3E", "0_0"),
    ("2", "Workshop brown", "Overture", "PETG", "Basic", ["7A4A1E"], 1000, "", ""),
    ("3", "Dual Crown", "Polymaker", "PLA", "Silk", ["D4AF37", "8E44AD"], 415, "04E1F2A3B4C580", "0_3"),
    ("4", "Tricolour", "Eryone", "PLA", "Silk", ["C0392B", "22A03C", "2D6CDF"], 88, "04AA11BB22CC80,HPLA-1023,04AA11BB22CD80", ""),
    ("5", "", "Generic", "ABS", "", ["1B1B1B"], 560, "", ""),
]


def codes_of(problems):
    return [{"code": p.code, "values": p.values} if hasattr(p, "code") else None for p in problems]


def tag_module():
    """ace_tag_formats.py of the printer side, None while it is missing."""
    path = os.path.join(ROOT, "multiace", "klipper", "extras", "ace_tag_formats.py")
    if not os.path.isfile(path):
        return None
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("ace_tag_formats", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TAGS = tag_module()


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
            self.fw[i] = ((PRO if i in ids(q.get("new")) else "V1.3.863") if i in self.gen1 else "V1.1.64O" if i in ids(q.get("new"))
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

        # ---- spools and tags ----
        sm = bool(q.get("spoolman"))
        self.spools, self.binding, self.formats, self.off, self.seq = {}, {}, {}, set(), 1
        if q.get("spools") or q.get("newtag") or sm:
            for i, label, brand, material, sub, colors, grams, codes, slot in TABLE:
                if slot == "0_0" and q.get("newtag") == "many" or slot == "0_3" and q.get("newtag") == "many":
                    slot = ""
                sid = "SM" + str(40 + int(i)) if sm else i
                self.spools[sid] = dict(id=sid, label=label, vendor=brand, material=material, subtype=sub, color=colors[0], sku=codes,
                                        weight_g=grams, initial_weight_g=1000,
                                        **({"rolls": {TRAY: [c for c in codes.split(",") if c != TRAY]}} if TRAY in codes else {}),
                                        **({"colors": colors} if len(colors) > 1 else {}),
                                        **({"spoolman_id": sid[2:]} if sm else {}))
                if slot:
                    self.binding[slot] = sid
        self.tags = {}
        if q.get("newtag"):
            for s in (0, 1, 2, 3) if q["newtag"] == "many" else (1,):
                self.tags[s] = NEW_TAGS[s]
            if q["newtag"] == "decoded" or q["newtag"] == "many":
                info = {"material": "PLA", "subtype": "Basic", "brand": "Elegoo", "color": "BCBCBC", "min_temp": 190, "max_temp": 240,
                        "bed_min_temp": 45, "bed_max_temp": 55, "dry_temp": 50, "dry_hours": 8, "diameter_mm": 1.75, "weight_g": 1000,
                        "format": "tigertag", "format_name": "TigerTag"}
                self.tags[1] = ("04A1B2C3D4E580", "tigertag", TIGER, info)
            if sm:      # an old spool of the local list had this tag, it does not count here
                self.spools["7"] = dict(id="7", label="Old local spool", vendor="", material="PLA", subtype="", color="", sku=self.tags[1][0], weight_g=100)
        # tag -> spool that only Spoolman has: {"spool_id", "archived"}
        self.elsewhere = {}
        if q.get("held") and 1 in self.tags:
            self.elsewhere[self.tags[1][0]] = {"spool_id": "31", "archived": True}
        if q.get("conflict"):
            self.elsewhere["04E1F2A3B4C580"] = {"spool_id": "12", "archived": False}
        if q.get("badformat"):
            self.formats["my-brand"] = {"schema": "tagformat/1", "id": "my-brand", "name": "My brand",
                                        "match": {"raw": [{"at": 0, "any": ["45584D5"]}]}, "fields": {}}

    # ---- spool commands ----
    def owner(self, code):
        want = code.strip().lstrip("#").lower()
        return next((i for i, sp in self.spools.items() if want and bool(sp.get("spoolman_id")) == bool(self.q.get("spoolman")) and want in [c.strip().lower() for c in sp["sku"].split(",")]), None)

    def macro(self, name, a):
        """Klipper's side of the spool commands: (ok, message)."""
        a = {k: str(v) for k, v in a.items()}
        sp = self.spools.get(a.get("ID", ""))
        if name in ("ACE_SPOOL_SET", "ACE_SPOOL_TAG", "ACE_SPOOL_ASSIGN", "ACE_SPOOL_DELETE") and not sp:
            return False, "[multiACE] spool not found"
        if name in ("ACE_SPOOL_ADD", "ACE_SPOOL_ASSIGN") and "UID" in a and "SLOT" in a and a["UID"] != (self.tag_at(a["ACE"], a["SLOT"]) or "NONE"):
            return False, "[multiACE] The roll in this place has changed. Open the window again."
        if name in ("ACE_SPOOL_ADD", "ACE_SPOOL_SET"):
            if name == "ACE_SPOOL_ADD":
                sid = str(max([int(re.sub(r"\D", "", i)) for i in self.spools] or [0]) + 1)
                sp = self.spools[sid] = dict(id=sid, label="", vendor="", material="", subtype="", color="", sku="", weight_g=0)
            for k, f in (("LABEL", "label"), ("VENDOR", "vendor"), ("MATERIAL", "material"), ("SUBTYPE", "subtype"), ("COLOR", "color"), ("SKU", "sku")):
                if k in a:
                    sp[f] = a[k]
            for k, f in (("WEIGHT", "weight_g"), ("DENSITY", "density"), ("DIAMETER", "diameter_mm"), ("MINTEMP", "min_temp"),
                         ("MAXTEMP", "max_temp"), ("BEDMIN", "bed_min_temp"), ("BEDMAX", "bed_max_temp")):
                if a.get(k):
                    sp[f] = float(a[k])
            if name == "ACE_SPOOL_ADD" and "SLOT" in a:
                self.bind(a["ACE"] + "_" + a["SLOT"], sp["id"])
        elif name == "ACE_SPOOL_TAG":
            codes = [c for c in sp["sku"].split(",") if c]
            gone = {a.get("REMOVE", "")}
            for tray, cards in sp.get("rolls", {}).items():         # both tags of one roll go together
                if gone & {tray, *cards}:
                    gone |= {tray, *cards}
            if a.get("ADD"):
                other = self.owner(a["ADD"])
                if other and other != sp["id"]:
                    if a.get("MOVE") != "1":
                        return False, f"[multiACE] this tag belongs to spool #{other}"
                    self.macro("ACE_SPOOL_TAG", {"ID": other, "REMOVE": a["ADD"]})
                if not other or other != sp["id"]:
                    codes.append(a["ADD"])
            sp["sku"] = ",".join(c for c in codes if c not in gone)
            if a.get("REMOVE"):
                self.binding = {k: v for k, v in self.binding.items() if v != sp["id"] or sp["sku"]}
        elif name == "ACE_SPOOL_ASSIGN" and "SLOT" in a:
            self.bind(a["ACE"] + "_" + a["SLOT"], sp["id"])
            uid = self.tag_at(a["ACE"], a["SLOT"])
            if a.get("LEARN_UID") == "1" and uid and not self.owner(uid):
                sp["sku"] = ",".join([c for c in sp["sku"].split(",") if c] + [uid])
        elif name == "ACE_SPOOL_UNASSIGN":
            self.binding = {k: v for k, v in self.binding.items() if v != a.get("ID") and k != a.get("ACE", "") + "_" + a.get("SLOT", "")}
        elif name == "ACE_SPOOL_DELETE":
            del self.spools[sp["id"]]
            self.binding = {k: v for k, v in self.binding.items() if v != sp["id"]}
        return True, "ok"

    def tag_at(self, ace, slot):
        return self.tags.get(int(slot), ("",))[0] if str(ace) == "0" else ""

    def taken(self, uid):
        """Spoolman's refusal of a tag another spool there has, None without one."""
        held = self.elsewhere.get(uid)
        if held is None:
            return None
        code = "taken_archived" if held["archived"] else "taken"
        return 409, {"detail": {"problems": [f"This tag already belongs to spool #{held['spool_id']} in Spoolman."],
                                "problem_codes": [{"code": code, "values": {"id": held["spool_id"]}}]}}

    def conflicts(self):
        return [{"uid": u, "id": i, "spoolman_id": sp["spoolman_id"], "holder_spool_id": int(h["spool_id"]), "holder_filament_id": None}
                for u, h in self.elsewhere.items() for i, sp in self.spools.items() if sp.get("spoolman_id") and u in sp["sku"].split(",")]

    def bind(self, slot, sid):
        self.binding = {k: v for k, v in self.binding.items() if v != sid and k != slot}
        self.binding[slot] = sid

    # ---- tag formats ----
    def registry(self):
        """Every format as [entry for the page, format], own ones first replace supplied ones."""
        out, folder = {}, os.path.join(ROOT, "multiace", "tag_formats")
        for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
            if f.endswith(".json"):
                with open(os.path.join(folder, f), encoding="utf-8") as h:
                    o = json.load(h)
                out[o["id"]] = ("builtin", False, o)
        for i, o in self.formats.items():
            out[i] = ("user", i in out, o)
        rows = []
        for i, (source, replaces, o) in out.items():
            problems = TAGS.validate(o) if TAGS and source == "user" else []
            rows.append(({"id": i, "name": o.get("name", i), "spec": o.get("spec", ""), "source": source, "file": i + ".json",
                          "enabled": i not in self.off and not problems, "replaces": replaces, "problems": problems,
                          "problem_codes": codes_of(problems)}, o))
        return rows

    def captures(self):
        return {f"0:{s}": {"uid": t[0], "kind": "ntag", "first_page": 4, "hex": t[2], "format": t[1], "ts": 1766534400}
                for s, t in sorted(self.tags.items()) if t[2]}

    def tag_api(self, path, method, body, query):
        rows = self.registry()
        fid = path.rsplit("/", 1)[1]
        row = next((r for r in rows if r[0]["id"] == fid), None)
        if path == "/api/tag-formats" and method == "GET":
            return 200, {"formats": [r[0] for r in rows], "capture_slots": list(self.captures()),
                         "capture_first": next(iter(sorted(self.captures(), key=lambda k: self.captures()[k]["format"] != "unknown")), "")}
        if path == "/api/tag-formats/test":
            o = body.get("format")
            data = body.get("hex") or self.captures().get(body.get("capture"), {}).get("hex", "")
            if not TAGS:
                return 503, {"detail": "ace_tag_formats.py is missing"}
            if o is None:
                hit = next((x for x in (TAGS.try_format(r[1], bytes.fromhex(data))[0] for r in rows) if x), None)
                problems = []
            else:
                hit, problems = TAGS.try_format(o, bytes.fromhex(data))
            return 200, {"matched": bool(hit), "format": (hit or {}).get("format"), "format_name": (hit or {}).get("format_name"),
                         "fields": hit or {}, "problems": problems, "problem_codes": codes_of(problems)}
        if path == "/api/tag-formats" and method == "POST":
            o = body.get("format")
            problems = TAGS.validate(o) if TAGS else []
            if problems:
                return 400, {"detail": {"problems": problems, "problem_codes": codes_of(problems)}}
            if o["id"] in self.formats and body.get("replace") is not True:
                return 409, {"detail": {"problems": [f"You already have a format with the id {o['id']}."],
                                        "problem_codes": [{"code": "exists", "values": {"id": o["id"]}}]}}
            self.formats[o["id"]] = o
            for s, (uid, fmt, data, info) in list(self.tags.items()):       # the kept tag data is read again
                hit = TAGS.try_format(o, bytes.fromhex(data))[0] if TAGS and data and fmt == "unknown" else None
                if hit:
                    self.tags[s] = (uid, o["id"], data, hit)
            self.seq += 1
            return 200, {"id": o["id"]}
        if not row:
            return 404, {"detail": "Unknown tag format."}
        if method == "GET":
            return 200, row[1]
        self.seq += 1
        if method == "PUT":
            (self.off.discard if body.get("enabled") else self.off.add)(fid)
        elif fid in self.formats:
            del self.formats[fid]
        else:
            return 400, {"detail": "A supplied format cannot be deleted. Switch it off instead."}
        return 200, {"ok": True}

    def library(self, query):
        words = (query.get("q") or "").lower().split()
        hits = [r for r in LIBRARY if all(w in " ".join(map(str, (r["brand"], r["material"], r["subtype"], r["name"], r["color"]))).lower() for w in words)]
        limit = int(query.get("limit") or 30)
        return {"total": len(hits), "rows": hits[:limit]}

    def spoolman_create(self, b):
        if self.q.get("spoolman") == "down":
            return 502, {"detail": "Spoolman does not answer."}
        if not b.get("density") and not re.match(r"(PLA|PETG|ABS|ASA|TPU|PC|PA)\b", b.get("material") or ""):
            return 400, {"detail": {"problems": ["Enter the density, there is no usual value for this material."],
                                    "problem_codes": [{"code": "density", "values": {}}]}}
        if b.get("remaining_g") == 0 and not b.get("weight_g"):
            return 400, {"detail": {"problems": ["Enter the weight of a full roll."], "problem_codes": [{"code": "full_weight", "values": {}}]}}
        if b.get("slot") is not None and b.get("uid") is not None and b["uid"] != self.tag_at(b.get("ace"), b["slot"]):
            return 409, {"detail": {"problems": ["The roll in this place has changed."], "problem_codes": [{"code": "slot_changed", "values": {}}]}}
        if not b.get("move") and self.taken(b.get("uid")):
            return self.taken(b.get("uid"))
        self.elsewhere.pop(b.get("uid"), None)
        smid = str(max([int(re.sub(r"\D", "", i)) for i in self.spools] or [0]) + 1)
        sid = "SM" + smid
        self.spools[sid] = dict(id=sid, spoolman_id=smid, label=b.get("name") or "", vendor=b.get("brand") or "", material=b.get("material") or "",
                                subtype=b.get("subtype") or "", color=b.get("color") or "", colors=b.get("colors") or [], sku=b.get("uid") or "",
                                weight_g=b.get("remaining_g") or b.get("weight_g") or 0)
        if b.get("slot") is not None:
            self.bind(f"{b.get('ace')}_{b['slot']}", sid)
        return 200, {"spoolman_id": smid, "id": sid, "bound": True, "filament_created": True, "warnings": []}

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
                          "color_rgb": None, "uid": "", "tag_format": "", "ident_src": "", "rfid_data": None, "source": src, "tag_info": None})
            slot, bound, tag = slots[-1], self.spools.get(self.binding.get(f"{i}_{s}")), self.tags.get(s) if i == 0 else None
            if tag:
                uid, fmt, _, info = tag
                known = info or {}
                color = "#" + known["color"].lower() if known.get("color") else ""
                slot.update(state="ready", raw=1, uid=uid, tag_format=fmt, tag_info=info, rfid=2 if info else 0, source="rfid" if info else "",
                            material=known.get("material", ""), brand=known.get("brand", ""), subtype=known.get("subtype", ""), color=color,
                            rfid_data=dict(material=known.get("material", ""), brand=known.get("brand", ""), subtype=known.get("subtype", ""), color=color, sku="") if info else None)
            elif bound and bound["sku"]:
                slot.update(uid=bound["sku"].split(",")[0], tag_format="tigertag" if len(bound["sku"]) > 12 else "bambu")
            if bound:
                slot.update(state="ready", raw=1, material=bound["material"], brand=bound["vendor"], subtype=bound["subtype"], source="spool",
                            ident_src="spool", color="#" + bound["color"].lower().lstrip("#") if bound["color"] else "")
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
            "mode": mode, "pickup_cleaning": False, "confirm_commands": False, "airprint_detection": True, "tangle_detection": True, "tangle_state": self.q.get("tangle") or "ready", "quad_replenish": False,
            "purge_matrix": True, "purge_scale": 100, "purge_custom": False, "purge_floor": 0, "purge_cap": 0,
            "preflight_max_copies": 1, "preflight_copies_strict": False, "tool_map": {}, "pa_sync": True, "remember_filament": False,
            "cut_heads": [], "eject_lock": [], "rc522": False, "devices": devices, "units_restart_needed": False,
            "driver_switches": drivers, "chain_switch": {"enabled": False, "active": False, "available": True, "chained_cables": 0},
            "locate_busy": False, "tag_write_format": "openspool", "tag_write_uid_sku": True,
            "tag_op": {"busy": False, "kind": "", "seq": 0, "result": {}}, "nozzle_keys": ["0.4_standard"], "quad_first": True,
            "auto_dry_masters": [0], "spools": self.spools, "spool_binding": self.binding, "head_tag_seen": {}, "head_tag_uid": {},
            "tag_formats": {"count": sum(r[0]["enabled"] for r in self.registry()), "user": len(self.formats),
                            "errors": sum(bool(r[0]["problems"]) for r in self.registry()), "seq": self.seq},
            "tag_capture_seq": len(self.captures()), "spoolman_url": "http://spoolman.example:7912" if self.q.get("spoolman") else "",
            "spoolman_auto": False, "spool_mode": "spoolman" if self.q.get("spoolman") else "local", "spoollink": False, "spoollink_agent": False, "ace_head": 3,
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
        if i in self.offline:
            return "offline"
        if i in self.chained:
            return "unsupported"
        if self.printer != "standby" or i in self.dry:
            return "busy"
        v = self.fw[i].lstrip("V")
        if i in self.gen1:
            return "current" if v == PRO else "can_update"
        num = tuple(int(x) for x in re.findall(r"\d+", v))
        want = tuple(int(x) for x in re.findall(r"\d+", TARGET))
        return "current" if v == TARGET else "newer" if num > want else "can_update"

    def fw_reason(self, i):
        st = self.fw_state(i)
        if st == "unsupported":
            return ("This unit is on an ACE 2 daisy chain. Connect the unit alone on its cable, "
                    "switch the daisy chain off under Devices and restart the firmware.")
        if st == "offline":
            return "This unit is not connected."
        if st != "busy":
            return ""
        return "A print is running." if self.printer != "standby" else "The dryer of this unit is on. Stop it first."

    def fw_auto(self):
        return {"target": TARGET, "stock": STOCK, "source_ready": False, "pro_ready": False, "running": self.flashing(), "note": "",
                "units": [{"ace": i, "kind": "acepro" if i in self.gen1 else "ace2", "target": PRO if i in self.gen1 else TARGET, "model": "Anycubic Color Engine Pro" if i in self.gen1 else "ACE 2 Pro",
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
            version = PRO if a in self.gen1 else version
            self.fw[a] = version if a in self.gen1 else "V" + version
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
KEYS = ("n", "gen1", "offline", "dry", "old", "new", "place", "print", "mode", "fail", "chained", "fw", "noapi", "noimg", "idle", "head", "load", "empty", "spools", "newtag",
        "spoolman", "held", "conflict", "badformat", "lang", "id")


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


def api(sc, path, method, body, query=None):
    """(status, json) of one request; unknown reads give {} and unknown writes ok."""
    query = query or {}
    if path.startswith("/api/tag-formats"):
        return sc.tag_api(path, method, body or {}, query)
    if path == "/api/tags/capture":
        cap = sc.captures().get(f"{query.get('ace')}:{query.get('slot')}")
        return (200, cap) if cap else (404, {"detail": "no tag data"})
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
                                            "gen1_versions": [], "ace2k_versions": [], "open_releases": [],
                                            "pro_releases": [{"version": PRO, "tag": PRO}]},
            "/api/filament-library": lambda: sc.library(query),
            "/api/spoolman/ping": lambda: {"ok": True, "version": "0.27.1"} if sc.q.get("spoolman") == "1" else {"ok": False, "reason": "no answer"},
            "/api/spoolman/status": lambda: {"ok": True, "version": "0.27.1", "tag_store": "native", "tag_conflicts": sc.conflicts()},
            "/api/spoolman/tag": lambda: sc.elsewhere.get(query.get("uid"), {"spool_id": None, "archived": False}),
            "/api/spoolman/search": lambda: {"rows": [r for r in [
                {"spoolman_id": "52", "name": "Galaxy Black", "vendor": "Prusament", "material": "PETG", "color": "1B1B1B", "weight_g": 640},
                {"spoolman_id": "53", "name": "Orange", "vendor": "Polymaker", "material": "PLA", "color": "E67E22", "weight_g": 1000}]
                if (query.get("q") or "").lower() in " ".join((r["name"], r["vendor"], r["material"])).lower()]},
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
    if path == "/api/macro":
        args = body.get("args") or {}
        if body.get("name") == "ACE_SPOOL_TAG" and sc.q.get("spoolman"):
            if args.get("ADD") and str(args.get("MOVE", "")) != "1" and sc.taken(args["ADD"]):
                return sc.taken(args["ADD"])
            sc.elsewhere.pop(args.get("ADD"), None)
        ok, msg = sc.macro(body.get("name", ""), args)
        return (200, {"ok": True, "result": msg}) if ok else (400, {"detail": msg})
    if path == "/api/spoolman/create":
        return sc.spoolman_create(body)
    if path == "/api/spoolman/adopt":
        smid = str(body.get("spoolman_id"))
        sc.spools["SM" + smid] = dict(id="SM" + smid, spoolman_id=smid, label="Spool " + smid, vendor="Polymaker", material="PLA", subtype="",
                                      color="E67E22", sku="", weight_g=1000)
        return 200, {"id": "SM" + smid}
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
        path = re.sub(r"^/multiace(pro)?(?=/|$)", "", u.path) or "/"
        if path == "/ws":
            return self.websocket()
        if path.startswith("/api/"):
            return self.send(*api(scene(self.key()), path, "GET", None, {k: v[0] for k, v in parse_qs(u.query).items()}))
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
        path = re.sub(r"^/multiace(pro)?(?=/|$)", "", path) or "/"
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
