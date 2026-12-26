"""The batch update through the web API on a simulated printer."""
import asyncio
import os
import unittest

import fakes
from fakes import BASELINE, OPEN, STOCK, STOCKV, Unit, auto, main, printer


class Case(unittest.TestCase):
    def go(self, coro):
        return asyncio.run(coro)

    async def req(self, method, path, body=None):
        async with fakes.client() as c:
            r = await c.request(method, "/api" + path, json=body)
            return r.status_code, r.json()

    async def start(self, aces, target="open", **kw):
        return await self.req("POST", "/acefw/auto/start", dict(
            {"aces": aces, "target": target, "dry_run": False,
             "confirm": True}, **kw))

    async def wait(self):
        for _ in range(3000):
            _, st = await self.req("GET", "/acefw/auto/status")
            if st["state"] in ("done", "error"):
                await asyncio.sleep(0)
                self.assertFalse(main._acefw_batch.running)
                return st
            await asyncio.sleep(0.01)
        self.fail("no end: %s" % st)

    def run_batch(self, aces, target="open", **kw):
        async def job():
            code, body = await self.start(aces, target, **kw)
            self.assertEqual((code, body), (200, {"ok": True}))
            return await self.wait()
        return self.go(job())

    def refused(self, code, text, aces, target="open", **kw):
        got, body = self.go(self.start(aces, target, **kw))
        self.assertEqual(got, code, body)
        self.assertRegex(body["detail"], text)
        self.assertFalse(main._acefw_batch.running)

    def untouched(self, *units):
        for u in units:
            self.assertEqual(u.writes, 0)
            self.assertFalse(u.hold)
            self.assertTrue(u.connected or not u.online)

    def handed_back(self, p):
        """Every released port was given back."""
        rel = [s for s in p.scripts if "RELEASE" in s]
        res = [s for s in p.scripts if "RESUME" in s]
        self.assertEqual([s[-1] for s in rel], [s[-1] for s in res])
        self.assertFalse(any(u.hold for u in p.units))


class Success(Case):
    def batch(self, n):
        us = [Unit(i) for i in range(n)]
        p = printer(*us)
        st = self.run_batch(list(range(n)))
        self.assertEqual((st["state"], st["index"], st["total"]),
                         ("done", n, n), st)
        self.assertEqual(
            [(r["ace"], r["ok"], r["from"], r["to"]) for r in st["results"]],
            [(i, True, STOCKV, OPEN) for i in range(n)])
        for u in us:
            self.assertEqual((u.firmware, u.connected), ("V" + OPEN, True))
        self.assertEqual(p.downloads, 1)
        # strictly one after another
        self.assertEqual(p.scripts, [
            "ACE_FW_%s ACE=%d" % (w, i) for i in range(n)
            for w in ("RELEASE", "RESUME")])
        self.handed_back(p)
        return p

    def test_one(self):
        self.batch(1)

    def test_two(self):
        self.batch(2)

    def test_four(self):
        self.batch(4)

    def test_back_to_stock_without_a_download(self):
        p = self.batch(2)
        p.github = "down"
        st = self.run_batch([1], "stock")
        self.assertEqual(st["state"], "done", st)
        self.assertEqual([u.firmware for u in p.units],
                         ["V" + OPEN, "V" + STOCKV])
        self.assertEqual(st["results"][0]["from"], OPEN)
        self.assertEqual(p.downloads, 1)

    def test_current_unit_is_not_written_again(self):
        a, b = Unit(0, "V" + OPEN), Unit(1)
        printer(a, b)
        st = self.run_batch([0, 1])
        self.assertEqual([r["ok"] for r in st["results"]], [True, True])
        self.assertEqual(a.writes, 0)
        self.assertEqual(b.firmware, "V" + OPEN)

    def test_from_the_versions_above(self):
        for fw in ("V1.1.34", "V1.1.62O"):
            u = Unit(0, fw)
            printer(u)
            self.assertEqual(self.run_batch([0])["state"], "done")
            self.assertEqual(u.firmware, "V" + OPEN)

    def test_dry_run(self):
        us = [Unit(0), Unit(1, "V" + OPEN)]
        p = printer(*us)
        st = self.run_batch([0, 1], dry_run=True)
        self.assertEqual(st["state"], "done", st)
        self.assertTrue(all(r["ok"] and "Nothing was written" in r["msg"]
                            for r in st["results"]))
        self.untouched(*us)
        self.handed_back(p)
        self.assertEqual(len(p.opened), 4)      # both units were asked

    def test_waits_for_a_tag_read(self):
        u = Unit(0)
        p = printer(u)

        def after(line):
            if line == "ACE_FW_RESUME ACE=0":
                p.tag_busy = 5
        p.on_script = after
        b = Unit(1)
        p.units.append(b)
        p.order.append(1)
        st = self.run_batch([0, 1])
        self.assertEqual(st["state"], "done", st)
        self.assertEqual(p.tag_busy, 0)


