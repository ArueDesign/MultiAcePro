"""The shipped filament library, its search, and the script that builds it."""
import asyncio
import contextlib
import gzip
import importlib.util
import io
import json
import os
import time
import tracemalloc
import unittest

import fakes
from fakes import call, main

lib = main.filament_library
FIELDS = {"id", "brand", "material", "subtype", "name", "color", "colors",
          "min_temp", "max_temp", "bed_min_temp", "bed_max_temp", "density",
          "diameter_mm", "weight_g", "spool_g"}


def search(q, **kw):
    code, out = asyncio.run(call("GET", "/filament-library",
                                 params={"q": q, **kw}))
    assert code == 200, out
    return out


class Library(unittest.TestCase):
    def test_shape_and_limits(self):
        out = search("")
        self.assertGreater(out["total"], 8000)
        self.assertEqual(len(out["rows"]), 30)
        for r in search("pla", limit=100)["rows"]:
            self.assertEqual(set(r), FIELDS)
            self.assertEqual(r["diameter_mm"], 1.75)
            self.assertEqual(r["color"], (r["colors"] or [""])[0])
        self.assertEqual(len(search("pla", limit=99999)["rows"]), 100)
        for n in (0, -5):
            self.assertLessEqual(len(search("pla", limit=n)["rows"]), 1)

    def test_several_words_in_any_order(self):
        a, b = search("overture petg black"), search("BLACK  overture petg")
        self.assertGreater(a["total"], 0)
        self.assertEqual(a["total"], b["total"])
        for r in a["rows"]:
            self.assertEqual((r["brand"], r["material"]),
                             ("Overture", "PETG"))
        self.assertEqual(search("overture nosuchword")["total"], 0)

    def test_odd_queries(self):
        for q in ("\t", "[", "\\", "\"", "é", "x" * 5000, "a " * 500, "~",
                  "#ff0000", "%", "\n"):
            search(q)

    def test_get(self):
        row = search("polymaker matte pla")["rows"][0]
        self.assertEqual(lib.get(row["id"])["name"], row["name"])
        self.assertIsNone(lib.get("no-such-id"))
        self.assertIsNone(lib.get(""))
        self.assertAlmostEqual(lib.density_of("PLA"), 1.24, 2)
        self.assertIsNone(lib.density_of("UNOBTAINIUM"))

    def test_density_of_a_variant(self):
        known = lib._load()["head"]["density"]
        for name, of in (
                ("PLA+", "PLA"), ("ASA+", "ASA"), ("PAHT", "PA"),
                ("PLA-AERO", "PLA"), ("PETG-ESD", "PETG"), ("Nylon", "PA"),
                ("PA66", "PA"), ("PA11", "PA"), ("rPLA", "PLA"),
                ("PC-FR", "PC"), ("TPU95A", "TPU"), ("TPU 95A", "TPU"),
                ("PA6-GF30", "PA6-GF"), ("PA66-CF", "PA-CF"),
                ("PAHT-CF15", "PAHT-CF"), ("PETG HF", "PETG"),
                ("HT-PLA", "PLA"), ("PLA Silk", "PLA"), ("pla_cf", "PLA-CF"),
                ("PLA", "PLA"), ("PVDF+GRAPHENE", "PVDF+GRAPHENE")):
            self.assertEqual(lib.density_of(name), known[of], name)
        for name in ("PCL", "NEWSTUFF", "", None, "+", "PETG Tungsten",
                     "PLA-COPPER", "R", "95A"):
            self.assertIsNone(lib.density_of(name), name)

    def test_source_and_licence_are_in_the_file(self):
        with gzip.open(os.path.join(fakes.BACKEND,
                                    "filament_library.txt.gz")) as f:
            head = json.loads(f.readline())
        self.assertIn("SpoolmanDB", head["source"])
        self.assertEqual(head["license"], "MIT")
        self.assertIn("Copyright (c) 2024 Donkie", head["license_text"])
        self.assertEqual(head["count"], search("")["total"])

    def test_values_are_plausible(self):
        with gzip.open(os.path.join(fakes.BACKEND,
                                    "filament_library.txt.gz"), "rt") as f:
            head = json.loads(f.readline())
            ids = set()
            for line in f:
                r = dict(zip(head["fields"], json.loads(
                    line.split("\t", 1)[1])))
                self.assertNotIn(r["id"], ids)
                ids.add(r["id"])
                self.assertTrue(r["brand"] and r["material"])
                self.assertEqual(r["material"], r["material"].upper())
                for low, high, top in (("min_temp", "max_temp", 500),
                                       ("bed_min_temp", "bed_max_temp", 200)):
                    if r[low] is not None and r[high] is not None:
                        self.assertLessEqual(r[low], r[high], r["id"])
                        self.assertLessEqual(r[high], top, r["id"])
                for c in r["colors"]:
                    self.assertRegex(c, r"^[0-9A-F]{6}$")

    def test_missing_or_damaged_file(self):
        path = [k for k, v in vars(lib).items()
                if str(v).endswith("filament_library.txt.gz")]
        self.assertEqual(len(path), 1, path)
        old = getattr(lib, path[0])
        bad = os.path.join(fakes.TMP, "bad.gz")
        with open(bad, "wb") as f:
            f.write(gzip.compress(b"x" * 1000)[:20])
        for p in (bad, bad + ".none"):
            fresh = _fresh()
            setattr(fresh, path[0], type(old)(p))
            main.filament_library, keep = fresh, main.filament_library
            try:
                code, out = asyncio.run(call("GET", "/filament-library?q=a"))
                self.assertEqual(code, 503)
                self.assertIn("library", out["detail"])
            finally:
                main.filament_library = keep

    def test_time_and_memory(self):
        fresh = _fresh()
        tracemalloc.start()
        fresh.search("pla", 30)
        held, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertLess(held, 4e6)
        self.assertLess(peak, 8e6)
        start = time.perf_counter()
        for _ in range(10):
            fresh.search("e", 30)
        self.assertLess((time.perf_counter() - start) / 10, 0.1)
        print("\nlibrary: %.2f MB held, %.2f MB peak" % (held / 1e6,
                                                         peak / 1e6))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fresh():
    return _load("fl_fresh", os.path.join(fakes.BACKEND,
                                          "filament_library.py"))


