"""ACE firmware in one step, for one to four units (MultiAce Pro).

What it does
  1. Gets a stock 1.1.31 image: the file the user uploaded, the checked copy
     kept from an earlier run, or a rebuild from Simon-CR's published
     ACE2-Open 1.1.61O baseline (rebuild_stock). No Anycubic firmware ships
     with this project; the rebuild happens on the user's own printer.
  2. Checks size, CRC and md5 of the source, of the stock image and of the
     patched ACE2-Open 1.1.60O image. If one differs, nothing is flashed.
  3. Flashes the chosen units one after another through the same internal
     path the ACE firmware card uses (release the port, flash, verify,
     resume). Before each unit: idle checks. Between release and the first
     written byte: the print state again, and the serial number of the unit
     on the opened port (confirm_unit). Stops at the first failure.

The first ACE Pro (Gen 1) goes the same way with its own image and flasher:
the community firmware CV1.3.871 (OpenCubic by Jupsi with the reader tunnel by
Godless50), which decodes the tags of Bambu Lab and others by itself. The
image is the user's upload, the kept copy or a download from Godless50's
repository, and must match ace1_flash.KNOWN_FIRMWARE. The way back is the
unit's own card with a stock file of the user. The unit has no serial number:
its USB socket names it, and the answer in its own protocol proves the model.

This module holds no HTTP and no Klipper code. main.py passes an `io` object
(see AutoUpdate), so the tests drive it with a simulated printer.

Status fields (GET /api/acefw/auto/status): `index` counts from 1 (0 = no
unit yet), `ace` is the internal unit index (from 0), `pct` belongs to the
unit being written and is null when it is not known.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import hashlib
import json
import logging
import os
import re
import time

_log = logging.getLogger("multiace")

BASELINE = "1.1.61O-baseline"
STOCK = "1.1.31"
OPEN = "1.1.60O"
STOCK_FILE = "ACE2_V1.1.31_20260306.bin"
MAX_UNITS = 4

PRO_IMAGE = "1.3.871-tunnel"        # key in ace1_flash.KNOWN_FIRMWARE
PRO_OPEN = "CV1.3.871"              # what the unit reports with it
PRO_FROM = ("1.3.856", "1.3.863")   # stock versions it was installed over
PRO_FILE = "ACE_V1.3.863_tunnel_ops.bin"
PRO_PRIME = 12                      # tries to wake the unit, 1.3 s or more each
PRO_FILE_HINT = (
    "Nothing was flashed. You can use the file %s instead: choose it on the "
    "card of the ACE Pro under Devices, Update firmware, and start again."
    % PRO_FILE)

OWN_FILE_HINT = (
    "Nothing was flashed. You can use your own stock file instead: open "
    "Devices, Update firmware, choose Anycubic's ACE2_V1.1.31_20260306 "
    "(.swu or .bin) and start the update again.")
CARD_HINT = "Open Devices and press Update firmware on the card of this unit."

# The places where the 1.1.61O baseline differs from stock 1.1.31 and that
# are not a hook of the ACE2-Open 1.1.60O patch file: (file offset, bytes in
# the baseline, bytes in the stock image).
RESTORE = (
    (0x0519C, "0ef0b3ba", "007888b1"),
    (0x06216, "38", "88"),
    (0x0621C, "04", "0e"),
    (0x06220, "ac", "7c"),
    (0x076F8, "00bf", "e4d5"),
    (0x07724, "00bf", "ced0"),
    (0x10C25, "36314f00", "33310000"),      # version text
)


class AutoError(Exception):
    """User-facing message; `status` is the HTTP code for a refused start."""

    def __init__(self, detail: str, status: int = 409):
        super().__init__(detail)
        self.status = status


# ------------------------------------------------------------------ images

def check_image(data: bytes, version: str, what: str) -> None:
    """Size, CRC and md5 against the tested-images list, or AutoError."""
    import ace2_ota
    e = ace2_ota.KNOWN_FIRMWARE[version]
    md5 = hashlib.md5(data).hexdigest()
    if len(data) != e["size"]:
        raise AutoError("%s has %d bytes, expected %d."
                        % (what, len(data), e["size"]))
    if not e.get("md5") or md5 != e["md5"]:
        raise AutoError("%s has the wrong md5 (%s, expected %s)."
                        % (what, md5, e.get("md5")))
    crc = ace2_ota.crc16_kermit(data)
    if crc != e["crc"]:
        raise AutoError("%s has the wrong CRC (0x%04X, expected 0x%04X)."
                        % (what, crc, e["crc"]))


def _patch_spec() -> dict:
    import ace2_ota
    path = os.path.join(os.path.dirname(os.path.abspath(ace2_ota.__file__)),
                        ace2_ota.PATCH_SPECS[OPEN])
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise AutoError("The ACE2-Open patch file cannot be read (%s)." % e)


def rebuild_stock(baseline: bytes) -> bytes:
    """Anycubic's stock 1.1.31 out of the published ACE2-Open 1.1.61O
    baseline: drop the appended code, put the stock bytes back at every
    changed place. Every place must hold exactly the bytes the baseline is
    known to have there, and the result must be the stock image by md5."""
    import ace2_ota
    check_image(baseline, BASELINE, "The downloaded file")
    spec = _patch_spec()
    if spec["base_md5"] != ace2_ota.KNOWN_FIRMWARE[STOCK]["md5"]:
        raise AutoError("The ACE2-Open patch file is for another stock image.")
    magic = ace2_ota._UID_PATCH_MAGIC
    if baseline[-len(magic):] != magic:
        raise AutoError("The downloaded file has no firmware trailer.")
    body = bytearray(baseline[:spec["base_size"] - len(magic)])
    # A hook of the 1.1.60O patch sits at the same place in the baseline.
    sites = list(RESTORE) + [(h["file_offset"], h["replace_hex"],
                              h["expect_hex"]) for h in spec["hooks"]]
    done = set()
    for off, there, stock in sites:
        a, b = bytes.fromhex(there), bytes.fromhex(stock)
        span = set(range(off, off + len(a)))
        if len(a) != len(b) or span & done or off + len(a) > len(body):
            raise AutoError("The rebuild table is not valid at 0x%X." % off)
        if bytes(body[off:off + len(a)]) != a:
            raise AutoError("The downloaded file has other bytes than "
                            "expected at 0x%X." % off)
        body[off:off + len(a)] = b
        done |= span
    out = bytes(body) + magic
    check_image(out, STOCK, "The rebuilt stock file")
    return out


def build_open(stock: bytes) -> bytes:
    """ACE2-Open 1.1.60O from the stock image, with multiACE's own patcher."""
    import ace2_ota
    check_image(stock, STOCK, "The stock file")
    try:
        fw = ace2_ota.apply_open_patch(stock, OPEN)
        ace2_ota.check_known(fw)
    except ace2_ota.FlashError as e:
        raise AutoError("The ACE2-Open patch failed: %s" % e)
    check_image(fw.data, OPEN, "The patched ACE2-Open file")
    return fw.data