class OwnFile(Case):
    def upload(self, data, name="ACE2_V1.1.31.bin"):
        async def job():
            async with fakes.client() as c:
                r = await c.post("/api/acefw/upload",
                                 files={"file": (name, data)})
                up = r.json()
                r = await c.post("/api/acefw/inspect",
                                 json={"upload_id": up["upload_id"]})
                return r.json()
        return self.go(job())

    def test_used_instead_of_a_download(self):
        u = Unit(0)
        p = printer(u)
        p.github = "down"
        self.assertEqual(self.upload(STOCK), {"version": STOCKV})
        self.assertTrue(self.go(self.req("GET", "/acefw/auto"))[1][
            "source_ready"])
        self.assertEqual(self.run_batch([0])["state"], "done")
        self.assertEqual((u.firmware, p.downloads), ("V" + OPEN, 0))

    def test_another_file_is_ignored(self):
        p = printer(Unit(0))
        self.assertEqual(self.upload(STOCK[:-1]), {"version": ""})
        self.assertEqual(self.run_batch([0])["state"], "done")
        self.assertEqual(p.downloads, 1)

    def test_damaged_kept_copy_is_not_used(self):
        p = printer(Unit(0))
        path = main._acefw_batch._cache()
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(STOCK[:-9] + b"\0" + STOCK[-8:])
        self.assertEqual(self.run_batch([0])["state"], "done")
        self.assertEqual(p.downloads, 1)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), STOCK)


class NothingFlashed(Case):
    """The file cannot be made: no unit is released."""

    def bad(self, setup, text):
        us = [Unit(0), Unit(1)]
        p = printer(*us)
        setup(p)
        st = self.run_batch([0, 1])
        self.assertEqual((st["state"], st["results"]), ("error", []))
        self.assertRegex(st["msg"], text)
        self.assertIn("own stock file", st["msg"])
        self.assertEqual(p.scripts, [])
        self.untouched(*us)

    def test_no_internet(self):
        self.bad(lambda p: setattr(p, "github", "down"), "download")

    def test_not_found(self):
        self.bad(lambda p: setattr(p, "github", 404), "download")

    def test_wrong_download(self):
        bad = BASELINE[:500] + b"\0\1" + BASELINE[502:]
        self.bad(lambda p: setattr(p, "release", bad), "integrity")

    def test_short_download(self):
        self.bad(lambda p: setattr(p, "release", BASELINE[:9000]),
                 "integrity")

    def test_long_download(self):
        self.bad(lambda p: setattr(p, "release", BASELINE + b"x"), "size")

    def wrong(self, version):
        return lambda p: fakes.ota.KNOWN_FIRMWARE[version].update(
            md5="0" * 32)

    def test_wrong_md5_of_the_source(self):
        self.bad(self.wrong(auto.BASELINE), "wrong md5")

    def test_wrong_md5_of_the_stock_file(self):
        self.bad(self.wrong(STOCKV), "another stock image")

    def test_wrong_md5_of_the_open_file(self):
        self.bad(self.wrong(OPEN), "patch failed.*MD5")


