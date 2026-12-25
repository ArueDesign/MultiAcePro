"""Card UIDs in Spoolman and "create a spool", against the simulated server
and, with MULTIACE_SPOOLMAN_URL, also against a real one on this computer."""
import asyncio
import itertools
import json
import os
import unittest

import fakes
from fakes import World, call, main

_n = itertools.count(1)
_seed = os.urandom(3).hex().upper()


def uid():
    """A 7-byte card number no other test uses."""
    return "04%s%06X" % (_seed, next(_n))


class Case(unittest.TestCase):
    version, real = "0.27.1", ""
    native = True

    def setUp(self):
        self.w = World(self.version, self.real)
        self.w.__enter__()
        self.addCleanup(self.w.__exit__)
        self.p = self.w.printer
        self.brand = "Brand " + uid()       # fresh in a real database too

    def go(self, coro):
        return asyncio.run(coro)

    def form(self, **kw):
        return {"brand": self.brand, "material": "PLA", "name": "Black",
                "color": "#000000", "weight_g": 1000, **kw}

    async def sm(self, method, path, body=None):
        """Straight to Spoolman, past the backend."""
        async with main.httpx.AsyncClient() as c:
            r = await c.request(method, self.p.ace["spoolman_url"]
                                + "/api/v1" + path, json=body)
            r.raise_for_status()
            return r.json() if r.content else None

    async def made(self, **kw):
        code, out = await call("POST", "/spoolman/create", self.form(**kw))
        self.assertEqual(code, 200, out)
        self.assertEqual(out["warnings"], [])
        return out

    async def uids(self, smid):
        sp = await self.sm("GET", "/spool/%s" % smid)
        return main.spoolman_tags.native_uids(sp), \
            main.spoolman_tags.field_uids(sp)

    def problem(self, out, code, **values):
        """An error with a code the page translates."""
        self.assertEqual(out["detail"]["problem_codes"],
                         [{"code": code, "values": values}])
        for v in values.values():
            self.assertIn("#" + v, out["detail"]["problems"][0])

    def expect(self, *codes):
        """The codes in the store this server uses, none in the other."""
        codes = list(codes)
        return (codes, []) if self.native else ([], codes)