def read_stock(path) -> bytes | None:
    """The stock 1.1.31 image in a .bin or unlocked .swu, else None."""
    import ace2_ota
    try:
        data = ace2_ota.load_image(str(path), "").data
        check_image(data, STOCK, "The file")
        return data
    except Exception:
        return None


def check_pro(data: bytes) -> bytes:
    """The ACE Pro community image, byte for byte the listed one."""
    import ace1_flash
    e = ace1_flash.KNOWN_FIRMWARE[PRO_IMAGE]
    if (len(data) != e["size"] or hashlib.md5(data).hexdigest() != e["md5"]
            or ace1_flash.crc16_mcrf4xx(data) != e["crc"]):
        raise AutoError("The ACE Pro firmware file is not the listed one "
                        "(size or checksum differs).")
    return data


def read_pro(path) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return check_pro(f.read())
    except Exception:
        return None


# ------------------------------------------------------- the unit on the wire

def confirm_pro(port: str, firmware: str) -> None:
    """An ACE Pro answers on `port` in its own protocol and runs the firmware
    that Klipper showed. An ACE 2 does not speak this protocol."""
    import ace1_flash
    transport = ace1_flash.Gen1Transport(port)
    try:
        info = (transport.rpc("get_info")
                if transport.prime(tries=PRO_PRIME) else None)
        got = _norm(ace1_flash._fw_version(info))
        if not got:
            raise AutoError("No ACE Pro answers on this port. Nothing was "
                            "written. " + CARD_HINT)
        if got != firmware:
            raise AutoError("The unit on this port reports firmware %s, not "
                            "%s. Nothing was written. Check the list again."
                            % (got, firmware))
    finally:
        transport.close()