class StopsAtTheFirstFailure(Case):
    def three(self):
        self.us = [Unit(0), Unit(1), Unit(2)]
        return printer(*self.us)

    def fails(self, p, text, wrote=None):
        st = self.run_batch([0, 1, 2])
        self.assertEqual(st["state"], "error")
        self.assertEqual([(r["ace"], r["ok"]) for r in st["results"]],
                         [(0, True), (1, False)])
        self.assertRegex(st["results"][1]["msg"], text)
        self.assertIsNone(st["results"][1]["to"])
        self.assertRegex(st["msg"], "Unit 1: .*Not touched: unit 2")
        self.assertEqual(self.us[0].firmware, "V" + OPEN)
        self.untouched(self.us[2])
        self.assertNotIn("ACE_FW_RELEASE ACE=2", p.scripts)
        if wrote is False:
            self.assertEqual(self.us[1].writes, 0)
            self.assertIn("othing was written", st["msg"])
        self.handed_back(p)
        return st

    def after_first(self, p, action):
        def hook(line):
            if line == "ACE_FW_RESUME ACE=0":
                action()
        p.on_script = hook

    def test_chunk_refused(self):
        p = self.three()
        self.us[1].fail_chunk = (40, "reject")
        st = self.fails(p, "rejected.*Leave the unit powered")
        self.assertNotIn("othing was written", st["results"][1]["msg"])

    def test_first_chunk_refused(self):
        p = self.three()
        self.us[1].fail_chunk = (1, "reject")
        st = self.fails(p, "Leave the unit powered")
        self.assertNotIn("othing was written", st["results"][1]["msg"])

    def test_unplugged_while_writing(self):
        p = self.three()
        self.us[1].fail_chunk = (40, "unplug")
        self.fails(p, "no response for chunk")

    def test_mute_after_the_flash(self):
        p = self.three()
        self.us[1].mute = True
        self.fails(p, "answers no command")

    def test_offline_between_units(self):
        p = self.three()
        self.after_first(p, lambda: setattr(self.us[1], "online", False))
        self.fails(p, "offline", wrote=False)

    def test_print_starts_between_units(self):
        for state in ("printing", "paused", "", "surprise"):
            p = self.three()
            self.after_first(p, lambda: setattr(p, "print_state", state))
            self.fails(p, "print", wrote=False)
            self.assertNotIn("ACE_FW_RELEASE ACE=1", p.scripts)

    def test_print_starts_after_the_release(self):
        p = self.three()

        def hook(line):
            if line == "ACE_FW_RELEASE ACE=1":
                p.print_state = "printing"
        p.on_script = hook
        self.fails(p, "A print is running", wrote=False)

    def test_dryer_starts_between_units(self):
        p = self.three()
        self.after_first(p, lambda: setattr(self.us[1], "dryer", "keeping"))
        self.fails(p, "dryer", wrote=False)

    def test_tag_read_that_does_not_end(self):
        p = self.three()
        self.after_first(p, lambda: setattr(p, "tag_busy", 10 ** 6))
        self.fails(p, "tag", wrote=False)

    def test_units_swap_places(self):
        p = self.three()
        self.after_first(p, lambda: p.order.__setitem__(slice(1, 3), [2, 1]))
        self.fails(p, "changed their places", wrote=False)

    def test_other_unit_on_the_port(self):
        """Klipper still names the chosen unit, another one answers."""
        p = self.three()
        p.wire[self.us[1].path] = [Unit(9)]
        self.fails(p, "Another unit", wrote=False)

    def test_two_units_on_one_cable(self):
        """A chain with the chain option off: Klipper sees one unit."""
        p = self.three()
        second = Unit(9)
        p.wire[self.us[1].path] = [self.us[1], second]
        self.fails(p, "daisy chain", wrote=False)
        self.assertEqual(second.writes, 0)

    def test_unit_that_does_not_identify(self):
        p = self.three()
        self.us[1].boot = True
        st = self.run_batch([0, 1, 2])
        self.assertIn("did not confirm its serial number", st["msg"])
        self.assertEqual((self.us[1].writes, self.us[2].writes), (0, 0))

    def test_reconnect_fails(self):
        p = self.three()

        def hook(line):
            if line == "ACE_FW_RELEASE ACE=1":
                p.resume_fails = True
        p.on_script = hook
        st = self.run_batch([0, 1, 2])
        self.assertRegex(st["msg"], "resume failed(.|\n)*written and checked")
        self.untouched(self.us[2])


