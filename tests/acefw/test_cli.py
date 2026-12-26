"""tools/ace_firmware.py as a real process against the web backend on
127.0.0.1 (simulated printer behind it)."""
import os
import subprocess
import sys
import threading
import time
import unittest

import uvicorn

import fakes
from fakes import OPEN, STOCK, STOCKV, Unit, main, printer


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = uvicorn.Server(uvicorn.Config(
            main.app, host="127.0.0.1", port=0, log_level="critical",
            lifespan="off"))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        while not cls.server.started:
            time.sleep(0.01)
        port = cls.server.servers[0].sockets[0].getsockname()[1]
        cls.url = "http://127.0.0.1:%d/api" % port

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(10)

    def cli(self, *args, url=None):
        r = subprocess.run(
            [sys.executable, "-B", fakes.CLI, *args], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
            env=dict(os.environ, MULTIACE_API=url or self.url))
        return r.returncode, r.stdout.decode(), r.stderr.decode()

    def test_list(self):
        p = printer(Unit(0), Unit(1, "V1.3.863", "v1"))
        for args in ((), ("--list",)):
            code, out, err = self.cli(*args)
            self.assertEqual((code, err), (0, ""))
            self.assertIn("Unit 0: ACE 2 Pro, firmware V1.1.31: update "
                          "available", out)
            self.assertIn("firmware V1.3.863: update available", out)
            self.assertIn("--update --ace 1.", out)
        self.assertEqual(p.scripts, [])

    def test_update_all_and_back(self):
        a, g1, b = Unit(0), Unit(1, "V1.3.863", "v1"), Unit(2)
        printer(a, g1, b)
        code, out, err = self.cli("--update", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertEqual([u.firmware for u in (a, b)], ["V" + OPEN] * 2)
        self.assertEqual(g1.writes, 0)          # never unasked
        self.assertIn("Unit 1: an ACE Pro reads", out)
        self.assertEqual(out.count("ok: Updated to " + OPEN), 2)
        code, out, _ = self.cli("--update", "--yes")
        self.assertEqual(code, 0)
        self.assertIn("nothing to update", out)
        code, out, err = self.cli("--stock", "--ace", "2", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertEqual([u.firmware for u in (a, b)],
                         ["V" + OPEN, "V" + STOCKV])

    def test_ace_pro_when_it_is_named(self):
        a, g1 = Unit(0), Unit(1, "V1.3.863", "v1")
        printer(a, g1)
        code, out, err = self.cli("--update", "--ace", "1", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((a.writes, g1.firmware), (0, "CV1.3.871"))
        self.assertIn("now V1.3.863, then CV1.3.871", out)
        self.assertIn("have not tested", out)
        self.assertNotIn("ACE2-Open is", out)
        code, out, err = self.cli("--stock", "--ace", "1")
        self.assertEqual(code, 1)
        self.assertIn("your own file", err)
        self.assertNotIn("1.1.31", out)
        code, out, err = self.cli("--update", "--ace", "1", "--file", "/x")
        self.assertEqual(code, 1)
        self.assertIn("only for the ACE 2 Pro", err)

    def test_a_drying_ace_pro_holds_nothing_up(self):
        a, g1 = Unit(0, "V" + OPEN), Unit(1, "V1.3.863", "v1")
        g1.dryer = "drying"
        printer(a, g1)
        code, out, err = self.cli("--update", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertIn("nothing to update", out)

    def test_numbers_as_shown(self):
        """With the display counting from 1."""
        a, b = Unit(0), Unit(1)
        printer(a, b)
        orig = main._read_display_index_base
        main._read_display_index_base = lambda: 1
        try:
            code, out, err = self.cli("--update", "--ace", "2", "--yes")
        finally:
            main._read_display_index_base = orig
        self.assertEqual(code, 0, out + err)
        self.assertEqual((a.writes, b.firmware), (0, "V" + OPEN))

    def test_dry_run(self):
        u = Unit(0)
        printer(u)
        code, out, err = self.cli("--update", "--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(u.writes, 0)

    def test_needs_a_yes(self):
        u = Unit(0)
        p = printer(u)
        code, _, err = self.cli("--update")
        self.assertEqual(code, 1)
        self.assertIn("--yes", err)
        self.assertEqual((u.writes, p.scripts), (0, []))

    def test_says_the_risk(self):
        printer(Unit(0, "V" + OPEN))
        for args in (("--update",), ("--stock",)):
            _, out, _ = self.cli(*args, "--ace", "0")
            self.assertIn("can stay unusable for good", out)
        _, out, _ = self.cli("--update", "--ace", "0", "--dry-run")
        self.assertNotIn("unusable", out)

    def test_sends_the_units_it_showed(self):
        """The units change places after the list was read."""
        a, b = Unit(0, "V" + OPEN), Unit(1, "V" + OPEN)
        p = printer(a, b)
        real, seen = main._acefw_batch.start, []

        async def start(payload):
            seen.append(payload)
            p.order = [1, 0]
            return await real(payload)
        main._acefw_batch.start = start
        code, _, err = self.cli("--stock", "--ace", "0", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("changed their places", err)
        self.assertEqual(seen[0]["keys"], {"0": a.key})
        self.assertEqual((a.writes, b.writes, p.scripts), (0, 0, []))

    def test_failure(self):
        a, b = Unit(0), Unit(1)
        printer(a, b)
        a.fail_chunk = (40, "reject")
        code, out, _ = self.cli("--update", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("FAILED", out)
        self.assertEqual(b.writes, 0)

    def test_refused(self):
        p = printer(Unit(0), Unit(1, "V1.2.0", "v1"))
        code, _, err = self.cli("--update", "--ace", "1", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("only installed over", err)
        self.assertEqual(self.cli("--update", "--ace", "7", "--yes")[0], 1)
        p.print_state = "printing"
        code, out, _ = self.cli("--update", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("print is running", out)
        self.assertEqual(p.scripts, [])

    def test_own_file(self):
        u = Unit(0)
        p = printer(u)
        p.github = "down"
        path = os.path.join(fakes.TMP, "own.bin")
        with open(path, "wb") as f:
            f.write(b"no firmware")
        code, _, err = self.cli("--update", "--yes", "--file", path)
        self.assertEqual((code, p.scripts), (1, []))
        with open(path, "wb") as f:
            f.write(STOCK)
        code, out, err = self.cli("--update", "--yes", "--file", path)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(u.firmware, "V" + OPEN)

    def test_options(self):
        printer(Unit(0))
        for args in (("--stock",), ("--ace", "0"), ("--list", "--update"),
                     ("--bad",)):
            self.assertEqual(self.cli(*args)[0], 2, args)

    def test_only_this_machine(self):
        code, _, err = self.cli("--list", url="http://192.168.1.50/api")
        self.assertEqual(code, 1)
        self.assertIn("this machine", err)
        code, _, err = self.cli("--list", url="http://127.0.0.1:9/api")
        self.assertEqual(code, 1)
        self.assertIn("does not answer", err)


if __name__ == "__main__":
    unittest.main()