def confirm_unit(port: str, key: str, rounds: int = 8,
                 window: float = 0.25) -> None:
    """Prove that exactly the unit `key` ('uid:...') answers on `port`.

    DISCOVER goes to address 0, where every ACE 2 on a cable listens after
    power-on, and each answers with its own hardware id. One id = one unit.
    Several ids, or answers that destroy each other, mean a daisy chain: the
    flasher also talks to address 0 and would write to all of them at once.
    Two clean rounds in a row are required."""
    import ace2_ota
    transport = ace2_ota.ACE2Transport(port)
    try:
        ser, seen, clean = transport.ser, set(), 0
        for _ in range(rounds):
            pkt = ace2_ota.build_packet(0, b"", transport._next_seq())
            ser.reset_input_buffer()
            ser.write(pkt)
            ser.flush()
            buf, ids, noise = bytearray(), [], False
            end = time.monotonic() + window
            while time.monotonic() < end:
                if not ser.in_waiting:
                    time.sleep(0.005)
                    continue
                buf.extend(ser.read(ser.in_waiting))
                while len(buf) > 4:
                    p, n = ace2_ota.parse_response(buf)
                    if not n:
                        break
                    buf = buf[n:]
                    if p is None:
                        noise = True
                    elif p["cmd"] == 0:
                        f = ace2_ota.pb_decode(p["payload"])
                        words = [int(ace2_ota.get_field(f, i, 0) or 0)
                                 for i in (1, 2, 3)]
                        if any(words):
                            ids.append("uid:" + "-".join(
                                "%08x" % w for w in words))
            seen.update(ids)
            if len(seen) > 1:
                raise AutoError(
                    "More than one ACE 2 Pro answers on this cable (daisy "
                    "chain). Nothing was written. Connect the unit alone on "
                    "its cable to flash it.")
            if seen and key not in seen:
                raise AutoError(
                    "Another unit answers on this port than the one that was "
                    "chosen. Nothing was written.")
            clean = clean + 1 if len(ids) == 1 and not noise and not buf else 0
            if clean == 2:
                return
        raise AutoError(
            "The unit did not confirm its serial number. Nothing was written. "
            + CARD_HINT)
    finally:
        transport.close()


# ------------------------------------------------------------- printer state

# Klipper's print_stats states that are not a print. Anything else, also a
# missing value, refuses the update.
_IDLE_PRINT = ("standby", "complete", "cancelled", "error")
_IDLE_CALIBRATION = ("", "idle", "complete", "cancelled", "failed")
_MOVING_SLOT = ("identifying", "preload", "preloading", "feeding", "shifting",
                "rollback", "rollback_assisting", "unwinding", "unloading")


def print_blocker(raw: dict) -> str:
    """Why the print state forbids an update, '' when it does not."""
    st = str(((raw or {}).get("print_stats") or {}).get("state") or "").lower()
    if st == "printing":
        return "A print is running."
    if st == "paused":
        return "A print is paused."
    if st not in _IDLE_PRINT:
        return "The print state of the printer is not known."
    return ""


def action_blocker(snap: dict, moving: bool = True) -> str:
    """Filament action, tag read, insert, calibration or movement that is
    going on now; '' when the printer rests. moving=False leaves out the
    general 'a command is running' signs (our own release command sets
    them)."""
    raw, state = snap.get("raw") or {}, snap.get("state") or {}
    ace = raw.get("ace")
    if not isinstance(ace, dict) or not ace:
        return "multiACE does not answer."
    if moving:
        idle = str((raw.get("idle_timeout") or {}).get("state") or "").lower()
        if idle not in ("idle", "ready"):
            return "The printer is busy (moving, loading or unloading)."
        if snap.get("homing"):
            return "The printer is moving."
    if ace.get("swap_in_progress") or ace.get("unload_all_active") \
            or any((ace.get("head_loading") or {}).values()):
        return "Filament is being loaded or unloaded."
    if (state.get("bg_swap") or {}).get("busy"):
        return "A filament change is running."
    for head in state.get("toolheads") or []:
        cs = str(head.get("channel_state") or "")
        if cs.startswith(("load_", "unload_", "preload_", "manual_sta_")) \
                and not cs.endswith(("_finish", "_fail")):
            return "Filament is being loaded or unloaded."
    if (state.get("tag_op") or {}).get("busy"):
        return "A spool tag is being read or written."
    cal = (state.get("calibration") or {}).get("state")
    if str(cal or "").lower() not in _IDLE_CALIBRATION:
        return "A length calibration is open. Finish or cancel it first."
    if state.get("locate_busy"):
        return "A unit is being located."
    for unit in state.get("aces") or []:
        for slot in unit.get("slots") or []:
            if str(slot.get("status") or "").lower() in _MOVING_SLOT:
                return "A spool is being inserted or moved."
    return ""