class Refusals(Case):
    def test_request(self):
        p = printer(Unit(0))
        self.refused(400, "confirmed", [0], confirm=False)
        self.refused(400, "confirmed", [0], confirm="true")
        for aces in (None, [], "0", ["0"], [True], [0.0], {"0": 1}):
            self.refused(400, "aces", aces)
        self.refused(400, "At most", [0, 1, 2, 3, 4])
        self.refused(400, "target", [0], target="1.1.61O")
        self.refused(400, "dry_run", [0], dry_run="no")
        self.refused(404, "no unit 3", [3])
        self.refused(404, "no unit -1", [-1])
        self.assertEqual(p.scripts, [])

    def test_mixed_units(self):
        g1, two, k, cfs = (Unit(0, "V1.3.863", "v1"), Unit(1),
                           Unit(2, "V0.15.0", "ace2k"),
                           Unit(3, "1.0", "cfs"))
        printer(g1, two, k, cfs)
        code, ov = self.go(self.req("GET", "/acefw/auto"))
        self.assertEqual([u["state"] for u in ov["units"]],
                         ["can_update", "can_update", "unsupported",
                          "unsupported"])
        self.assertEqual([u["kind"] for u in ov["units"]],
                         ["acepro", "ace2", "ace2", "ace2"])
        for ace in (0, 2, 3):
            if ace:
                self.refused(409, "Unit %d" % ace, [1, ace])
            self.refused(409, "Unit %d" % ace, [ace], "stock")
        self.untouched(g1, two, k, cfs)
        self.assertEqual(self.run_batch([1])["state"], "done")
        self.untouched(g1, k, cfs)
        self.assertEqual(two.firmware, "V" + OPEN)

    def test_daisy_chain(self):
        a, b, c = Unit(0), Unit(1), Unit(2)
        a.path = b.path = "/dev/serial/by-path/usb-0"
        a.path += "@" + a.key[4:]
        b.path += "@" + b.key[4:]
        printer(a, b, c)
        _, ov = self.go(self.req("GET", "/acefw/auto"))
        self.assertEqual([u["state"] for u in ov["units"]],
                         ["unsupported", "unsupported", "can_update"])
        self.assertIn("alone on its cable", ov["units"][0]["reason"])
        self.refused(409, "daisy chain", [2, 0])
        self.untouched(a, b, c)

    def test_unknown_firmware(self):
        for fw in ("", "Unknown", "V2.0.0-shim", "V1.1.99"):
            printer(Unit(0, fw))
            self.refused(409, "Unit 0", [0])

    def test_no_serial_number(self):
        u = Unit(0)
        u.key = "port:usb-0"
        printer(u)
        self.refused(409, "serial number", [0])

    def busy(self, text, **kw):
        u = Unit(0)
        p = printer(u)
        for k, v in kw.items():
            setattr(u if hasattr(u, k) else p, k, v)
        _, ov = self.go(self.req("GET", "/acefw/auto"))
        self.assertEqual(ov["units"][0]["state"], "busy")
        self.assertRegex(ov["units"][0]["reason"], text)
        self.refused(409, text, [0])
        self.refused(409, text, [0], dry_run=True)
        self.assertEqual(p.scripts, [])
        self.untouched(u)

    def test_not_idle(self):
        self.busy("print is running", print_state="printing")
        self.busy("print is paused", print_state="paused")
        self.busy("not known", print_state=None)
        self.busy("busy", idle="Printing")
        self.busy("busy", idle=None)
        self.busy("dryer", dryer="starting")
        self.busy("tag", tag_busy=99)
        self.busy("inserted", slots=["ready", "preloading", "ready", "empty"])
        self.busy("inserted", slots=["identifying"] * 4)
        self.busy("loaded or unloaded", ace={"swap_in_progress": True})
        self.busy("loaded or unloaded", ace={"head_loading": {"2": True}})
        self.busy("calibration", ace={"calibration": {"state": "feeding"}})
        self.busy("located", ace={"locate_busy": True})

    def test_homing(self):
        p = printer(Unit(0))
        with open(fakes.TMP + "/homing", "w"):
            pass
        self.refused(409, "moving", [0])
        self.assertEqual(p.scripts, [])

    def test_printer_does_not_answer(self):
        p = printer(Unit(0))
        p.klipper_up = False
        self.assertEqual(self.go(self.req("GET", "/acefw/auto"))[0], 503)
        self.refused(503, "does not answer", [0])

    def test_offline(self):
        u = Unit(0)
        u.online = False
        printer(u, Unit(1))
        _, ov = self.go(self.req("GET", "/acefw/auto"))
        self.assertEqual([u["state"] for u in ov["units"]],
                         ["offline", "can_update"])
        self.refused(409, "not connected", [1, 0])

    def test_states(self):
        printer(Unit(0, "V" + OPEN), Unit(1, "V1.1.61O"), Unit(2, "V1.1.34"))
        code, ov = self.go(self.req("GET", "/acefw/auto"))
        self.assertEqual(code, 200)
        self.assertEqual([u["state"] for u in ov["units"]],
                         ["current", "newer", "can_update"])
        self.assertEqual((ov["target"], ov["stock"], ov["source_ready"],
                          ov["running"]), (OPEN, STOCKV, False, False))


