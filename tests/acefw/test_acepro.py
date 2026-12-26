"""The first ACE Pro (Gen 1) in the one-step update: its own image, flasher
and protocol, on a simulated printer. No real unit was used."""
import asyncio
import os
import unittest

import fakes
from fakes import OPEN, PRO, STOCKV, Unit, auto, main, printer
from test_batch import Case

NEW = auto.PRO_OPEN


def acepro(n, fw="V1.3.863"):
    return Unit(n, fw, "v1")


class AcePro(Case):
    def one(self, u, **kw):
        p = printer(u)
        return p, self.run_batch([0], **kw)

    def fails(self, u, text, prepare=None, wrote=False):
        p = printer(u)
        if prepare:
            prepare(p)
        st = self.run_batch([0])
        self.assertEqual(st["state"], "error", st)
        self.assertRegex(st["msg"], text)
        if not wrote:
            self.assertEqual(u.writes, 0)
            self.assertIn("othing was", st["msg"])
        self.assertFalse(u.hold)
        return p, st

    def test_from_both_stock_versions(self):
        for fw in ("V1.3.856", "V1.3.863"):
            u = acepro(0, fw)
            p, st = self.one(u)
            self.assertEqual(st["state"], "done", st)
            self.assertEqual((u.firmware, u.connected), (NEW, True))
            self.assertEqual((st["target"], st["results"][0]["to"]),
                             (NEW, NEW))
            self.assertEqual(p.downloads, 1)
            self.handed_back(p)

    def test_the_kept_copy_needs_no_download(self):
        a, b = acepro(0), acepro(1)
        p = printer(a, b)
        self.assertEqual(self.run_batch([0])["state"], "done")
        p.github = "down"
        self.assertEqual(self.run_batch([1])["state"], "done")
        self.assertEqual((b.firmware, p.downloads), (NEW, 1))

    def test_mixed_with_ace_2(self):
        us = [Unit(0), acepro(1), Unit(2), acepro(3)]
        p = printer(*us)
        st = self.run_batch([0, 1, 2, 3])
        self.assertEqual(st["state"], "done", st)
        self.assertEqual([u.firmware for u in us],
                         ["V" + OPEN, NEW, "V" + OPEN, NEW])
        self.assertEqual(p.downloads, 2)
        self.handed_back(p)

    def test_every_file_is_ready_before_the_first_write(self):
        a, b = Unit(0), acepro(1)
        p = printer(a, b)
        p.pro_release = PRO[:-1] + b"\0"
        st = self.run_batch([0, 1])
        self.assertEqual(st["state"], "error")
        self.assertIn("integrity", st["msg"])
        self.assertIn(auto.PRO_FILE, st["msg"])
        self.untouched(a, b)
        self.assertEqual(p.scripts, [])

    def test_dry_run(self):
        u = acepro(0)
        p, st = self.one(u, dry_run=True)
        self.assertEqual(st["state"], "done", st)
        self.untouched(u)
        self.handed_back(p)

    def test_overview(self):
        off = acepro(3)
        off.online = off.connected = False
        printer(acepro(0), acepro(1, NEW), acepro(2, "CV1.3.863"), off)
        _, ov = self.go(self.req("GET", "/acefw/auto"))
        self.assertEqual([u["state"] for u in ov["units"]],
                         ["can_update", "current", "newer", "offline"])
        self.assertEqual({u["kind"] for u in ov["units"]}, {"acepro"})
        self.assertEqual({u["target"] for u in ov["units"]}, {NEW})
        self.assertIn("reads the tags", ov["units"][2]["reason"])
        self.assertEqual((ov["target"], ov["note"], ov["pro_ready"]),
                         (OPEN, "", False))

    def test_other_versions_are_refused(self):
        u = acepro(0, "V1.2.9")
        printer(u)
        self.refused(409, "only installed over 1.3.856 and 1.3.863", [0])
        self.untouched(u)

    def test_back_to_stock_is_not_done_here(self):
        us = [Unit(0, "V" + OPEN), acepro(1, NEW)]
        p = printer(*us)
        self.refused(409, "Unit 1 is an ACE Pro", [0, 1], "stock")
        self.assertEqual(p.scripts, [])

    def test_an_ace_2_on_the_port(self):
        u = acepro(0)
        self.fails(u, "No ACE Pro answers",
                   lambda p: p.wire.update({u.path: [Unit(9)]}))

    def test_another_ace_pro_on_the_port(self):
        u, other = acepro(0), acepro(9, "V1.3.856")
        self.fails(u, "reports firmware 1.3.856",
                   lambda p: p.wire.update({u.path: [other]}))
        self.assertEqual(other.writes, 0)

    def test_another_model_at_the_place(self):
        """Klipper names an ACE 2 at the socket after the start."""
        a, b = Unit(0), acepro(1)
        p = printer(a, b)

        def hook(line):
            if line == "ACE_FW_RESUME ACE=0":
                b.kind = "v2"
                b.key = b.__class__.shown_key.fget(acepro(1))
        p.on_script = hook
        st = self.run_batch([0, 1])
        self.assertIn("Another model", st["msg"])
        self.assertEqual(b.writes, 0)

    def test_print_starts_after_the_release(self):
        u = acepro(0)

        def prepare(p):
            p.on_script = lambda line: "RELEASE" in line and setattr(
                p, "print_state", "printing")
        self.fails(u, "A print is running", prepare)

    def test_print_starts_while_the_unit_is_woken(self):
        """After every check of the guard, before the first write."""
        u = acepro(0)
        real, asked, held = u.handle_pro, [], []

        def handle(payload):
            asked.append(payload)
            if b"iap_version" in payload:
                held[0].print_state = "printing"
            return real(payload)
        u.handle_pro = handle
        self.fails(u, "A print is running", held.append)
        self.assertFalse(any(b"iap_upgrade" in a for a in asked))

    def test_other_community_firmware_is_not_replaced(self):
        for fw in ("CV1.3.863", "CV1.3.900"):
            u = acepro(0, fw)
            printer(u)
            self.refused(409, "stays as it is", [0])
            self.untouched(u)

    def test_a_failed_hand_back_does_not_hide_a_failed_flash(self):
        for bad in ("reports", "mute"):
            u = acepro(0)
            setattr(u, bad, "V1.3.863" if bad == "reports" else True)

            def prepare(p):
                p.resume_fails = True
            _, st = self.fails(u, "Flash it again", prepare, wrote=True)
            self.assertNotIn("written and checked", st["msg"])

    def test_a_failed_hand_back_after_a_good_flash(self):
        u = acepro(0)

        def prepare(p):
            p.resume_fails = True
        self.fails(u, "written and checked", prepare, wrote=True)

    def test_unplugged_while_writing(self):
        u = acepro(0)
        u.fail_chunk = (500, "unplug")
        self.fails(u, "Leave", wrote=True)

    def test_mute_after_the_flash(self):
        u = acepro(0)
        u.mute = True
        self.fails(u, "answers no command", wrote=True)

    def test_another_version_after_the_flash(self):
        u = acepro(0)
        u.reports = "V1.3.863"
        self.fails(u, "did not report " + NEW, wrote=True)

    def test_download_for_the_card(self):
        u = acepro(0)
        p = printer(u)
        _, v = self.go(self.req("GET", "/acefw/versions"))
        self.assertEqual([r["version"] for r in v["pro_releases"]], [NEW])
        code, up = self.go(self.req("POST", "/acefw/download_pro",
                                    {"version": NEW}))
        self.assertEqual((code, up["name"], up["size"]),
                         (200, auto.PRO_FILE, len(PRO)))
        self.assertEqual(self.go(self.req("POST", "/acefw/download_pro",
                                          {"version": "9"}))[0], 400)
        p.github = "down"           # the staged file is used by the batch
        self.assertEqual(self.run_batch([0])["state"], "done")
        self.assertEqual((u.firmware, p.downloads), (NEW, 1))

    def test_a_flash_on_the_card_ends_the_old_result(self):
        """Repair by hand after a failed run: the page forgets the failure."""
        u = acepro(0)
        u.reports = "V1.3.863"
        printer(u)
        self.assertEqual(self.run_batch([0])["state"], "error")
        u.reports = None

        async def repair():
            up = (await self.req("POST", "/acefw/download_pro",
                                 {"version": NEW}))[1]
            body = {"ace": 0, "version": auto.PRO_IMAGE, "dry_run": True,
                    "upload_id": up["upload_id"], "md5": up["md5"]}
            seen = []
            for dry in (True, False):
                body["dry_run"] = dry
                code, _ = await self.req("POST", "/acefw/flash", body)
                self.assertEqual(code, 200)
                while main._acefw_card_running():
                    await asyncio.sleep(0.01)
                seen.append((await self.req(
                    "GET", "/acefw/auto/status"))[1]["state"])
            return seen
        self.assertEqual(self.go(repair()), ["error", "idle"])
        self.assertEqual(u.firmware, NEW)

    def test_ace_2_is_unchanged(self):
        self.assertEqual((auto.OPEN, auto.STOCK), ("1.1.60O", STOCKV))
        self.assertTrue(main._ACEFW_PRO[0].endswith(auto.PRO_FILE))


@unittest.skipUnless(fakes.real_file(auto.PRO_FILE), "no real file")
class RealFile(Case):
    def test_the_real_image(self):
        u = acepro(0)
        p = printer(u)
        fakes.use_real()
        p.pro_release = fakes.real_file(auto.PRO_FILE)
        self.assertEqual(self.run_batch([0])["state"], "done")
        self.assertEqual(u.firmware, NEW)
        self.assertTrue(os.path.exists(
            main._acefw_batch._cache(auto.PRO_FILE)))


if __name__ == "__main__":
    unittest.main()
