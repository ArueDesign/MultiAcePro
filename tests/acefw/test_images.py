"""The firmware files: rebuild of the stock image, the patch, the checks.
Real images are optional: set MULTIACE_ACEFW_DIR to a folder that holds
ACE2-Open-V1.1.61O-baseline.bin (and ACE2_V1.1.31_20260306.bin)."""
import hashlib
import os
import unittest

import fakes
from fakes import SPEC, auto, ota

PINNED = {auto.BASELINE: ("0165af91eab3c0b38768b78da8dc0974", 79660),
          auto.STOCK: ("79fb22e7914bae1dc75ac91b30739c19", 71592),
          auto.OPEN: ("0426c316ab6cac90bc2b334293c4bcba", 79582)}


class Pins(unittest.TestCase):
    def test_the_checked_values(self):
        for ver, (md5, size) in PINNED.items():
            e = fakes.REAL_KNOWN[ver]
            self.assertEqual((e["md5"], e["size"]), (md5, size), ver)
        self.assertEqual(SPEC["base_md5"], PINNED[auto.STOCK][0])
        self.assertEqual(ota.PATCH_TARGET, auto.OPEN)

    def test_no_firmware_in_the_repo(self):
        for root, dirs, files in os.walk(fakes.REPO):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                self.assertFalse(name.endswith((".bin", ".swu")), name)


class Rebuild(unittest.TestCase):
    def setUp(self):
        fakes.use_synthetic()

    def test_round_trip(self):
        stock = auto.rebuild_stock(fakes.BASELINE)
        self.assertEqual(stock, fakes.STOCK)
        out = auto.build_open(stock)
        self.assertEqual(hashlib.md5(out).hexdigest(),
                         ota.KNOWN_FIRMWARE[auto.OPEN]["md5"])

    def test_every_changed_place_is_checked(self):
        """The source md5 is made to match a damaged file; the byte check
        at each place must still refuse it."""
        sites = [s[0] for s in auto.RESTORE] + [
            h["file_offset"] for h in SPEC["hooks"]]
        for off in sites:
            bad = bytearray(fakes.BASELINE)
            bad[off] ^= 1
            ota.KNOWN_FIRMWARE[auto.BASELINE].update(
                md5=hashlib.md5(bad).hexdigest(), crc=ota.crc16_kermit(bad))
            with self.assertRaisesRegex(auto.AutoError, "0x%X" % off):
                auto.rebuild_stock(bytes(bad))

    def test_wrong_result_is_refused(self):
        """A difference outside the known places: only the md5 sees it."""
        bad = bytearray(fakes.BASELINE)
        bad[100] ^= 1
        ota.KNOWN_FIRMWARE[auto.BASELINE].update(
            md5=hashlib.md5(bad).hexdigest(), crc=ota.crc16_kermit(bad))
        with self.assertRaisesRegex(auto.AutoError, "rebuilt.*wrong md5"):
            auto.rebuild_stock(bytes(bad))

    def test_wrong_source(self):
        for data in (b"", b"<html>", fakes.BASELINE[:-1], fakes.STOCK,
                     fakes.BASELINE[:-9] + b"\0" + fakes.BASELINE[-8:]):
            with self.assertRaises(auto.AutoError):
                auto.rebuild_stock(data)
        with self.assertRaises(auto.AutoError):
            auto.build_open(fakes.BASELINE)

    def test_wrong_patch_result(self):
        ota.KNOWN_FIRMWARE[auto.OPEN]["md5"] = "0" * 32
        with self.assertRaises(auto.AutoError):
            auto.build_open(fakes.STOCK)


class RealFiles(unittest.TestCase):
    def setUp(self):
        self.base = fakes.real_file("ACE2-Open-V1.1.61O-baseline.bin")
        if self.base is None:
            self.skipTest("MULTIACE_ACEFW_DIR has no baseline file")
        fakes.use_real()

    def test_rebuild(self):
        stock = auto.rebuild_stock(self.base)
        self.assertEqual(hashlib.md5(stock).hexdigest(),
                         PINNED[auto.STOCK][0])
        out = auto.build_open(stock)
        self.assertEqual((hashlib.md5(out).hexdigest(), len(out)),
                         PINNED[auto.OPEN])
        real = fakes.real_file("ACE2_V1.1.31_20260306.bin")
        if real is not None:
            self.assertEqual(stock, real)
        size, digest = fakes.REAL_RELEASES["v" + auto.BASELINE][1:]
        self.assertEqual((len(self.base),
                          hashlib.sha256(self.base).hexdigest()),
                         (size, digest))


if __name__ == "__main__":
    unittest.main()