class OthersWait(Case):
    def test_while_a_batch_runs(self):
        us = [Unit(0), Unit(1)]
        p = printer(*us)
        got = {}

        async def job():
            gate = asyncio.Event()
            orig = main._AcefwBatchIO.fetch_baseline

            async def slow():
                await gate.wait()
                return await orig()
            main._AcefwBatchIO.fetch_baseline = staticmethod(slow)
            try:
                r = await asyncio.gather(self.start([0]), self.start([1]))
                got["starts"] = sorted(c for c, _ in r)
                for m, path, body in (
                        ("POST", "/acefw/auto/start", {
                            "aces": [1], "target": "open", "confirm": True}),
                        ("POST", "/acefw/flash", {"ace": 1,
                                                  "version": STOCKV}),
                        ("POST", "/acefw/download_open",
                         {"version": "v" + auto.BASELINE}),
                        ("POST", "/restart", {"behavior": "firmware"}),
                        ("POST", "/reboot", {}),
                        ("POST", "/update/apply", {}),
                        ("PUT", "/config", {"content": ""}),
                        ("POST", "/queue/x/launch", {})):
                    got[path] = (await self.req(m, path, body))[0]
                async with fakes.client() as c:
                    got["upload"] = (await c.post(
                        "/api/acefw/upload",
                        files={"file": ("x.bin", b"x")})).status_code
                got["ov"] = (await self.req("GET", "/acefw/auto"))[1]
                gate.set()
                return await self.wait()
            finally:
                main._AcefwBatchIO.fetch_baseline = staticmethod(orig)
        st = self.go(job())
        self.assertEqual(st["state"], "done", st)
        self.assertEqual(got.pop("starts"), [200, 409])
        ov = got.pop("ov")
        self.assertTrue(ov["running"])
        self.assertEqual({u["state"] for u in ov["units"]}, {"busy"})
        self.assertEqual(set(got.values()), {409}, got)
        self.assertEqual(sum(u.writes > 0 for u in us), 1)

    def test_while_the_card_flashes(self):
        printer(Unit(0))
        main._acefw["state"] = "flashing"
        self.refused(409, "already running", [0])
        main._acefw["state"] = "done"

    def test_the_card_still_works(self):
        """The single-unit flash, unchanged."""
        for target, body in ((STOCKV, {}), (OPEN, {
                "patch_to_open": True, "patch_target": OPEN})):
            u = Unit(0, "V1.1.34")
            printer(u)

            async def job():
                async with fakes.client() as c:
                    up = (await c.post("/api/acefw/upload", files={
                        "file": ("ACE2_V1.1.31.bin", STOCK)})).json()
                    r = await c.post("/api/acefw/flash", json=dict(
                        body, ace=0, version=STOCKV,
                        upload_id=up["upload_id"]))
                    self.assertEqual(r.status_code, 200, r.text)
                    while True:
                        s = (await c.get("/api/acefw/status")).json()
                        if s["state"] in ("done", "error"):
                            return s
                        await asyncio.sleep(0.01)
            s = self.go(job())
            self.assertEqual((s["state"], s["result"]["verified"]),
                             ("done", True), s)
            self.assertEqual(u.firmware, "V" + target)


class ReleaseWithoutAnAnswer(Case):
    """ACE_FW_RELEASE or the state query after it fails: the unit is given
    back and nothing stays locked."""

    def check(self, p, u, text, resumed=True):
        st = self.run_batch([0, 1])
        self.assertEqual(st["state"], "error")
        self.assertRegex(st["msg"], text)
        self.assertIn("Nothing was written to this unit", st["msg"])
        self.assertNotIn("http", st["msg"])
        self.assertEqual("ACE_FW_RESUME ACE=0" in p.scripts, resumed)
        self.assertNotIn("ACE_FW_RELEASE ACE=1", p.scripts)
        self.assertFalse(any(x.writes or x.hold for x in p.units))
        self.assertTrue(u.connected)
        self.assertEqual(main._acefw["state"], "error")
        self.assertFalse(main._acefw_running())
        p.on_script, p.print_state = None, "standby"
        code, body = self.go(self.req("POST", "/restart",
                                      {"behavior": "firmware"}))
        self.assertNotEqual(code, 409, body)
        # and the same unit can be updated afterwards
        self.assertEqual(self.run_batch([0])["state"], "done")

    def new(self):
        u = Unit(0)
        return printer(u, Unit(1)), u

    def test_first_query_after_the_release(self):
        for bad in ("timeout", 503):
            p, u = self.new()

            def hook(line):
                if "RELEASE" in line:
                    p.bad_queries.append(bad)
            p.on_script = hook
            self.check(p, u, "Unit 0: release not confirmed")

    def test_the_release_times_out(self):
        for prints in (False, True):
            p, u = self.new()

            def hook(line):
                if "RELEASE" in line:
                    p.print_state = "printing" if prints else "standby"
                    raise fakes.httpx.ReadTimeout("slow")
            p.on_script = hook
            self.check(p, u, "RELEASE failed")

    def test_a_printing_unit_is_not_reconnected(self):
        """ACE_FW_RESUME reopens the connection of any unit. Klipper refuses
        the release in a print, so nothing is held."""
        p, u = self.new()
        real = p.script

        def script(line):
            if "RELEASE" in line:
                p.print_state = "printing"
                raise fakes.httpx.ReadTimeout("slow")
            return real(line)
        p.script = script
        self.assertIsNone(p.on_script)
        st = self.run_batch([0])
        self.assertEqual((st["state"], p.scripts), ("error", []))
        self.assertFalse(main._acefw_running())

    def test_a_refused_release_needs_no_resume(self):
        """The page shows Klipper's reason, not the HTTP library's text."""
        for answer, why in (
                ({"text": "during a swap"}, "HTTP 503"),
                ({"json": {"error": {"code": 503, "message": "a swap is "
                                     "running", "traceback": "x"}}},
                 "a swap is running")):
            p, u = self.new()

            def refuse(line):
                p.scripts.append(line)
                return fakes.httpx.Response(503, **answer)
            p.script = refuse
            st = self.run_batch([0])
            self.assertEqual((st["state"], p.scripts),
                             ("error", ["ACE_FW_RELEASE ACE=0"]))
            self.assertEqual(st["msg"], "Unit 0: ACE_FW_RELEASE failed: %s. "
                             "Nothing was written to this unit." % why)
            self.assertNotIn("http", main._acefw["error"])
            self.assertFalse(main._acefw_running())

    def test_query_before_the_release(self):
        p, u = self.new()
        real = main._query_state_gated

        async def down():
            raise fakes.httpx.ReadTimeout("slow")
        main._query_state_gated = down
        try:
            st = self.run_batch([0])
        finally:
            main._query_state_gated = real
        self.assertRegex(st["msg"], "Unit 0: The printer did not answer. "
                                    "Nothing was written to this unit.")
        self.assertEqual(p.scripts, [])

    def test_the_single_unit_card(self):
        p, u = self.new()

        def hook(line):
            if "RELEASE" in line:
                p.bad_queries.append("timeout")
        p.on_script = hook

        async def job():
            async with fakes.client() as c:
                await c.post("/api/acefw/upload", files={
                    "file": ("ACE2_V1.1.31.bin", STOCK)})
            return await self.req("POST", "/acefw/flash",
                                  {"ace": 0, "version": STOCKV})
        code, body = self.go(job())
        self.assertEqual((code, body["detail"]),
                         (500, "release not confirmed by the printer"))
        self.handed_back(p)
        self.assertEqual(main._acefw["state"], "error")