class Builder(unittest.TestCase):
    def build(self, rows):
        src, out = (os.path.join(fakes.TMP, n) for n in ("in.json", "o.gz"))
        with open(src, "w") as f:
            json.dump(rows, f)
        script = os.path.join(fakes.REPO, "scripts",
                              "build-filament-library.py")
        import subprocess
        import sys
        r = subprocess.run([sys.executable, "-B", script, "--input", src,
                            "--output", out, "--date", "2026-12-24"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, "rb") as f:
            raw = f.read()
        lines = gzip.decompress(raw).decode().splitlines()
        names = json.loads(lines[0])["fields"]
        return raw, [dict(zip(names, json.loads(ln.split("\t", 1)[1])))
                     for ln in lines[1:]]

    def test_build(self):
        base = {"id": "x_pla_a", "manufacturer": "X", "name": "Matte Red",
                "material": "PLA+", "density": 1.24, "weight": 1000,
                "spool_weight": 200, "diameter": 1.75, "color_hex": "ff0000",
                "extruder_temp": None, "bed_temp": 60,
                "extruder_temp_range": [190, 230]}
        rows = [base, {**base, "id": "x_pla_b", "diameter": 2.85}]
        raw, out = self.build(rows)
        self.assertEqual(raw, self.build(rows)[0])      # reproducible
        self.assertEqual(len(out), 1)
        r = out[0]
        self.assertEqual((r["material"], r["colors"], r["min_temp"],
                          r["max_temp"], r["weight_g"], r["spool_g"]),
                         ("PLA", ["FF0000"], 190, 230, 1000, 200))
        self.assertTrue(r["subtype"])


if __name__ == "__main__":
    unittest.main()