def _norm(v) -> str:
    return str(v or "").strip().lstrip("Vv")


def _nums(v) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", _norm(v))[:3])


def is_pro(unit: dict) -> bool:
    """The first ACE Pro (Gen 1), also while it is offline."""
    return (unit.get("flash_engine") == "iap_v1"
            or str(unit.get("protocol") or "").lower() == "v1")


def why_new(unit: dict) -> str:
    return ("This unit already has community firmware (%s) that reads the "
            "tags of other brands. It stays as it is."
            % _norm(unit.get("firmware")))


def unit_unsupported(unit: dict) -> str:
    """Why this unit can never take this update as it is; '' when it can.
    Only what is known for sure: an ACE 2 without a connection is not
    unsupported, it is offline."""
    engine = str(unit.get("flash_engine") or "")
    if engine == "iap_v1":
        return ""
    if engine == "ace2k":
        return ("This unit runs ace2k. Flash the stock firmware 1.1.31 "
                "first. " + CARD_HINT)
    if unit.get("chained"):
        return ("This unit is on an ACE 2 daisy chain. The flasher reaches "
                "every unit on a shared cable at once, so it cannot update "
                "one of them. Connect the unit alone on its cable, switch "
                "the daisy chain off under Devices and restart the firmware.")
    if engine != "ota_v2" and unit.get("connected"):
        return "This unit is not an ACE 2 Pro."
    return ""


def firmware_unsupported(unit: dict) -> str:
    """The same for what a connected unit reports about itself."""
    import ace2_ota
    fw = _norm(unit.get("firmware"))
    if not fw or fw.lower() == "unknown":
        return "The unit did not report its firmware version. " + CARD_HINT
    if is_pro(unit):
        if fw in PRO_FROM or fw.upper().startswith("CV"):
            return ""
        return ("The unit reports firmware %s. The tag firmware was only "
                "installed over %s so far. %s"
                % (fw, " and ".join(PRO_FROM), CARD_HINT))
    if ace2_ota.is_shim_version(fw) or not ace2_ota.flash_source_known(fw):
        return ("The unit reports firmware %s, which is not on the list of "
                "versions this update was made for. %s" % (fw, CARD_HINT))
    if not str(unit.get("unit_key") or "").startswith("uid:"):
        return ("The unit did not report its serial number, so it cannot be "
                "told apart from another one. " + CARD_HINT)
    return ""


def unit_blocker(unit: dict) -> str:
    """Why this one unit must not be flashed now (it could later)."""
    dryer = str((unit.get("dryer") or {}).get("status") or "stop").lower()
    if dryer != "stop" or unit.get("auto_dry_running"):
        return "The dryer of this unit is on. Stop it first."
    if unit.get("fw_hold"):
        return "This unit is held for another firmware update."
    if str(unit.get("status") or "").lower() != "ready":
        return "This unit is busy."
    return ""


# ------------------------------------------------------------------- the run