class TheUnitsThatWereShown(Case):
    PLACES = "changed their places"

    def shown(self):
        _, ov = self.go(self.req("GET", "/acefw/auto"))
        return {str(u["ace"]): u["unit_key"] for u in ov["units"]}

    def test_keys(self):
        us = [Unit(0, "V" + OPEN), Unit(1, "V" + OPEN)]
        p = printer(*us)
        keys = self.shown()
        self.assertEqual(keys, {"0": us[0].key, "1": us[1].key})
        p.order = [1, 0]
        self.refused(409, self.PLACES, [0], "stock", keys={"0": keys["0"]})
        self.refused(409, self.PLACES, [0, 1], "stock", keys=keys)
        self.assertEqual(p.scripts, [])
        self.untouched(*us)
        p.order = [0, 1]
        st = self.run_batch([0], "stock", keys=keys)
        self.assertEqual(st["state"], "done", st)
        self.assertEqual([u.firmware for u in us],
                         ["V" + STOCKV, "V" + OPEN])

    def test_wrong_keys(self):
        us = [Unit(0), Unit(1)]
        p = printer(*us)
        for keys in ([us[0].key], "x", {"0": None}, {"0": 1}, {},
                     {"1": us[1].key}):
            self.refused(400, "unit_key", [0], keys=keys)
        self.refused(409, self.PLACES, [0], keys={"0": ""})
        self.assertEqual(p.scripts, [])


class WhileItWrites(Case):
    PATHS = ("/macro", "/macro-batch", "/plugin-api/gcode")

    async def gcode(self, path, line):
        body = {"/macro": {"name": line},
                "/macro-batch": {"commands": [{"name": "M117"},
                                              {"name": line}]},
                "/plugin-api/gcode": {"script": "M117\n" + line}}[path]
        code, _ = await self.req("POST", path, body)
        await asyncio.sleep(0.01)               # macro-batch sends later
        return code

    def test_gcode(self):
        bad = ("FIRMWARE_RESTART", "restart", "ACE_FW_RESUME ACE=0",
               "ACE_FW_RELEASE ACE=1", "ACE_FW_SET_DRIVER ACE=0 DRIVER=stock",
               "SDCARD_PRINT_FILE FILENAME=a.gcode", "RESUME", "M24",
               "SAVE_CONFIG", "N12 RESTART", "  Resume ; now")
        good = ("ACE_STATUS", "M105", "M112", "RESUME_INFO", "M240",
                "M117 RESTART", "RESTART_COUNT")
        p = printer(Unit(0), Unit(1))

        async def job(want_bad):
            for path in self.PATHS:
                for line in bad:
                    self.assertEqual(await self.gcode(path, line) == 409,
                                     want_bad, (path, line))
                for line in good:
                    self.assertIn(await self.gcode(path, line), (200, 202))
        for state in ("releasing", "flashing", "resuming"):
            main._acefw["state"] = state
            self.go(job(True))
        self.assertFalse([s for s in p.scripts for b in bad if b in s
                          .split("\n")])
        main._acefw["state"] = "done"
        self.go(job(False))

    def test_during_a_batch(self):
        u = Unit(0)
        p = printer(u)
        got = []

        def hook(line):
            if "RELEASE" in line:
                got.append(asyncio.ensure_future(
                    self.gcode("/macro", "FIRMWARE_RESTART")))
        p.on_script = hook

        async def job():
            await self.start([0])
            st = await self.wait()
            return st, await got[0]
        st, code = self.go(job())
        self.assertEqual((st["state"], code), ("done", 409), st)
        self.assertNotIn("FIRMWARE_RESTART", p.scripts)


