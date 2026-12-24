"""The brands added to the slot menu (filament_extra.json)."""
import asyncio
import json
import os
import unittest

import fakes
from fakes import main



class Brands(unittest.TestCase):
    def setUp(self):
        self.path = main._FIL_BRANDS_FILE
        main._fil_brands_cache.clear()

    def tearDown(self):
        main._FIL_BRANDS_FILE = self.path
        main._fil_brands_cache.clear()

    def use(self, text):
        p = main.Path(fakes.TMP) / "brands.json"
        p.write_text(text)
        main._FIL_BRANDS_FILE = p
        main._fil_brands_cache.clear()

    def menu(self):
        async def job():
            async with fakes.client() as c:
                return (await c.get("/api/materials")).json()
        return asyncio.run(job())

    def test_shipped_file(self):
        with open(os.path.join(fakes.BACKEND, "filament_extra.json"),
                  encoding="utf-8") as f:
            brands = json.load(f)["brands"]
        for need in ("Bambu Lab", "Overture"):
            self.assertIn(need, brands)
        for brand, mats in brands.items():
            self.assertEqual(brand, brand.strip())
            for mat, subs in mats.items():
                self.assertEqual(mat, mat.upper())
                self.assertEqual(len({s.lower() for s in subs}), len(subs))
                self.assertNotIn("basic", [s.lower() for s in subs])

    def test_menu(self):
        db = self.menu()["db"]
        self.assertIn("Matte", db["PLA"]["Bambu Lab"])
        self.assertIn("Overture", db["PETG"])
        self.assertIn("Generic", db["PLA"])

    def test_merge(self):
        self.use(json.dumps({"brands": {
            "polymaker": {"PLA": ["polylite", "New"]},
            "Other": {"PLA": [], "UNOBTAINIUM": ["x"]}}}))
        db = {"PLA": {"Polymaker": ["PolyLite"], "Generic": []}}
        out = main._with_extra_brands(db)
        self.assertEqual(out, {"PLA": {"Polymaker": ["PolyLite", "New"],
                                       "Generic": [], "Other": []}})
        self.assertEqual(db, {"PLA": {"Polymaker": ["PolyLite"],
                                      "Generic": []}})

    def test_bad_file(self):
        for text in ("", "[]", "{}", '{"brands": []}', '{"brands": {"a": 1}}'):
            self.use(text)
            db = self.menu()["db"]
            self.assertIn("Generic", db["PLA"])
            self.assertNotIn("Overture", db["PLA"])
        main._FIL_BRANDS_FILE = main.Path(fakes.TMP) / "none.json"
        self.assertIn("PLA", self.menu()["db"])


if __name__ == "__main__":
    unittest.main()