class AutoUpdate:
    """One batch update at a time.

    io (all async unless noted):
      state()            {"raw": Klipper status, "state": parsed state,
                         "homing": bool}, fresh from the printer
      manual_running()   (sync) a flash of the ACE firmware card is running
      staged()           (sync) path of the uploaded file, or None
      fetch_baseline()   bytes of the published 1.1.61O baseline
      fetch_pro()        bytes of the published ACE Pro community image
      stage(name, data)  (sync) put a file in the staging slot -> upload id
      flash(p, guard, progress)
                         the card's flash path; returns its status dict
      data_dir           (attribute) folder for the checked stock copy
    """

    POLL_S = 2.0
    SETTLE_S = 180.0        # a tag read or insert may finish in this time
    OFFLINE_S = 45.0        # reconnect after another unit's flash
    ONLINE_S = 90.0         # the flashed unit comes back

    def __init__(self, io):
        self.io = io
        self.running = False
        self._inside = contextvars.ContextVar("acefw_auto", default=False)
        self._task = None
        self.status = self._blank()

    @staticmethod
    def _blank() -> dict:
        return {"state": "idle", "ace": None, "index": 0, "total": 0,
                "pct": None, "msg": "", "target": "", "dry_run": False,
                "results": []}

    def forget(self) -> None:
        """Drop the result of the last run: a unit is changed by hand."""
        if not self.running:
            self.status = self._blank()

    def blocks_others(self) -> bool:
        """True for every request that is not this run's own."""
        return self.running and not self._inside.get()

    def _say(self, state=None, msg=None, pct=None) -> None:
        if state:
            self.status["state"] = state
        if msg is not None:
            self.status["msg"] = msg
        self.status["pct"] = pct

    # -- the stock file ---------------------------------------------------
    def _cache(self, name: str = STOCK_FILE) -> str:
        return os.path.join(self.io.data_dir, "acefw", name)

    def keep_stock(self, data: bytes) -> None:
        """Keep a checked stock image: the way back without a download."""
        try:
            check_image(data, STOCK, "The stock file")
        except Exception as e:
            _log.warning("acefw auto: stock copy not kept: %s", e)
            return
        self._keep(self._cache(), data)

    @staticmethod
    def _keep(path: str, data: bytes) -> None:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".new"
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except Exception as e:
            _log.warning("acefw auto: %s not kept: %s", path, e)

    def _local_pro(self):
        path = self.io.staged()
        return (read_pro(path) if path else None) \
            or read_pro(self._cache(PRO_FILE))

    async def _prepare_pro(self) -> bytes:
        """The checked ACE Pro image: upload, kept copy or download."""
        data = await asyncio.to_thread(self._local_pro)
        if data is not None:
            return data
        try:
            self._say(msg="Downloading the ACE Pro firmware from GitHub.")
            data = check_pro(await self.io.fetch_pro())
        except Exception as e:
            raise AutoError("The firmware file could not be prepared: %s %s"
                            % (str(e).rstrip(". ") + ".", PRO_FILE_HINT))
        await asyncio.to_thread(self._keep, self._cache(PRO_FILE), data)
        return data

    def _local_stock(self):
        """The user's upload first, then the kept copy (checked again)."""
        path = self.io.staged()
        data = read_stock(path) if path else None
        return data or read_stock(self._cache())

    async def _prepare(self, target: str) -> bytes:
        """The stock image, with every image of this run checked."""
        try:
            stock = await asyncio.to_thread(self._local_stock)
            if stock is None:
                self._say(msg="Downloading the ACE2-Open baseline from "
                              "GitHub.")
                baseline = await self.io.fetch_baseline()
                self._say(msg="Rebuilding the stock file and checking it.")
                stock = await asyncio.to_thread(rebuild_stock, baseline)
            else:
                await asyncio.to_thread(check_image, stock, STOCK,
                                        "The stock file")
            if target == OPEN:
                await asyncio.to_thread(build_open, stock)
        except Exception as e:
            raise AutoError("The firmware file could not be prepared: %s %s"
                            % (str(e).rstrip(". ") + ".", OWN_FILE_HINT))
        await asyncio.to_thread(self.keep_stock, stock)
        return stock

    # -- what the page shows ----------------------------------------------
    async def _snap(self) -> dict:
        try:
            snap = await self.io.state()
        except Exception as e:
            raise AutoError("The printer does not answer (%s)."
                            % (str(e) or type(e).__name__), 503)
        if not isinstance((snap or {}).get("state"), dict):
            raise AutoError("The printer does not answer.", 503)
        return snap

    @staticmethod
    def _blocked(snap: dict) -> str:
        return print_blocker(snap.get("raw")) or action_blocker(snap)

    @staticmethod
    def _describe(unit: dict, blocked: str) -> tuple:
        """(state, reason) of one unit."""
        why = unit_unsupported(unit)
        if why:
            return "unsupported", why
        if not unit.get("connected"):
            return "offline", (unit.get("connect_error")
                               or "This unit is not connected.")
        why = firmware_unsupported(unit)
        if why:
            return "unsupported", why
        fw = _norm(unit.get("firmware"))
        if fw == (PRO_OPEN if is_pro(unit) else OPEN):
            return "current", ""
        busy = blocked or unit_blocker(unit)
        if is_pro(unit) and fw not in PRO_FROM:
            return "newer", busy or why_new(unit)
        if not is_pro(unit) and _nums(fw) > _nums(OPEN):
            return "newer", busy
        return ("busy", busy) if busy else ("can_update", "")

    async def overview(self) -> dict:
        snap = await self._snap()
        blocked = self._blocked(snap)
        if self.running or self.io.manual_running():
            blocked = "A firmware update is running."
        base = 1 if snap["state"].get("display_index_base") else 0
        units = []
        for u in snap["state"].get("aces") or []:
            if not u.get("connected") and not u.get("unit_key"):
                continue                                # a free place
            state, why = self._describe(u, blocked)
            pro = is_pro(u)
            units.append({"ace": int(u["idx"]), "number": int(u["idx"]) + base,
                          "kind": "acepro" if pro else "ace2",
                          "target": PRO_OPEN if pro else OPEN,
                          "name": u.get("unit_name") or "",
                          "model": u.get("model") or "",
                          "firmware": u.get("firmware") or "",
                          "unit_key": u.get("unit_key") or "",
                          "state": state, "reason": why})
        ready = await asyncio.to_thread(self._local_stock) is not None
        pro_ready = await asyncio.to_thread(self._local_pro) is not None
        note = blocked
        if not note and not ready and any(u["kind"] == "ace2" for u in units):
            note = ("The first update downloads the ACE2-Open baseline from "
                    "GitHub, so the printer needs an internet connection. "
                    "An uploaded stock 1.1.31 file is used instead when "
                    "there is one.")
        return {"target": OPEN, "stock": STOCK, "source_ready": ready,
                "pro_ready": pro_ready,
                "running": self.running, "units": units, "note": note}

    # -- start --------------------------------------------------------------
    @staticmethod
    def _request(p) -> tuple:
        if not isinstance(p, dict):
            raise AutoError("A JSON object is required.", 400)
        aces = p.get("aces")
        if not isinstance(aces, list) or not aces or any(
                type(a) is not int for a in aces):
            raise AutoError("aces must be a list of unit numbers.", 400)
        aces = list(dict.fromkeys(aces))
        if len(aces) > MAX_UNITS:
            raise AutoError("At most %d units." % MAX_UNITS, 400)
        target = {"open": OPEN, "stock": STOCK}.get(p.get("target"))
        if target is None:
            raise AutoError("target must be open or stock.", 400)
        dry = p.get("dry_run", False)
        if type(dry) is not bool:
            raise AutoError("dry_run must be true or false.", 400)
        if p.get("confirm") is not True:
            raise AutoError("The update was not confirmed.", 400)
        keys = p.get("keys")
        if keys is not None and (not isinstance(keys, dict) or any(
                not isinstance(k, str) for k in keys.values())):
            raise AutoError("keys must name the unit_key of each unit.", 400)
        return aces, target, dry, keys

    async def start(self, payload) -> dict:
        aces, target, dry, keys = self._request(payload)
        if self.running or self.io.manual_running():
            raise AutoError("A firmware update is already running.")
        self.running = True             # before the first await: one start
        try:
            snap = await self._snap()
            why = self._blocked(snap)
            if why:
                raise AutoError(why)
            base = 1 if snap["state"].get("display_index_base") else 0
            chosen = []
            for ace in aces:
                unit = self._find(snap, ace)
                if unit is None:
                    raise AutoError("There is no unit %d." % (ace + base),
                                    404)
                shown = (keys or {}).get(str(ace))
                if shown is not None and shown != unit.get("unit_key"):
                    raise AutoError("The units changed their places. Check "
                                    "the list again.")
                state, why = self._describe(unit, "")
                if state in ("unsupported", "offline", "busy"):
                    raise AutoError("Unit %d: %s" % (ace + base, why))
                why = unit_blocker(unit)
                if why:
                    raise AutoError("Unit %d: %s" % (ace + base, why))
                pro = is_pro(unit)
                if pro and target != STOCK and state == "newer":
                    # never tested over another community version
                    raise AutoError("Unit %d: %s %s"
                                    % (ace + base, why_new(unit), CARD_HINT))
                if pro and target == STOCK:
                    raise AutoError(
                        "Unit %d is an ACE Pro. Its original firmware goes "
                        "back with your own file: open Devices and press "
                        "Update firmware on the card of this unit."
                        % (ace + base))
                if keys is not None and shown is None:
                    raise AutoError("keys must name the unit_key of each "
                                    "unit.", 400)
                chosen.append({"ace": ace, "number": ace + base,
                               "key": unit["unit_key"], "pro": pro,
                               "target": PRO_OPEN if pro else target})
            self.status = dict(self._blank(), state="preparing",
                               ace=chosen[0]["ace"], total=len(chosen),
                               target=chosen[0]["target"], dry_run=dry,
                               msg="Checking the firmware file.")
            self._task = asyncio.create_task(self._run(chosen, target, dry))
        except BaseException:
            self.running = False
            raise
        return {"ok": True}

    # -- the run --------------------------------------------------------------
    @staticmethod
    def _find(snap: dict, ace: int):
        return next((u for u in snap["state"].get("aces") or []
                     if u.get("idx") == ace), None)

    async def _run(self, chosen: list, target: str, dry: bool) -> None:
        self._inside.set(True)
        st, current = self.status, None
        try:
            # Every file of the run is ready before the first unit is touched.
            files = {}
            for pro in dict.fromkeys(u["pro"] for u in chosen):
                files[pro] = await (self._prepare_pro() if pro
                                    else self._prepare(target))
            staged = upload = None
            for n, unit in enumerate(chosen):
                if unit["pro"] is not staged:
                    staged = unit["pro"]
                    upload = await asyncio.to_thread(
                        self.io.stage, PRO_FILE if staged else STOCK_FILE,
                        files[staged])
                current = {"ace": unit["ace"], "ok": False, "from": "",
                           "to": None, "msg": ""}
                st.update(ace=unit["ace"], index=n + 1, target=unit["target"])
                await self._one(unit, unit["target"], dry, upload, current)
                st["results"].append(current)
                current = None
            self._say("done", "The test run passed. Nothing was written."
                      if dry else "All chosen units are done.", 100)
        except asyncio.CancelledError:
            self._say("error", "The update was stopped by a restart of the "
                               "web service.")
            raise
        except Exception as e:
            msg = str(e) or type(e).__name__
            if current is not None:
                current["msg"] = msg
                st["results"].append(current)
                left = [str(u["number"]) for u in chosen[st["index"]:]]
                msg = "Unit %d: %s" % (chosen[st["index"] - 1]["number"], msg)
                if left:
                    msg += " Not touched: unit %s." % ", ".join(left)
            self._say("error", msg)
            _log.warning("acefw auto: %s", msg)
        finally:
            self.running = False
            _log.info("acefw auto: %s, target %s%s, results %s", st["state"],
                      target, " (test run)" if dry else "", st["results"])

    async def _ready(self, unit: dict) -> dict:
        """The unit's fresh entry once printer and unit rest. A print ends
        the run at once; other activity gets time to finish."""
        start = time.monotonic()
        while True:
            limit, why = self.SETTLE_S, ""
            try:
                snap = await self._snap()
            except AutoError as e:
                why, limit = str(e), self.OFFLINE_S
            else:
                stop = print_blocker(snap.get("raw"))
                if stop:
                    raise AutoError(stop + " Nothing was written to this "
                                           "unit.")
                entry = self._same(snap, unit)
                if not entry.get("connected"):
                    why, limit = "The unit is offline.", self.OFFLINE_S
                else:
                    bad = unit_unsupported(entry) or firmware_unsupported(entry)
                    if is_pro(entry) != unit["pro"]:
                        bad = "Another model is connected at this place."
                    elif unit["pro"] and not bad and _norm(entry.get(
                            "firmware")) not in PRO_FROM + (PRO_OPEN,):
                        bad = why_new(entry)
                    if bad:
                        raise AutoError(bad + " Nothing was written to this "
                                              "unit.")
                    if entry.get("auto_dry_running") or str(
                            (entry.get("dryer") or {}).get("status")
                            or "stop").lower() != "stop":
                        raise AutoError(unit_blocker(entry) + " Nothing was "
                                        "written to this unit.")
                    why = action_blocker(snap) or unit_blocker(entry)
                    if not why:
                        return entry
            if time.monotonic() - start >= limit:
                raise AutoError(why + " Nothing was written to this unit.")
            self._say("waiting", why)
            await asyncio.sleep(self.POLL_S)

    def _same(self, snap: dict, unit: dict) -> dict:
        """The entry at the chosen place, if it is still the chosen unit."""
        entry = self._find(snap, unit["ace"])
        if entry is not None and entry.get("unit_key") == unit["key"]:
            return entry
        raise AutoError("The units changed their places since the start, or "
                        "this one was unplugged. Nothing was written to it. "
                        "Check the list and start again.")

    async def _one(self, unit: dict, target: str, dry: bool, upload: str,
                   res: dict) -> None:
        import ace2_ota
        entry = await self._ready(unit)
        res["from"] = _norm(entry.get("firmware"))
        if res["from"] == target and not dry:
            res.update(ok=True, to=target,
                       msg="Already on %s. Nothing was written." % target)
            return
        if unit["pro"]:
            import ace1_flash
            want = ace1_flash.KNOWN_FIRMWARE[PRO_IMAGE]["md5"]
        else:
            want = ace2_ota.KNOWN_FIRMWARE[target]["md5"]
        wrote = False

        def progress(pct, msg):
            nonlocal wrote
            wrote = wrote or (pct is not None and not dry)
            self._say("flashing", msg, pct)

        async def guard(port, fw):
            """Runs with the port released, right before the flasher."""
            if fw is None or fw.image_md5 != want:
                raise AutoError("The staged firmware file is not the checked "
                                "one. " + (PRO_FILE_HINT if unit["pro"]
                                           else OWN_FILE_HINT))

            async def rests():
                snap = await self._snap()
                why = print_blocker(snap.get("raw")) \
                    or action_blocker(snap, moving=False)
                if why:
                    raise AutoError(why + " Nothing was written to this unit.")
                if self._same(snap, unit).get("serial_path") != port:
                    raise AutoError("The port of the unit changed. Nothing "
                                    "was written to it.")

            await rests()
            if not unit["pro"]:
                await asyncio.to_thread(confirm_unit, port, unit["key"])
                return None
            await asyncio.to_thread(confirm_pro, port, res["from"])
            # An idle ACE Pro resets itself, so it may take long to answer.
            # The flasher asks again directly before it writes.
            loop = asyncio.get_running_loop()

            def last():
                asked = asyncio.run_coroutine_threadsafe(rests(), loop)
                try:
                    asked.result(timeout=10)
                except concurrent.futures.TimeoutError:
                    asked.cancel()
                    raise AutoError("The printer did not answer. Nothing was "
                                    "written to this unit.")
            return last

        self._say("flashing", "Releasing the unit.")
        p = {"ace": unit["ace"], "version": STOCK, "upload_id": upload,
             "md5": ace2_ota.KNOWN_FIRMWARE[STOCK]["md5"], "dry_run": dry}
        if unit["pro"]:
            p.update(version=PRO_IMAGE, md5=want)
        elif target == OPEN:
            p.update(patch_to_open=True, patch_target=OPEN)
        done = await self.io.flash(p, guard, progress)
        r = done.get("result") or {}
        # The flasher of the ACE Pro calls every version "verified".
        proven = bool(r.get("verified")) and (not unit["pro"] or (
            _norm(r.get("new")) == target and r.get("app_alive") is True))
        if done.get("error"):
            # The flasher sets a percentage right before its first update
            # frame and a failed flash leaves it there.
            # A result without "skipped" means that the file was sent, also
            # when no progress was seen here.
            wrote = wrote or (not dry and (done.get("pct") is not None or (
                bool(r) and not r.get("skipped"))))
            why = re.sub(r"\s*For more information check: \S+", "",
                         str(done["error"])).rstrip(". ") + "."
            if proven:
                why += (" The firmware was written and checked. Switch the "
                        "unit off and on, then restart the firmware.")
            elif wrote:
                why += (" Leave the unit powered and do not restart the "
                        "printer. Flash it again: open Devices and press "
                        "Update firmware on the card of this unit.")
            elif "othing was" not in why:
                why += " Nothing was written to this unit."
            raise AutoError(why)
        if dry:
            if not (r.get("dry_run") and r.get("connected")
                    and r.get("image_ok") and r.get("md5") == want):
                raise AutoError("The test run did not pass: the unit did not "
                                "answer.")
            res.update(ok=True, to=target,
                       msg="Test run passed. Nothing was written.")
            return
        if not r.get("skipped"):
            if not r.get("verified") or (
                    unit["pro"] and _norm(r.get("new")) != target):
                raise AutoError("The file was written, but the unit did not "
                                "report %s. Leave it powered and look at its "
                                "card under Devices." % target)
            if r.get("app_alive") is not True:
                raise AutoError("The unit reports %s but answers no command. "
                                "Leave it powered and flash it again: open "
                                "Devices, Update firmware." % target)
        await self._back_online(unit, target)
        res.update(ok=True, to=target, msg="Updated to %s." % target)

    async def _back_online(self, unit: dict, target: str) -> None:
        self._say("waiting", "Waiting for the unit to reconnect.")
        end = time.monotonic() + self.ONLINE_S
        while True:
            try:
                entry = self._find(await self._snap(), unit["ace"]) or {}
            except AutoError:
                entry = {}
            if (entry.get("connected") and not entry.get("fw_hold")
                    and entry.get("unit_key") == unit["key"]
                    and _norm(entry.get("firmware")) == target):
                return
            if time.monotonic() >= end:
                raise AutoError(
                    "The firmware %s was written and checked, but the unit "
                    "did not reconnect. Leave it powered for two minutes, "
                    "then switch it off and on." % target)
            await asyncio.sleep(self.POLL_S)