class UpdateOfThePage(Case):
    """An update ends in a restart of this service. It and a firmware run
    exclude each other."""
    DONE = {"ok": True, "status_lines": ["done from=2.00.1 to=2.00.2"]}

    def setUp(self):
        self.restarts, self.updates = [], []
        keep = {n: getattr(main, n) for n in (
            "_run_update_script", "_self_reexec", "_DEBUG_FLAG_PATH")}
        self.addCleanup(lambda: [setattr(main, n, v)
                                 for n, v in keep.items()])
        self.addCleanup(setattr, main, "_update_running", False)
        main._DEBUG_FLAG_PATH = main.Path(fakes.TMP)
        main._self_reexec = lambda: self.restarts.append(
            main._acefw_running())
        self.result, self.gate = dict(self.DONE), None

        async def script(args, timeout):
            self.updates.append(args)
            if self.gate:
                await self.gate.wait()
            if isinstance(self.result, Exception):
                raise self.result
            return dict(self.result)
        main._run_update_script = script

    async def firmware(self):
        """Both ways to start a firmware run."""
        async with fakes.client() as c:
            up = (await c.post("/api/acefw/upload", files={
                "file": ("ACE2_V1.1.31.bin", STOCK)})).json()
        return [await self.start([0]), await self.req(
            "POST", "/acefw/flash", {"ace": 0, "version": STOCKV,
                                     "upload_id": up["upload_id"]})]

    def test_no_firmware_run_during_an_update(self):
        p = printer(Unit(0))

        async def job():
            self.gate = asyncio.Event()
            upd = asyncio.ensure_future(self.req("POST", "/update/apply"))
            while not self.updates:
                await asyncio.sleep(0.01)
            during = await self.firmware()
            again = await self.req("POST", "/update/apply")
            self.gate.set()
            code, body = await upd
            self.assertEqual((code, body["web_restart"]), (200, True))
            return during, again, await self.firmware()
        during, again, before_restart = self.go(job())
        for code, body in during + before_restart:
            self.assertEqual(code, 409)
            self.assertRegex(body["detail"], "^An update of MultiAce Pro is "
                             "being installed. Try again")
        self.assertEqual(again[0], 409)
        self.assertEqual((len(self.updates), p.scripts), (1, []))
        self.untouched(*p.units)

    def test_an_update_that_did_nothing_blocks_nothing(self):
        for result in ({"ok": False, "status_lines": []},
                       {"ok": True, "status_lines": ["up_to_date"]},
                       main.HTTPException(504, "timed out")):
            printer(Unit(0))
            self.result = result
            self.go(self.req("POST", "/update/apply"))
            self.assertFalse(main._update_running)
            self.assertEqual(self.run_batch([0])["state"], "done")
        self.assertEqual(self.restarts, [])

    def test_a_card_flash_on_its_way_stops_at_the_update(self):
        """It passed its first check before the update began."""
        p = printer(Unit(0))
        real = main._query_state_gated

        async def job():
            async def query():
                if not self.updates:
                    self.gate = asyncio.Event()
                    got.append(asyncio.ensure_future(
                        self.req("POST", "/update/apply")))
                    while not self.updates:
                        await asyncio.sleep(0.01)
                return await real()
            got = []
            main._query_state_gated = query
            try:
                async with fakes.client() as c:
                    up = (await c.post("/api/acefw/upload", files={
                        "file": ("ACE2_V1.1.31.bin", STOCK)})).json()
                r = await self.req("POST", "/acefw/flash", {
                    "ace": 0, "version": STOCKV,
                    "upload_id": up["upload_id"]})
            finally:
                main._query_state_gated = real
            self.gate.set()
            return r, await got[0]
        flash, update = self.go(job())
        self.assertEqual((flash[0], update[0]), (409, 200), flash)
        self.assertEqual(p.scripts, [])

    def test_no_update_during_a_firmware_run(self):
        printer(Unit(0))
        for state in ("releasing", "flashing", "resuming"):
            main._acefw["state"] = state
            code, _ = self.go(self.req("POST", "/update/apply"))
            self.assertEqual(code, 409)
            # also when the request got past the lock before the run began
            with self.assertRaises(main.HTTPException) as e:
                self.go(main.update_apply())
            self.assertEqual(e.exception.status_code, 409)
        self.assertEqual((self.updates, main._update_running), ([], False))

    def test_the_restart_waits_for_a_running_write(self):
        printer(Unit(0))
        main._update_running = True

        async def job():
            loop, waits = asyncio.get_running_loop(), []
            real = loop.call_later
            loop.call_later = lambda s, f, *a: (
                waits.append(s) if f is main._restart_after_update
                else real(s, f, *a))
            for state in ("releasing", "flashing", "resuming"):
                main._acefw["state"] = state
                main._restart_after_update()
            main._acefw["state"] = "done"
            main._acefw_batch.running = True
            main._restart_after_update()
            self.assertEqual((self.restarts, len(waits)), ([], 4))
            self.assertTrue(main._update_running)
            main._acefw_batch.running = False
            main._restart_after_update()
        self.go(job())
        self.assertEqual(self.restarts, [False])
        # still here: the restart failed, so nothing may stay locked
        self.assertFalse(main._update_running)

    def test_the_restart_comes_after_an_update(self):
        printer(Unit(0))

        async def job():
            await self.req("POST", "/update/apply")
            self.assertEqual(self.restarts, [])
            await asyncio.sleep(1.7)
        self.go(job())
        self.assertEqual(self.restarts, [False])