class Common(Case):
    """Runs for every kind of server, see the classes below."""

    def test_status(self):
        code, st = self.go(call("GET", "/spoolman/status"))
        self.assertEqual(code, 200)
        self.assertEqual(st["tag_store"],
                         "native" if self.native else "card_uids")
        self.assertRegex(st["version"], r"^0\.\d+")

    def test_create_links_adopts_binds(self):
        u = uid()
        self.p.slots[2]["uid"] = u

        async def job():
            out = await self.made(
                uid=u[:2] + ":" + u[2:].lower(), ace=0, slot=2,
                subtype="Matte", min_temp=190, max_temp=230, bed_min_temp=50,
                bed_max_temp=60, remaining_g=640)
            self.assertTrue(out["bound"] and out["filament_created"])
            self.assertEqual(self.p.binding, {"0_2": out["id"]})
            row = self.p.spools[out["id"]]
            for k, v in dict(
                    material="PLA", vendor=self.brand, color="000000",
                    subtype="Matte", label="Black", sku=u, weight_g=640,
                    min_temp=190, max_temp=230, bed_min_temp=50,
                    bed_max_temp=60, diameter_mm=1.75, density=1.24,
                    spoolman_id=out["spoolman_id"]).items():
                self.assertEqual(row[k], v, k)
            self.assertEqual(await self.uids(out["spoolman_id"]),
                             self.expect(u))
            fil = (await self.sm("GET", "/spool/" + out["spoolman_id"]))[
                "filament"]
            self.assertEqual(fil["settings_extruder_temp"], 210)
            self.assertEqual(fil["settings_bed_temp"], 55)
            self.assertEqual(json.loads(fil["extra"]["variant"]), "Matte")
        self.go(job())

    def test_reuses_vendor_and_filament(self):
        async def job():
            a = await self.made(subtype="Matte")
            b = await self.made(subtype="matte", brand=self.brand.upper(),
                                name="black")
            c = await self.made(color="FF0000", name="Red")
            self.assertEqual([x["filament_created"] for x in (a, b, c)],
                             [True, False, True])
            fa, fb, fc = [(await self.sm("GET", "/spool/" + x["spoolman_id"]))
                          ["filament"] for x in (a, b, c)]
            self.assertEqual(fa["id"], fb["id"])
            self.assertNotEqual(fa["id"], fc["id"])
            self.assertEqual(fa["vendor"]["id"], fc["vendor"]["id"])
        self.go(job())

    def test_known_tag_is_not_created_again(self):
        u = uid()

        async def job():
            a = await self.made(uid=u)
            before = len(await self.sm("GET", "/spool"))
            code, out = await call("POST", "/spoolman/create",
                                   self.form(uid=u, name="Other"))
            self.assertEqual(code, 409)
            self.problem(out, "taken", id=a["spoolman_id"])
            self.assertEqual(len(await self.sm("GET", "/spool")), before)
        self.go(job())

    def test_multi_colour_and_library(self):
        row = main.filament_library.get(
            "overture_pla_mattelightblue-yellow_1000_175_c")
        form = {k: v for k, v in main.filament_library._public(row).items()
                if k not in ("id", "spool_g")}

        async def job():
            code, a = await call("POST", "/spoolman/create",
                                 dict(form, library_id=row["id"]))
            self.assertEqual((code, a["warnings"]), (200, []))
            fil = (await self.sm("GET", "/spool/" + a["spoolman_id"]))[
                "filament"]
            self.assertEqual(fil["external_id"], row["id"])
            self.assertEqual(fil["multi_color_hexes"], "B8FFFF,FFF49E")
            self.assertEqual(fil["multi_color_direction"], "longitudinal")
            self.assertEqual(fil["spool_weight"], 155)
            loc = self.p.spools[a["id"]]
            self.assertEqual((loc["colors"], loc["color"]),
                             (["B8FFFF", "FFF49E"], "B8FFFF"))
            # The same row again: the same filament
            _, b = await call("POST", "/spoolman/create",
                              dict(form, library_id=row["id"]))
            self.assertFalse(b["filament_created"])
            # Changed by the user: no longer that library entry
            _, c = await call("POST", "/spoolman/create", dict(
                form, library_id=row["id"], name="Mine " + uid()))
            fil = (await self.sm("GET", "/spool/" + c["spoolman_id"]))[
                "filament"]
            self.assertNotIn("external_id", fil)
        self.go(job())

    def test_search_shows_tags_and_finds_them(self):
        u = uid()

        async def job():
            a = await self.made(uid=u, subtype="Silk")
            for q in (u, ":".join(u[i:i + 2] for i in range(0, 14, 2)),
                      self.brand + " black"):
                _, out = await call("GET", "/spoolman/search", params={"q": q})
                self.assertEqual([r["spoolman_id"] for r in out["rows"]],
                                 [a["spoolman_id"]], q)
            r = out["rows"][0]
            self.assertEqual((r["tags"], r["subtype"], r["colors"]),
                             ([u], "Silk", ["000000"]))
        self.go(job())

    def test_sweep_adopts_by_uid(self):
        u = uid()

        async def job():
            a = await self.made(uid=u)
            self.p.spools.clear()
            self.p.slots[1]["uid"] = u
            self.p.slots[3]["uid"] = uid()          # nobody knows this one
            res = await main._spoolman_sweep_tags()
            self.assertEqual(res, {"ok": True, "adopted": 1, "errors": []})
            sid = self.p.binding["0_1"]
            self.assertEqual(self.p.spools[sid]["spoolman_id"],
                             a["spoolman_id"])
            self.assertNotIn("0_3", self.p.binding)
        self.go(job())

    def tag(self, **args):
        return call("POST", "/macro", {"name": "ACE_SPOOL_TAG", "args": args})

    def test_tag_add_move_remove(self):
        u, v = uid(), uid()

        async def job():
            a, b = await self.made(uid=u), await self.made(name="B")
            sa, sb = a["spoolman_id"], b["spoolman_id"]
            code, out = await self.tag(ID=a["id"], ADD=v)
            self.assertEqual((code, out["spoolman"]["ok"]), (200, True))
            self.assertEqual(await self.uids(sa), self.expect(u, v))
            # Taken: refused before the printer hears of it
            n = len(self.p.gcode)
            code, out = await self.tag(ID=b["id"], ADD=u)
            self.assertEqual(code, 409)
            self.problem(out, "taken", id=sa)
            self.assertEqual(len(self.p.gcode), n)
            code, out = await self.tag(ID=b["id"], ADD=u, MOVE="1")
            self.assertEqual(out["spoolman"],
                             {"ok": True, "moved_from": [sa]})
            self.assertEqual(await self.uids(sa), self.expect(v))
            self.assertEqual(await self.uids(sb), self.expect(u))
            code, out = await self.tag(ID=b["id"], REMOVE=u)
            self.assertEqual((code, out["spoolman"]), (200, {"ok": True}))
            self.assertEqual(await self.uids(sb), ([], []))
            self.assertNotIn(u, self.p.codes(b["id"]))
        self.go(job())

    def test_both_cards_of_a_bambu_roll(self):
        """Klipper moves and removes a roll as one, so does Spoolman."""
        tray = "TRAY-" + "5C" * 16

        async def job():
            u, v, x = uid(), uid(), uid()
            a, b = await self.made(uid=u), await self.made(name="B")
            sa, sb = a["spoolman_id"], b["spoolman_id"]
            await self.tag(ID=a["id"], ADD=v)
            await self.tag(ID=a["id"], ADD=x)
            self.p.spools[a["id"]].update(
                sku=",".join((u, tray, v, x)), rolls={tray: [u, v]})
            code, _ = await self.tag(ID=b["id"], ADD=tray)
            self.assertEqual(code, 409)
            code, out = await self.tag(ID=b["id"], ADD=u, MOVE="1")
            self.assertEqual(out["spoolman"],
                             {"ok": True, "moved_from": [sa]})
            self.assertEqual(await self.uids(sa), self.expect(x))
            self.assertEqual(await self.uids(sb), self.expect(u, v))
            code, out = await self.tag(ID=b["id"], REMOVE=tray)
            self.assertEqual((code, out["spoolman"]), (200, {"ok": True}))
            self.assertEqual(await self.uids(sb), ([], []))
            self.assertEqual(self.p.codes(b["id"]), ["SM" + sb])
        self.go(job())

    def rolled(self):
        """A Bambu Lab roll with both cards on spool A in Spoolman. It was
        out of the printer; only side u was read since then."""
        u, v = (uid()[-8:] for _ in range(2))
        tray = "TRAY-" + os.urandom(16).hex().upper()

        async def job():
            a = await self.made(uid=u)
            await self.tag(ID=a["id"], ADD=v)
            self.p.spools[a["id"]]["sku"] = "%s,%s" % (u, tray)
            return a, await self.made(name="B")
        return u, v, tray, job

    def test_other_card_of_a_roll_that_was_out(self):
        u, v, tray, job = self.rolled()

        async def go():
            a, b = await job()
            sa, sb = a["spoolman_id"], b["spoolman_id"]
            # Klipper still knows both cards of this tray
            self.p.spools[a["id"]]["rolls"] = {tray: [u, v]}
            _, out = await self.tag(ID=b["id"], ADD=u, MOVE="1")
            self.assertEqual(out["spoolman"],
                             {"ok": True, "moved_from": [sa]})
            self.assertEqual(await self.uids(sa), ([], []))
            self.assertEqual(await self.uids(sb), self.expect(u, v))
            _, out = await self.tag(ID=b["id"], REMOVE=u)
            self.assertEqual(out["spoolman"], {"ok": True})
            # Now the other side is read
            self.p.spools.clear()
            self.p.slots[0]["uid"] = v
            res = await main._spoolman_sweep_tags()
            self.assertEqual((res["adopted"], self.p.binding), (0, {}))
        self.go(go())

    def test_other_card_was_never_read(self):
        """Then nobody can say it is the same roll: the answer names it."""
        u, v, tray, job = self.rolled()

        async def go():
            a, b = await job()
            self.p.spools[a["id"]]["rolls"] = {tray: [u]}
            _, out = await self.tag(ID=b["id"], ADD=u, MOVE="1")
            self.assertEqual(out["spoolman"], {
                "ok": True, "moved_from": [a["spoolman_id"]], "left": [v]})
            self.assertEqual(await self.uids(a["spoolman_id"]),
                             self.expect(v))
            _, out = await self.tag(ID=b["id"], REMOVE=u)
            self.assertEqual(out["spoolman"], {"ok": True})
        self.go(go())

    def test_printer_refuses_the_change(self):
        """Spoolman gets its links back."""
        u = uid()

        async def job():
            a, b = await self.made(uid=u), await self.made(name="B")
            self.p.fail = "ACE_SPOOL_TAG"
            for args in (dict(ID=b["id"], ADD=u, MOVE="1"),
                         dict(ID=a["id"], REMOVE=u)):
                code, _ = await self.tag(**args)
                self.assertEqual(code, 400)
                self.assertEqual(await self.uids(a["spoolman_id"]),
                                 self.expect(u))
                self.assertEqual(await self.uids(b["spoolman_id"]), ([], []))
                self.assertFalse(main._spoolman_lock.locked())
        self.go(job())

    def test_who_has_a_tag(self):
        u = uid()

        async def job():
            a = await self.made(uid=u)
            for q, want in ((u, a["spoolman_id"]), (uid(), None)):
                code, out = await call("GET", "/spoolman/tag",
                                       params={"uid": q})
                self.assertEqual((code, out), (200, {
                    "spool_id": want, "archived": False}))
            code, _ = await call("GET", "/spoolman/tag",
                                 params={"uid": "ABC-1"})
            self.assertEqual(code, 400)
        self.go(job())

    def test_two_adoptions_at_the_same_time(self):
        """With a printer that needs a moment for each command."""
        async def slow():
            await asyncio.sleep(0.02)
        self.p.on = {"ACE_SPOOL_IMPORT": slow}

        async def job():
            made = [await self.made(name=n) for n in "ABC"]
            self.p.spools.clear()
            self.p.imports.clear()
            got = await asyncio.gather(*(
                call("POST", "/spoolman/adopt",
                     {"spoolman_id": m["spoolman_id"]}) for m in made))
            for m, (code, out) in zip(made, got):
                self.assertEqual(code, 200, out)
                self.assertEqual(self.p.spools[out["id"]]["spoolman_id"],
                                 m["spoolman_id"])
            self.assertEqual(len(set(self.p.imports)), 3)
            self.assertFalse(any(map(os.path.exists, self.p.imports)))
        self.go(job())

    def test_tag_removed_while_a_sync_runs(self):
        u, v = uid(), uid()

        async def job():
            a = await self.made(uid=u)
            sa, store = a["spoolman_id"], main._spoolman_store
            row = self.p.spools[a["id"]]

            async def slow(*args):
                await asyncio.sleep(0.02)
                return await store(*args)
            main._spoolman_store = slow
            try:
                sync = asyncio.create_task(main._spoolman_sync(push=False))
                await asyncio.sleep(0.01)
                code, _ = await self.tag(ID=a["id"], REMOVE=u)
                self.assertEqual(code, 200)
                await sync
                self.assertEqual((row["sku"], await self.uids(sa)),
                                 ("", ([], [])))
                # The same from the console, where nothing can wait
                row["sku"] = u + "," + v

                async def console(*args):
                    row["sku"] = v
                    return await store(*args)
                main._spoolman_store = console
                await main._spoolman_sync(push=False)
                self.assertEqual((row["sku"], await self.uids(sa)),
                                 (v, self.expect(v)))
            finally:
                main._spoolman_store = store
        self.go(job())

    def test_sync_does_not_bring_a_row_back(self):
        async def job():
            a = await self.made()

            async def gone():
                self.p.spools.clear()
            rows = dict(self.p.spools)
            await gone()
            out = await main._spoolman_refresh_known(
                self.p.ace["spoolman_url"], rows, force=True)
            self.assertEqual((out, self.p.spools), ((0, "no changes"), {}))
            self.assertTrue(a["id"])
        self.go(job())

    def test_local_spool_takes_a_linked_tag(self):
        u = uid()

        async def job():
            a = await self.made(uid=u)
            self.p.spools["77"] = {"id": "77", "sku": ""}
            _, out = await self.tag(ID="77", ADD=u, MOVE="1")
            self.assertEqual(out["spoolman"],
                             {"ok": True, "moved_from": [a["spoolman_id"]]})
            self.assertEqual(await self.uids(a["spoolman_id"]), ([], []))
        self.go(job())

    def test_learned_code_goes_up(self):
        u, v = uid(), uid()

        async def job():
            a, b = await self.made(uid=u), await self.made(name="B")
            self.p.spools[a["id"]]["sku"] += "," + v
            self.p.spools[b["id"]]["sku"] = "AHPLRR-107"    # not a card
            real_sleep = asyncio.sleep
            main.asyncio.sleep = lambda s: real_sleep(0)
            try:
                main._card_kick()
                await main._card_kick_task
            finally:
                main.asyncio.sleep = real_sleep
            self.assertEqual(await self.uids(a["spoolman_id"]),
                             self.expect(u, v))
            self.assertEqual(await self.uids(b["spoolman_id"]), ([], []))
        self.go(job())

    def test_variant_and_temperatures_from_spoolman(self):
        async def job():
            a = await self.made(subtype="Matte", min_temp=200, max_temp=220)
            fid = (await self.sm("GET", "/spool/" + a["spoolman_id"]))[
                "filament"]["id"]
            sp = await self.sm("POST", "/spool", {"filament_id": fid})
            self.p.spools.clear()
            code, out = await call("POST", "/spoolman/adopt",
                                   {"spoolman_id": sp["id"]})
            row = self.p.spools[out["id"]]
            self.assertEqual((row["subtype"], row["min_temp"],
                              row["max_temp"]), ("Matte", 210, 210))
        self.go(job())


