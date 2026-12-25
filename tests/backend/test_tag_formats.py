"""Tag format files, raw tag data and /api/state, with the real decoder."""
import asyncio
import json
import os
import re
import shutil
import stat
import sys
import time
import unittest
from pathlib import Path

import fakes
from fakes import World, call, main

USER = Path(main.TAG_FORMAT_DIR)
CAPTURES = Path(main.TAG_CAPTURE_FILE)


def ndef(kind, payload):
    """User memory (page 4 on) with one short well-known record."""
    rec = bytes([0xD1, 1, len(payload)]) + kind + payload
    return (bytes([3, len(rec)]) + rec + b"\xfe").ljust(64, b"\0")


TEXT = ndef(b"T", b"\x02enSPOOL:42\nFILAMENT:7")
MINE = {"schema": "tagformat/1", "id": "my-tags", "name": "My tags",
        "match": {"ndef": {"text": r"^MINE:(?P<material>[A-Z]+),"
                                   r"(?P<color>[0-9A-F]{6})$"}}}
MINE_TAG = ndef(b"T", b"\x02enMINE:PETG,FF8000")


class Case(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(USER, True)
        CAPTURES.parent.mkdir(parents=True, exist_ok=True)
        CAPTURES.unlink(missing_ok=True)
        self.w = World()
        self.w.__enter__()
        self.addCleanup(self.w.__exit__)
        self.gcode = self.w.printer.gcode

    def req(self, method, path, body=None, **kw):
        return asyncio.run(call(method, path, body, **kw))

    def ok(self, method, path, body=None, **kw):
        code, out = self.req(method, path, body, **kw)
        self.assertEqual(code, 200, out)
        return out

    def row(self, fid, source="user"):
        return next((f for f in self.ok("GET", "/tag-formats")["formats"]
                     if (f["id"], f["source"]) == (fid, source)), None)

    def save(self, **kw):
        return self.ok("POST", "/tag-formats", {"format": {**MINE, **kw},
                                                "replace": True})


class Formats(Case):
    def test_shipped_list(self):
        out = self.ok("GET", "/tag-formats")
        self.assertEqual(set(out), {"formats", "capture_slots",
                                    "capture_first"})
        ids = [f["id"] for f in out["formats"]]
        self.assertLessEqual({"tigertag", "elegoo", "qidi", "spoolease",
                              "nfc2klipper", "json-generic"}, set(ids))
        for f in out["formats"]:
            self.assertEqual(set(f), {"id", "name", "spec", "source",
                                          "problem_codes",
                                      "enabled", "file", "replaces",
                                      "problems"})
            self.assertEqual((f["source"], f["enabled"], f["problems"]),
                             ("builtin", True, []), f["id"])
            self.assertNotIn("/", f["file"])

    def test_life_of_a_format(self):
        self.assertEqual(self.save(), {"id": "my-tags", "reloaded": True})
        self.assertEqual(self.gcode, ["ACE_TAG_FORMATS_RELOAD"])
        path = USER / "my-tags.json"
        self.assertEqual(json.loads(path.read_text()), MINE)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
        self.assertEqual(self.ok("GET", "/tag-formats/my-tags"), MINE)
        self.assertEqual(self.row("my-tags")["file"], "my-tags.json")

        self.ok("PUT", "/tag-formats/my-tags", {"enabled": False})
        self.assertEqual(json.loads((USER / "disabled.json").read_text()),
                         ["my-tags"])
        self.assertFalse(self.row("my-tags")["enabled"])
        self.ok("PUT", "/tag-formats/my-tags", {"enabled": True})
        self.assertTrue(self.row("my-tags")["enabled"])

        self.save(name="New name")
        self.assertEqual(self.row("my-tags")["name"], "New name")
        self.ok("PUT", "/tag-formats/my-tags", {"enabled": False})
        self.ok("DELETE", "/tag-formats/my-tags")
        self.assertIsNone(self.row("my-tags"))
        self.assertEqual(json.loads((USER / "disabled.json").read_text()), [])
        self.assertEqual(self.gcode, ["ACE_TAG_FORMATS_RELOAD"] * 6)
        self.assertEqual([p.name for p in USER.iterdir()], ["disabled.json"])

    def test_another_format_with_this_id(self):
        """Only replaced when the page says so."""
        self.save()
        for body in ({}, {"replace": False}, {"replace": "yes"}):
            code, out = self.req("POST", "/tag-formats", {
                "format": {**MINE, "name": "Other"}, **body})
            self.assertEqual(code, 409)
            self.assertEqual(out["detail"]["problem_codes"], [
                {"code": "exists", "values": {"id": "my-tags"}}])
        self.assertEqual(self.row("my-tags")["name"], "My tags")
        self.save(name="Other")
        self.assertEqual(self.row("my-tags")["name"], "Other")

    def test_own_format_replaces_a_shipped_one(self):
        self.save(id="tigertag")
        self.assertIs(self.row("tigertag")["replaces"], True)
        self.assertIsNone(self.row("tigertag", "builtin"))      # hidden
        self.assertEqual(self.ok("GET", "/tag-formats/tigertag")["name"],
                         "My tags")
        self.ok("DELETE", "/tag-formats/tigertag")
        self.assertIsNone(self.row("tigertag"))
        self.assertTrue(self.row("tigertag", "builtin")["enabled"])

    def test_shipped_formats_can_only_be_switched(self):
        code, out = self.req("DELETE", "/tag-formats/elegoo")
        self.assertEqual(code, 400)
        self.assertIn("Switch it off", out["detail"]["problems"][0])
        self.ok("PUT", "/tag-formats/elegoo", {"enabled": False})
        self.assertFalse(self.row("elegoo", "builtin")["enabled"])

    def test_problems(self):
        for body in (
                {"format": {**MINE, "id": "../../evil"}},
                {"format": {**MINE, "id": "disabled"}},
                {"format": {**MINE, "id": "Upper"}},
                {"format": {**MINE, "id": "a\n"}},
                {"format": {**MINE, "schema": "other"}},
                {"format": {**MINE, "match": {"ndef": {
                    "text": "(a+)+(?P<material>b)"}}}},
                {"format": {k: v for k, v in MINE.items() if k != "match"}},
                {"format": "text"}, {"format": None}, {}):
            code, out = self.req("POST", "/tag-formats", body)
            self.assertEqual(code, 400, body)
            self.assertTrue(out["detail"]["problems"], body)
            self.assertTrue(all(isinstance(p, str)
                                for p in out["detail"]["problems"]))
            self.assertEqual(len(out["detail"]["problem_codes"]),
                             len(out["detail"]["problems"]))
        self.assertFalse(USER.exists())
        self.assertEqual(self.gcode, [])

    def test_problem_codes(self):
        """What the page needs to say a problem in its own language."""
        _, out = self.req("POST", "/tag-formats", {"format": {
            **MINE, "id": "Upper", "fields": {
                "material": {"at": -1, "type": "text", "len": 4}}}})
        self.assertEqual(out["detail"]["problem_codes"], [
            {"code": "id", "values": {}},
            None,       # a rare one: the page shows the English text
            {"code": "at", "values": {"where": "fields.material",
                                      "max": "1024"}}])
        out = self.ok("POST", "/tag-formats/test",
                      {"hex": "AABB", "format": {**MINE, "name": ""}})
        self.assertEqual(out["problem_codes"], [
            {"code": "name", "values": {}}])
        USER.mkdir(parents=True, exist_ok=True)
        (USER / "x.json").write_text(json.dumps({**MINE, "name": ""}))
        self.assertEqual(
            next(f for f in self.ok("GET", "/tag-formats")["formats"]
                 if f["file"] == "x.json")["problem_codes"],
            [{"code": "name", "values": {}}])

    def test_every_problem_code_is_translated(self):
        """Same names in braces, or the page shows a hole."""
        root = Path(fakes.REPO) / "multiace"
        pat = re.compile(r'(?:Problem|Coded|_regex_problem)\(\s*'
                         r'(?:self, )?"([a-z_]+)",')
        found = set()
        for f in ("klipper/extras/ace_tag_formats.py",
                  "web/backend/tag_formats_store.py"):
            text = (root / f).read_text(encoding="utf-8").replace("'", '"')
            found |= set(pat.findall(text))
        text = (root / "web/backend/main.py").read_text(encoding="utf-8")
        found |= set(re.findall(r'_problem\(\s*\d+,\s*"([a-z_]+)"', text))
        self.assertGreater(len(found), 20)
        tags = {lang: json.loads((root / "i18n" / (lang + ".json")).read_text(
            encoding="utf-8"))["ui"]["tags"] for lang in
            ("en", "de", "tr", "zh")}
        for code in sorted(found):
            names = set(re.findall(r"\{(\w+)\}", tags["en"]["p_" + code]))
            for lang, texts in tags.items():
                self.assertIn("p_" + code, texts, lang)
                self.assertEqual(set(re.findall(
                    r"\{(\w+)\}", texts["p_" + code])), names, (lang, code))
        self.assertEqual({k for k in tags["en"] if k.startswith("p_")},
                         {"p_" + c for c in found})

    def test_ids_never_become_paths(self):
        secret = USER.parent / "secret.json"
        USER.mkdir(parents=True)
        secret.write_text(json.dumps(MINE))
        for fid in ("..%2Fsecret", "%2e%2e%2fsecret", "..", "disabled",
                    "secret.json", "%00", "x" * 300):
            for method, body in (("GET", None), ("DELETE", None),
                                 ("PUT", {"enabled": False})):
                code, _ = self.req(method, "/tag-formats/" + fid, body)
                self.assertIn(code, (404, 405), (method, fid))
        self.assertTrue(secret.exists())
        self.assertEqual(list(USER.iterdir()), [])

    def test_large_and_broken_bodies(self):
        code, _ = self.req("POST", "/tag-formats",
                           {"format": {**MINE, "name": "x" * 70000}})
        self.assertEqual(code, 413)
        code, _ = self.req("POST", "/tag-formats",
                           {"format": {**MINE, "note": "x" * 40000}})
        self.assertEqual(code, 400)
        for raw in (b"{", b"[1]", b"\xff\xfe", b"[" * 60000):
            code, _ = self.req("POST", "/tag-formats", content=raw)
            self.assertEqual(code, 400)
        code, _ = self.req("PUT", "/tag-formats/elegoo", {"enabled": "no"})
        self.assertEqual(code, 400)

    def test_number_of_own_formats(self):
        USER.mkdir(parents=True)
        for i in range(64):
            (USER / ("f%d.json" % i)).write_text(
                json.dumps({**MINE, "id": "f%d" % i}))
        code, out = self.req("POST", "/tag-formats", {"format": MINE})
        self.assertEqual(code, 400)
        self.assertIn("64", out["detail"]["problems"][0])
        self.save(id="f3", name="Changed")          # an existing one is fine

    def test_damaged_file_is_listed_and_can_go(self):
        USER.mkdir(parents=True)
        (USER / "broken.json").write_text("{ no")
        row = self.row("broken")
        self.assertTrue(row and row["problems"])
        self.assertEqual(self.req("GET", "/tag-formats/broken")[0], 422)
        self.ok("DELETE", "/tag-formats/broken")
        self.assertFalse((USER / "broken.json").exists())

    def test_file_under_another_name(self):
        USER.mkdir(parents=True)
        (USER / "copied by hand.json").write_text(json.dumps(MINE))
        self.save(name="Changed")
        self.assertEqual([p.name for p in USER.iterdir()], ["my-tags.json"])

    def test_foreign_page_is_refused(self):
        code, _ = self.req("POST", "/tag-formats", {"format": MINE},
                           headers={"origin": "http://evil.example"})
        self.assertEqual(code, 403)
        self.assertFalse(USER.exists())

    def test_klipper_without_the_command(self):
        self.w.printer.fail = "ACE_TAG_FORMATS_RELOAD"
        self.assertEqual(self.save(), {"id": "my-tags", "reloaded": False})
        self.assertTrue((USER / "my-tags.json").exists())

    def test_without_decoder(self):
        paths = main._tag_store.decoder_paths
        main._tag_store.decoder_paths = [Path(fakes.TMP, "none.py")]
        try:
            for method, path, body in (
                    ("GET", "/tag-formats", None),
                    ("GET", "/tag-formats/elegoo", None),
                    ("POST", "/tag-formats", {"format": MINE}),
                    ("PUT", "/tag-formats/elegoo", {"enabled": False}),
                    ("POST", "/tag-formats/test", {"hex": "00" * 16})):
                code, out = self.req(method, path, body)
                self.assertEqual(code, 503, path)
                self.assertIn("ace_tag_formats.py", out["detail"])
        finally:
            main._tag_store.decoder_paths = paths

    def test_no_cache_next_to_the_decoder(self):
        # In a copy: the folder in the repository may have a cache of its own.
        folder = Path(fakes.TMP, "decoder")
        shutil.copytree(Path(fakes.DECODER).parent, folder,
                        ignore=shutil.ignore_patterns("__pycache__"))
        store = main._tag_store
        paths, store.decoder_paths = store.decoder_paths, [
            folder / Path(fakes.DECODER).name]
        before = sys.dont_write_bytecode
        sys.dont_write_bytecode = False
        try:
            self.ok("GET", "/tag-formats")
        finally:
            sys.dont_write_bytecode = before
            store.decoder_paths = paths
        self.assertFalse((folder / "__pycache__").exists())


class Try(Case):
    def try_(self, **body):
        out = self.ok("POST", "/tag-formats/test", body)
        self.assertEqual(set(out), {"matched", "format", "format_name",
                                    "problem_codes",
                                    "fields", "problems"})
        return out

    def test_pasted_data(self):
        for text in (TEXT.hex(), TEXT.hex(" ").upper(), TEXT.hex(":"),
                     "\n".join("0x%02X," % b for b in TEXT)):
            out = self.try_(hex=text)
            self.assertEqual((out["matched"], out["format"], out["fields"]),
                             (True, "nfc2klipper", {"spool_id": 42}))

    def test_whole_dump_from_page_0(self):
        uid = bytes.fromhex("04A1B2C3D4E5F6")
        head = uid[:3] + bytes([0x88 ^ uid[0] ^ uid[1] ^ uid[2]]) + uid[3:]
        head += bytes([uid[3] ^ uid[4] ^ uid[5] ^ uid[6]]) + bytes(7)
        self.assertEqual(len(head), 16)
        self.assertEqual(self.try_(hex=(head + TEXT).hex())["format"],
                         "nfc2klipper")

    def test_unsaved_format(self):
        out = self.try_(format=MINE, hex=MINE_TAG.hex())
        self.assertEqual(out, {
            "matched": True, "format": "my-tags", "format_name": "My tags",
            "fields": {"material": "PETG", "color": "FF8000",
                       "colors": ["FF8000"]}, "problems": [],
            "problem_codes": []})
        self.assertFalse(self.try_(format=MINE, hex=TEXT.hex())["matched"])
        self.assertFalse(self.try_(hex=MINE_TAG.hex())["matched"])
        out = self.try_(format={**MINE, "id": "No"}, hex=MINE_TAG.hex())
        self.assertTrue(out["problems"] and not out["matched"])
        self.assertFalse(USER.exists())
        self.assertEqual(self.gcode, [])

    def test_captures(self):
        CAPTURES.write_text(json.dumps({
            "0:2": {"uid": "04AA", "kind": "ntag", "first_page": 4,
                    "hex": TEXT.hex(), "format": "nfc2klipper", "ts": 1},
            "10:0": {"uid": "04BB", "kind": "ntag", "first_page": 4,
                     "hex": "zz", "format": "", "ts": 1},
            "bad": {"hex": "00"}, "0:3": 5}))
        out = self.ok("GET", "/tag-formats")
        self.assertEqual((out["capture_slots"], out["capture_first"]),
                         (["0:2", "10:0"], "10:0"))
        self.assertEqual(self.ok("GET", "/tags/capture?ace=0&slot=2")["uid"],
                         "04AA")
        self.assertEqual(self.try_(capture="0:2")["fields"],
                         {"spool_id": 42})
        self.assertFalse(self.try_(capture="10:0")["matched"])
        self.assertEqual(self.req("GET", "/tags/capture?ace=0&slot=1")[0],
                         404)
        self.assertEqual(self.req("POST", "/tag-formats/test",
                                  {"capture": "0:1"})[0], 404)

    def test_which_capture_comes_first(self):
        """The newest tag no format reads, then the newest at all."""
        def first(**rows):
            CAPTURES.write_text(json.dumps({k.replace("_", ":")[1:]: {
                "hex": "00", "format": f, "ts": ts}
                for k, (f, ts) in rows.items()}))
            return self.ok("GET", "/tag-formats")["capture_first"]
        self.assertEqual(first(s0_0=("elegoo", 9), s0_1=("unknown", 3),
                               s1_2=("ntag", 5), s0_3=("unknown", 1)), "1:2")
        self.assertEqual(first(s0_0=("elegoo", 2), s0_1=("bambu", 3)), "0:1")
        self.assertEqual(first(s0_0=("elegoo", "x"), s0_1=("bambu", 3)),
                         "0:1")
        self.assertEqual(first(), "")

    def test_missing_or_damaged_capture_file(self):
        for text in (None, "", "{", "[]", "null"):
            if text is not None:
                CAPTURES.write_text(text)
            self.assertEqual(self.ok("GET", "/tag-formats")["capture_slots"],
                             [])
            self.assertEqual(
                self.req("GET", "/tags/capture?ace=0&slot=0")[0], 404)

    def test_bad_input(self):
        for body in ({}, {"hex": "xyz"}, {"hex": "123"}, {"hex": "00" * 5000},
                     {"hex": ""}, {"format": MINE}):
            code, out = self.req("POST", "/tag-formats/test", body)
            self.assertEqual(code, 400, body)
            self.assertTrue(out["detail"]["problems"])

    def test_slow_regexes(self):
        """Refused or quick: a pattern of the user must not hold a thread."""
        subject = ndef(b"T", b"\x02en" + b"a" * 120)
        for rx in ("(a+)+(?P<material>b)", "(a|a)*(?P<material>b)",
                   "(a|aa)+(?P<material>b)", "a*a*a*a*a*a*(?P<material>b)",
                   ".*.*.*.*(?P<material>b)", "(?P<material>a+)+b",
                   "(a{1,60}){1,60}(?P<material>b)"):
            start = time.monotonic()
            self.try_(format={**MINE, "match": {"ndef": {"text": rx}}},
                      hex=subject.hex())
            self.assertLess(time.monotonic() - start, 1.0, rx)


class Dumps(Case):
    """Reads of real tags. They are not in this repo: MULTIACE_TAG_DUMPS is
    test/tags of github.com/suchmememanyskill/OpenRFID."""

    def test_real_tags(self):
        root = os.environ.get("MULTIACE_TAG_DUMPS")
        if not root:
            self.skipTest("MULTIACE_TAG_DUMPS is not set")
        for folder, fid, material in (
                ("Elegoo", "elegoo", "PLA"),
                ("Tigertag", "tigertag", None),
                ("SpoolEase", "spoolease", None)):
            files = sorted(Path(root, folder).glob("*.bin"))
            self.assertTrue(files, folder)
            for f in files:
                with self.subTest(f.name):
                    out = self.ok("POST", "/tag-formats/test",
                                  {"hex": f.read_bytes().hex()})
                    self.assertEqual(out["format"], fid, out)
                    self.assertTrue(out["fields"]["material"])
                    if material:
                        self.assertEqual(out["fields"]["material"], material)


class State(Case):
    def test_new_fields_pass_through(self):
        p = self.w.printer
        info = {"format_name": "TigerTag", "min_temp": 190, "max_temp": 230}
        p.slots[0].update(material="PLA", uid="04AABBCC", tag_info=info,
                          tag_format="tigertag", color=[1, 2, 3])
        p.slots[1].update(tag_info="nonsense")
        p.ace.update(tag_formats={"count": 11, "user": 1, "errors": 0,
                                  "seq": 4}, tag_capture_seq=7)
        st = self.ok("GET", "/state")
        slots = st["aces"][0]["slots"]
        self.assertEqual((slots[0]["tag_info"], slots[0]["tag_format"]),
                         (info, "tigertag"))
        self.assertIsNone(slots[1]["tag_info"])
        self.assertIsNone(slots[2]["tag_info"])
        self.assertEqual(st["tag_formats"], p.ace["tag_formats"])
        self.assertEqual(st["tag_capture_seq"], 7)

    def test_klipper_module_without_them(self):
        st = self.ok("GET", "/state")
        self.assertEqual(st["tag_formats"],
                         {"count": 0, "user": 0, "errors": 0, "seq": 0})
        self.assertEqual(st["tag_capture_seq"], 0)


if __name__ == "__main__":
    unittest.main()