class OtherWebsites(Case):
    async def post(self, headers, path="/api/acefw/auto/start",
                   method="POST", body=(
                       b'{"aces": [0], "target": "open", "confirm": true}')):
        async with fakes.client() as c:
            r = await c.request(method, path, headers=headers, content=body)
            return r.status_code

    def test_refused(self):
        """Also with a FastAPI that takes a body without a content type."""
        p = printer(Unit(0))
        for h in ({"Origin": "http://evil.example"}, {"Origin": "null"},
                  {"Origin": ""}, {"Origin": "http://web.test.evil.example"},
                  {"Origin": "http://web.test@evil.example"},
                  {"Origin": "http://["},
                  {"Origin": "http://evil.example",
                   "X-Forwarded-Host": "printer.lan"}):
            for ctype in ({}, {"Content-Type": "application/json"}):
                self.assertEqual(self.go(self.post(dict(h, **ctype))), 403, h)
            for path, method in (("/api/macro", "POST"),
                                 ("/api/plugin-api/gcode", "POST"),
                                 ("/api/config", "PUT"),
                                 ("/api/notifications", "DELETE")):
                self.assertEqual(self.go(self.post(h, path, method)), 403)
        self.assertFalse(main._acefw_batch.running)
        self.assertEqual(p.scripts, [])

    def test_own_page_and_tools(self):
        json_ = {"Content-Type": "application/json"}
        for h in ({}, {"Origin": "http://web.test"},
                  {"Origin": "http://WEB.test:8090"},      # a plugin's page
                  {"Origin": "https://web.test"},
                  {"Origin": "http://192.168.1.50:8080",
                   "Host": "192.168.1.50"},        # nginx drops the port
                  {"Origin": "http://[fe80::1]", "Host": "[fe80::1]:7126"},
                  {"Origin": "https://printer.example", "Host": "127.0.0.1",
                   "X-Forwarded-Host": "printer.example"}):
            printer(Unit(0))
            # past the check: the request itself is not complete
            self.assertEqual(self.go(self.post(
                dict(h, **json_), body=b"{}")), 400, h)

    def test_reading_is_not_changed(self):
        printer(Unit(0))
        self.assertEqual(self.go(self.post(
            {"Origin": "http://evil.example"}, "/api/state", "GET")), 200)


class PageData(Case):
    def test_active_head(self):
        p = printer(Unit(0))
        for name, want in (("extruder", 0), ("extruder1", 1),
                           ("extruder3", 3), ("extruder12", 12), ("", None),
                           (None, None), ("extruder01", None),
                           ("extruder_stepper x", None), ("belt", None)):
            p.extruder = name
            code, st = self.go(self.req("GET", "/state"))
            self.assertEqual((code, st["active_head"]), (200, want), name)
        self.assertIsNone(main._parse_state({})["active_head"])
        self.assertIn("toolhead", main.ACE_OBJECTS)

    def test_pictures_are_checked_for_a_new_version(self):
        async def job(path):
            async with fakes.client() as c:
                return (await c.get(path)).headers.get("cache-control")
        self.assertEqual(self.go(job("/img/ace.webp")), "no-cache")
        self.assertEqual(self.go(job("/")), "no-cache")
        self.assertIsNone(self.go(job("/other/ace.webp")))


class RealFiles(Case):
    def test_two_units_with_the_real_images(self):
        base = fakes.real_file("ACE2-Open-V1.1.61O-baseline.bin")
        if base is None:
            self.skipTest("MULTIACE_ACEFW_DIR has no baseline file")
        us = [Unit(0), Unit(1)]
        p = printer(*us)
        fakes.use_real()
        p.release = base
        self.assertEqual(self.run_batch([0, 1])["state"], "done")
        self.assertEqual([u.firmware for u in us], ["V" + OPEN] * 2)
        self.assertEqual(self.run_batch([0], "stock")["state"], "done")
        self.assertEqual(us[0].firmware, "V" + STOCKV)


if __name__ == "__main__":
    unittest.main()