class NativeOnly(Case):
    def test_old_card_uids_links_still_count(self):
        """A link made before the upgrade: found, and removed in both."""
        u = uid()

        async def job():
            a = await self.made()
            await self.sm("POST", "/field/spool/card_uids",
                          {"name": "Card UIDs", "field_type": "text"})
            await self.sm("PATCH", "/spool/" + a["spoolman_id"], {
                "extra": {"card_uids": json.dumps("BB01," + u)}})
            code, _ = await call("POST", "/spoolman/create", self.form(uid=u))
            self.assertEqual(code, 409)
            self.p.spools[a["id"]]["sku"] = u
            await call("POST", "/macro", {"name": "ACE_SPOOL_TAG", "args": {
                "ID": a["id"], "REMOVE": u}})
            self.assertEqual(await self.uids(a["spoolman_id"]),
                             ([], ["BB01"]))
        self.go(job())

    def test_spoollink_decides_the_store(self):
        self.p.server_config = {"spoollink": {"tag_store": "card_uids"}}
        u = uid()

        async def job():
            _, st = await call("GET", "/spoolman/status")
            self.assertEqual(st["tag_store"], "card_uids")
            a = await self.made(uid=u)
            self.assertEqual(await self.uids(a["spoolman_id"]), ([], [u]))
        self.go(job())

    def test_conflict_is_reported_not_moved(self):
        u = uid()

        async def job():
            a, b = await self.made(uid=u), await self.made(name="B")
            self.p.spools[b["id"]]["sku"] = u
            await main._spoolman_sync(push=False)
            _, st = await call("GET", "/spoolman/status")
            self.assertEqual(st["tag_conflicts"], [{
                "id": b["id"], "uid": u, "spoolman_id": b["spoolman_id"],
                "holder_spool_id": int(a["spoolman_id"]),
                "holder_filament_id": None}])
            self.assertEqual(await self.uids(a["spoolman_id"]), ([u], []))
            # Only while the code is on the spool here
            self.p.spools[b["id"]]["sku"] = ""
            _, st = await call("GET", "/spoolman/status")
            self.assertEqual(st["tag_conflicts"], [])
            self.p.spools[b["id"]]["sku"] = u
            # The button of the page
            _, out = await call("POST", "/macro", {
                "name": "ACE_SPOOL_TAG",
                "args": {"ID": b["id"], "ADD": u, "MOVE": 1}})
            self.assertEqual(out["spoolman"], {
                "ok": True, "moved_from": [a["spoolman_id"]]})
            self.assertEqual(await self.uids(b["spoolman_id"]), ([u], []))
            _, st = await call("GET", "/spoolman/status")
            self.assertEqual(st["tag_conflicts"], [])
        self.go(job())

    def test_tag_of_an_archived_spool(self):
        u = uid()

        async def job():
            a, b = await self.made(uid=u), await self.made(name="B")
            await self.sm("PATCH", "/spool/" + a["spoolman_id"],
                          {"archived": True})
            code, out = await call("POST", "/spoolman/create",
                                   self.form(uid=u))
            self.assertEqual(code, 409)
            self.problem(out, "taken_archived", id=a["spoolman_id"])
            _, out = await call("GET", "/spoolman/tag", params={"uid": u})
            self.assertEqual(out, {"spool_id": a["spoolman_id"],
                                   "archived": True})
            del self.p.spools[a["id"]]
            _, out = await call("POST", "/macro", {
                "name": "ACE_SPOOL_TAG",
                "args": {"ID": b["id"], "ADD": u, "MOVE": 1}})
            self.assertEqual(out["spoolman"]["moved_from"],
                             [a["spoolman_id"]])
        self.go(job())


    def test_create_with_the_tag_of_an_archived_spool(self):
        u = uid()
        self.p.slots[0]["uid"] = u

        async def job():
            a = await self.made(uid=u)
            await self.sm("PATCH", "/spool/" + a["spoolman_id"],
                          {"archived": True})
            b = await self.made(uid=u, name="B", ace=0, slot=0, move=True)
            self.assertEqual(await self.uids(a["spoolman_id"]), ([], []))
            self.assertEqual(await self.uids(b["spoolman_id"]), ([u], []))
            self.assertEqual(self.p.binding, {"0_0": b["id"]})
            self.assertEqual((self.p.codes(a["id"]), self.p.codes(b["id"])),
                             ([], [u]))
        self.go(job())


class Native(Common, NativeOnly):
    pass


class Old(Common):
    """Before 0.27: no tag table, ?tag= is ignored and returns everything."""
    version, native = "0.22.1", False


@unittest.skipUnless(fakes.REAL_SPOOLMAN, "MULTIACE_SPOOLMAN_URL is not set")
class Real(Common, NativeOnly):
    real = fakes.REAL_SPOOLMAN


class Refusals(Case):
    def test_outage_is_not_an_unknown_tag(self):
        u = uid()

        async def job():
            a = await self.made(uid=u)
            sid = a["id"]
            self.w.sm.up = False
            code, out = await call("POST", "/spoolman/create",
                                   self.form(uid=uid()))
            self.assertEqual(code, 502)
            self.assertIn("not reachable", out["detail"])
            # Taking a tag off waits for Spoolman, adding one does not
            n = len(self.p.gcode)
            code, _ = await call("POST", "/macro", {
                "name": "ACE_SPOOL_TAG", "args": {"ID": sid, "REMOVE": u}})
            self.assertEqual((code, len(self.p.gcode)), (502, n))
            code, out = await call("POST", "/macro", {
                "name": "ACE_SPOOL_TAG", "args": {"ID": sid, "ADD": uid()}})
            self.assertEqual((code, out["spoolman"]["ok"]), (200, False))
            # A move would be undone by the next read of the tag
            self.p.spools["9"] = {"id": "9", "sku": "", "spoolman_id": "9"}
            n = len(self.p.gcode)
            for new in ("9", "10"):
                self.p.spools[new] = {"id": new, "sku": "",
                                      "spoolman_id": "9" if new == "9" else ""}
                code, _ = await call("POST", "/macro", {
                    "name": "ACE_SPOOL_TAG",
                    "args": {"ID": new, "ADD": u, "MOVE": 1}})
                self.assertEqual((code, len(self.p.gcode)), (502, n))
            self.assertFalse(main._spoolman_lock.locked())
            # The sweep keeps trying
            self.p.spools.clear()
            self.p.slots[0]["uid"] = u
            res = await main._spoolman_sweep_tags()
            self.assertEqual((res["adopted"], len(res["errors"])), (0, 1))
            self.w.sm.up = True
            res = await main._spoolman_sweep_tags()
            self.assertEqual(res["adopted"], 1)
            # Status keeps the last known store
            self.w.sm.up = False
            main._sm_info["ts"] = 0.0
            _, st = await call("GET", "/spoolman/status")
            self.assertEqual((st["tag_store"], st["version"]),
                             ("native", "0.27.1"))
        self.go(job())

    def test_spoolman_says_no(self):
        """422 with its reason: it does answer. The tag stays linked."""
        u = uid()

        async def job():
            a, b = await self.made(uid=u), await self.made(name="B")
            self.w.sm.refuse = ("/spool/%s/tag" % b["spoolman_id"], 400,
                                "no room")
            n = len(self.p.gcode)
            code, out = await call("POST", "/macro", {
                "name": "ACE_SPOOL_TAG",
                "args": {"ID": b["id"], "ADD": u, "MOVE": 1}})
            self.assertEqual((code, len(self.p.gcode)), (422, n))
            self.assertIn("no room", out["detail"])
            self.assertEqual(self.w.sm.tags, {u: int(a["spoolman_id"])})
            self.w.sm.refuse = ("/filament", 400, "bad filament")
            code, out = await call("POST", "/spoolman/create",
                                   self.form(name="C"))
            self.assertEqual(code, 422)
            self.assertIn("bad filament", out["detail"])
        self.go(job())

    def test_variant_field_of_another_type(self):
        """A list of choices the user made: the sub-type stays out."""
        self.w.sm.fields["filament"]["variant"] = "choice"

        async def job():
            out = await self.made(subtype="Matte")
            self.assertEqual(self.w.sm.filaments[1]["extra"], {})
            self.assertEqual(self.p.spools[out["id"]]["subtype"], "Matte")
        self.go(job())

    def test_empty_roll_needs_the_full_weight(self):
        """Asked before a vendor or filament is made."""
        async def job():
            code, out = await call("POST", "/spoolman/create", self.form(
                weight_g=None, remaining_g=0))
            self.assertEqual(code, 400)
            self.problem(out, "full_weight")
            self.assertEqual(self.w.sm.calls, [])
            out = await self.made(weight_g=1000, remaining_g=0)
            self.assertEqual(self.p.spools[out["id"]]["weight_g"], 0)
        self.go(job())

    def test_another_roll_in_the_slot(self):
        u = uid()

        async def job():
            for here, sent in ((uid(), u), ("", u), (u, "")):
                self.p.slots[1]["uid"] = here
                code, out = await call("POST", "/spoolman/create", self.form(
                    uid=sent, ace=0, slot=1))
                self.assertEqual(code, 409)
                self.problem(out, "slot_changed")
            self.assertEqual(self.w.sm.calls, [])

            # Changed while the spool is made: it is not bound
            async def swap():
                self.p.slots[1]["uid"] = uid()
            self.p.slots[1]["uid"] = u
            self.p.on = {"ACE_SPOOL_IMPORT": swap}
            code, out = await call("POST", "/spoolman/create", self.form(
                uid=u, ace=0, slot=1))
            self.assertEqual((code, out["bound"], self.p.binding),
                             (200, False, {}))
            self.assertIn("another roll", out["warnings"][0])
        self.go(job())

    def test_sweep_remembers_only_unknown_spools(self):
        u = uid()

        async def job():
            await self.made(uid=u)
            self.p.spools.clear()
            self.p.slots[0]["uid"] = u
            self.p.slots[1]["sku"] = "SM999"
            for cmd in ("ACE_SPOOL_IMPORT", "ACE_SPOOL_ASSIGN"):
                self.p.fail = cmd
                res = await main._spoolman_sweep_tags()
                self.assertEqual(res["adopted"], 0)
                self.assertEqual(main._sweep_tried, {"0_1|code": "sm999"})
            self.p.fail, self.p.ignore = None, "ACE_SPOOL_IMPORT"
            self.p.spools.clear()
            await main._spoolman_sweep_tags()
            self.assertEqual(main._sweep_tried, {"0_1|code": "sm999"})
            self.p.ignore = None
            res = await main._spoolman_sweep_tags()
            self.assertEqual(res, {"ok": True, "adopted": 1, "errors": []})
        self.go(job())

    def test_bad_forms(self):
        async def job():
            for kw, word in (
                    (dict(material=" "), "material"),
                    (dict(color="red"), "colour"),
                    (dict(weight_g=-1), "weight"),
                    (dict(weight_g=500, remaining_g=900), "remaining"),
                    (dict(min_temp=900), "nozzle"),
                    (dict(uid="AHPLRR-107"), "card number"),
                    (dict(material="NEWSTUFF"), "density"),
                    (dict(ace=0), "belong together"),
                    (dict(ace=7, slot=0), "no such slot"),
                    (dict(brand="x" * 65), "longer")):
                code, out = await call("POST", "/spoolman/create",
                                       self.form(**kw))
                self.assertEqual(code, 400, kw)
                text = out["detail"]
                if word == "density":
                    self.assertEqual(text["problem_codes"][0]["code"], word)
                    text = text["problems"][0]
                self.assertIn(word, text, kw)
            self.p.ace["spool_mode"] = "local"
            code, _ = await call("POST", "/spoolman/create", self.form())
            self.assertEqual(code, 400)
            self.assertEqual(self.w.sm.calls, [])
        self.go(job())

    def test_density(self):
        """A variant takes the value of its family, the form the rest."""
        async def job():
            for kw, want in ((dict(material="PLA+"), 1.24),
                             (dict(material="PCL", density=1.145), 1.145),
                             (dict(material="PETG", density=4), 4)):
                await self.made(name=kw["material"], **kw)
                self.assertEqual(
                    self.w.sm.filaments[len(self.w.sm.filaments)]["density"],
                    want)
        self.go(job())

    def test_gcode_text(self):
        """What a name may have; the quote would end the G-code word."""
        kv = main._gcode_kv
        self.assertEqual(kv("LABEL", "Santa's red 50%"),
                         'LABEL="Santa\u2019s red 50%"')
        self.assertEqual(kv("LABEL", "a'b"), "LABEL=a\u2019b")
        self.assertEqual(kv("LABEL", 'x"; M104 S300 #*'),
                         'LABEL="x M104 S300 "')

    def test_nothing_is_invented(self):
        async def job():
            out = await self.made(name=None, color=None, weight_g=None,
                                  brand=None)
            fil = self.w.sm.filaments[1]
            self.assertEqual(
                {k: v for k, v in fil.items() if k not in ("id", "extra")},
                {"material": "PLA", "density": 1.24, "diameter": 1.75})
            self.assertEqual(self.w.sm.vendors, {})
            self.assertEqual(self.p.spools[out["id"]]["vendor"], "")
        self.go(job())

    def test_spool_exists_but_printer_fails(self):
        self.p.fail = "ACE_SPOOL_ASSIGN"
        u = self.p.slots[0]["uid"] = uid()
        code, out = self.go(call("POST", "/spoolman/create",
                                 self.form(uid=u, ace=0, slot=0)))
        self.assertEqual((code, out["bound"], len(out["warnings"])),
                         (200, False, 1))
        self.assertEqual(self.w.sm.tags, {u: 1})

    def test_other_macros_do_not_touch_spoolman(self):
        async def job():
            code, out = await call("POST", "/macro",
                                   {"name": "ACE_TAG_FORMATS_RELOAD"})
            self.assertNotIn("spoolman", out)
            self.p.spools["1"] = {"id": "1", "sku": "ABC-1",
                                  "spoolman_id": "1"}
            await call("POST", "/macro", {"name": "ACE_SPOOL_TAG", "args": {
                "ID": "1", "REMOVE": "ABC-1"}})
            self.assertEqual(self.w.sm.calls, [])
        self.go(job())

    def test_learned_lines_start_the_push(self):
        for line in ("// [multiACE] spool #12: learned card UID 04AABB",
                     "[multiACE] spool #3: learned tag code 04AABBCCDDEE01"):
            self.assertTrue(main._SPOOL_LEARNED_RE.search(line), line)

    def test_versions(self):
        for v, want in (("0.27.0", 1), ("v0.27.1", 1), ("0.26.9", 0),
                        ("1.0", 1), ("0.28.0-dev", 1), ("unknown", 0),
                        ("", 0)):
            self.assertEqual(main.spoolman_tags.has_native(v), bool(want), v)


del Common, NativeOnly      # only their combinations above are test cases

if __name__ == "__main__":
    unittest.main()
