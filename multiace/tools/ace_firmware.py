#!/usr/bin/env python3
"""ACE firmware from the command line (MultiAce Pro).

Runs on the printer and talks only to the MultiAce Pro web service there.
The service does the work and all checks: it prepares and verifies the
firmware file, refuses while the printer is busy, writes one unit after
another and stops at the first failure.

  ace_firmware.py --list                 show the ACE units
  ace_firmware.py --update               ACE2-Open on every ACE 2 Pro that
                                         can take the update
  ace_firmware.py --update --ace 1       only unit 1 (repeat for more). An
                                         ACE Pro of the first generation is
                                         updated only this way
  ace_firmware.py --stock --ace 1        Anycubic's stock firmware back
  ace_firmware.py --update --dry-run     test run, writes nothing
  ace_firmware.py --update --file FILE   use your own stock 1.1.31 file
                                         (.bin or a .swu without password)

Unit numbers are the ones --list and the page show. --yes skips the
question. Do not cut the power of the printer or of an ACE while it runs.
Exit status: 0 done, 1 failed or refused, 2 wrong options.
"""
import argparse
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

APIS = ("http://127.0.0.1:7126/api", "http://127.0.0.1/multiace/api")
LOCAL = ("127.0.0.1", "localhost", "::1")
STATES = {"current": "up to date", "can_update": "update available",
          "newer": "newer version", "unsupported": "not supported",
          "offline": "offline", "busy": "busy"}
SILENT_S = 120          # the service may be silent this long while it works
UNITS_S = 90            # after a start the units need a moment to connect;
                        # ace.py looks for late ones every 10 seconds


class Fail(Exception):
    pass


class Api:
    def __init__(self):
        own = os.environ.get("MULTIACE_API", "").rstrip("/")
        if own and urllib.parse.urlsplit(own).hostname not in LOCAL:
            raise Fail("MULTIACE_API must be an address of this machine.")
        self.bases = (own,) if own else APIS
        # never through a proxy from the environment
        self.open = urllib.request.build_opener(
            urllib.request.ProxyHandler({})).open

    def call(self, path, body=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        why = None
        for base in self.bases:
            req = urllib.request.Request(
                base + path, data=data,
                headers={"Content-Type": ctype} if data is not None else {})
            try:
                with self.open(req, timeout=60) as r:
                    out = json.loads(r.read().decode("utf-8"))
                self.bases = (base,)
                return out
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")
                try:
                    detail = json.loads(text).get("detail")
                except (ValueError, AttributeError):
                    detail = None
                if detail is None and len(self.bases) > 1:
                    why = "%s answered %d" % (base, e.code)
                    continue            # not our service on this port
                raise Fail(str(detail or "the service answered %d" % e.code))
            except (OSError, ValueError) as e:
                why = str(getattr(e, "reason", None) or e)
        raise OSError(why)

    def upload(self, path):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            raise Fail("Cannot read %s: %s" % (path, e.strerror))
        mark = uuid.uuid4().hex
        name = os.path.basename(path).replace('"', "").replace("\n", "")
        up = self.call("/acefw/upload", raw=(
            '--%s\r\nContent-Disposition: form-data; name="file"; '
            'filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n'
            % (mark, name)).encode("utf-8", "replace") + data
            + ("\r\n--%s--\r\n" % mark).encode(),
            ctype="multipart/form-data; boundary=" + mark)
        got = self.call("/acefw/inspect", {"upload_id": up["upload_id"]})
        if got.get("password_required"):
            raise Fail("This .swu file is locked. Choose it on the page under "
                       "Devices, Update firmware, type its password "
                       "there and start this command again without --file.")
        return got.get("version") or ""


def overview(api, installer):
    """The units. install.sh has just restarted Klipper: wait until they are
    connected and the list stays the same for a moment."""
    wait = float(os.environ.get("MULTIACE_WAIT_UNITS") or UNITS_S)
    end, still = time.monotonic() + wait, wait * 0.28
    said, seen, since = False, None, 0
    while True:
        why, ov = None, None
        try:
            ov = api.call("/acefw/auto")
        except (Fail, OSError) as e:
            why = e
        now = [(u["ace"], u["state"]) for u in ov["units"]] if ov else None
        if now != seen:
            seen, since = now, time.monotonic()
        ready = ov is not None and (ov["running"] or (
            now and not any(u["state"] == "offline" or
                            u["state"] == "busy" and not is_pro(u)
                            for u in ov["units"])
            and time.monotonic() - since >= still))
        if ready or not installer or time.monotonic() >= end:
            if why is not None:
                raise why
            return ov
        if not said:
            said = True
            print("Waiting for the ACE units", flush=True)
        time.sleep(min(1, still))


def numbers(ov):
    return {int(u.get("number", u["ace"])): u for u in ov["units"]}


def show(ov):
    print("ACE2-Open %s, stock %s" % (ov["target"], ov["stock"]))
    if not ov["units"]:
        print("No ACE unit found.")
    for n, u in sorted(numbers(ov).items()):
        name = " (%s)" % u["name"] if u.get("name") else ""
        print("  Unit %d%s: %s, firmware %s: %s" % (
            n, name, u.get("model") or "ACE", u.get("firmware") or "unknown",
            STATES.get(u["state"], u["state"])))
        if u.get("reason"):
            print("      " + u["reason"])
    if ov.get("note"):
        print(ov["note"])
    pro_hint(ov)


def is_pro(u):
    return u.get("kind") == "acepro"


def pro_hint(ov):
    """How a first ACE Pro learns to read the tags of other brands."""
    todo = [n for n, u in sorted(numbers(ov).items())
            if is_pro(u) and u["state"] == "can_update"]
    if todo:
        print("Unit %s: an ACE Pro reads the tags of Bambu Lab, TigerTag and "
              "OpenSpool with community firmware. This is a beta, not "
              "tested by us. It is not installed unasked. Use the page (Devices, ACE firmware), or this tool "
              "with --update --ace %d."
              % (", ".join(map(str, todo)), todo[0]))


def pick(ov, args):
    units = numbers(ov)
    if args.ace:
        out = []
        for n in dict.fromkeys(args.ace):
            if n not in units:
                raise Fail("There is no unit %d. See --list." % n)
            out.append((n, units[n]))
        return out
    return [(n, u) for n, u in sorted(units.items())
            if u["state"] == "can_update" and not is_pro(u)]


def confirmed(question):
    if not sys.stdin.isatty():
        raise Fail("There is no terminal to ask on. Add --yes to confirm.")
    try:
        return input(question + " Type yes to go on: ").strip().lower() == "yes"
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def follow(api):
    """Print the progress until the run ends. True when all went well."""
    last, shown, heard = None, 0, time.monotonic()
    while True:
        try:
            st = api.call("/acefw/auto/status")
            heard = time.monotonic()
        except OSError as e:
            if time.monotonic() - heard > SILENT_S:
                raise Fail("The web service does not answer any more (%s). "
                           "Leave the units powered and look at the page."
                           % e)
            time.sleep(1)
            continue
        for r in st["results"][shown:]:
            print("  %s: %s" % ("ok" if r["ok"] else "FAILED", r["msg"]),
                  flush=True)
        shown = len(st["results"])
        if st["state"] in ("done", "error", "idle"):
            print(st["msg"] or "The service was restarted; no result is known.")
            return st["state"] == "done"
        pct = st.get("pct")
        key = (st["state"], st["index"],
               st["msg"] if pct is None else int(pct) // 10)
        if key != last:
            last = key
            print("[%d/%d] %s%s" % (
                st["index"], st["total"], st["msg"],
                "" if pct is None else " %d%%" % pct), flush=True)
        time.sleep(0.5)


def run(args):
    api = Api()
    try:
        ov = overview(api, args.installer)
        if args.list:
            show(ov)
            return 0
        if ov["running"]:
            args.started = True
            print("A firmware update is already running. Following it.")
            return 0 if follow(api) else 1
        chosen = pick(ov, args)
        if not chosen:
            show(ov)
            print("There is nothing to update.")
            if args.installer and not ov["units"]:
                print("Connect the ACE units and run the same line again, or "
                      "update them later in the page.")
            return 1 if any(u["state"] == "busy" and not is_pro(u)
                            for u in ov["units"]) else 0
        pros = [n for n, u in chosen if is_pro(u)]
        if args.stock and pros:
            raise Fail("Unit %d is an ACE Pro. Its original firmware goes "
                       "back with your own file: open Devices in the page and "
                       "press Update firmware on the card of this unit."
                       % pros[0])
        if args.file and len(pros) == len(chosen):
            raise Fail("--file is only for the ACE 2 Pro. For an ACE Pro "
                       "choose the file ACE_V1.3.863_tunnel_ops.bin in the "
                       "page: Devices, Update firmware on the card of the "
                       "unit. Then run this again without --file.")
        print("Test run:" if args.dry_run else "Firmware:")
        for n, u in chosen:
            print("  Unit %d: now %s, then %s" % (
                n, u.get("firmware") or "unknown", ov["stock"] if args.stock
                else u.get("target") or ov["target"]))
        left = [] if args.ace else [
            (n, u) for n, u in sorted(numbers(ov).items())
            if u["state"] in ("offline", "busy", "unsupported")]
        if left:
            print("Not updated now:")
        for n, u in left:
            print("  Unit %d: %s. %s" % (
                n, STATES[u["state"]], u.get("reason") or ""))
        if not args.ace:
            pro_hint(ov)
        if args.installer:
            print("If one of your units is missing here, connect it and run "
                  "the same line again when this is done.")
        if not args.dry_run:
            print("Do not cut the power of the printer or of an ACE, and do "
                  "not start a print until this is done.")
            if any(is_pro(u) for _, u in chosen):
                print("This is a beta that we have not tested on an ACE "
                      "Pro of our own. The firmware is community firmware: "
                      "OpenCubic by Jupsi with additions by Godless50, not "
                      "from Anycubic. It may end the warranty of the unit. "
                      "The original firmware goes back only with a file that "
                      "you supply.")
            if not args.stock and not all(is_pro(u) for _, u in chosen):
                print("ACE2-Open is community firmware by Simon-CR, not from "
                      "Anycubic. It may end the warranty of the unit.")
            print("You do this at your own risk. After an interrupted "
                  "installation the unit may stop working until the firmware "
                  "is installed again. In rare cases the unit can stay "
                  "unusable for good.")
            if not args.yes and not confirmed("Write this firmware now?"):
                print("Nothing was changed.")
                return 1
        if args.file:
            got = api.upload(args.file)
            if got != ov["stock"]:
                raise Fail("This file is not the stock firmware %s%s. "
                           "Nothing was changed." % (
                               ov["stock"], " (it is %s)" % got if got else ""))
        start = {"aces": [u["ace"] for _, u in chosen],
                 "target": "stock" if args.stock else "open",
                 "dry_run": args.dry_run, "confirm": True}
        # the units of the list above, in case they change places meanwhile
        if all(u.get("unit_key") for _, u in chosen):
            start["keys"] = {str(u["ace"]): u["unit_key"] for _, u in chosen}
        # From here on an update may run, also when the answer gets lost.
        args.started = True
        try:
            api.call("/acefw/auto/start", start)
        except Fail:
            # Refused: nothing runs, unless it is somebody else's update.
            args.started = bool(api.call("/acefw/auto")["running"])
            raise
        return 0 if follow(api) else 1
    except OSError as e:
        raise Fail("The MultiAce Pro web service does not answer on this "
                   "machine (%s)." % e)


def last_words(text):
    try:
        print(text, file=sys.stderr)
    except OSError:
        pass                # the terminal is gone


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="ace_firmware.py", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--list", action="store_true", help="show the units")
    what.add_argument("--update", action="store_true",
                      help="install the firmware that reads the tags of "
                           "other brands")
    what.add_argument("--stock", action="store_true",
                      help="install the stock firmware (needs --ace)")
    ap.add_argument("--ace", type=int, action="append", metavar="N",
                    help="unit number as shown by --list; may be repeated")
    ap.add_argument("--dry-run", action="store_true",
                    help="test run, writes nothing")
    ap.add_argument("--file", metavar="FILE",
                    help="your own stock 1.1.31 file")
    ap.add_argument("--yes", action="store_true", help="do not ask")
    args = ap.parse_args(argv)
    if args.stock and not args.ace:
        ap.error("--stock needs --ace N")
    if args.list and (args.ace or args.dry_run or args.file):
        ap.error("--list takes no other option")
    if not (args.update or args.stock):
        if args.ace or args.file:
            ap.error("choose --update or --stock")
        if args.dry_run:
            args.update = True
        else:
            args.list = True
    # install.sh must know whether it may restart the printer afterwards. For
    # it, and only for it, status 3 instead of 1 means: ended before an
    # update was started. The same when the connection is lost; that signal
    # can arrive at any point, also while the error is being reported.
    installer = os.environ.get("MULTIACE_INSTALLER") == "1"
    args.installer = installer
    args.started = False
    if installer:
        signal.signal(signal.SIGHUP,
                      lambda *_: os._exit(1 if args.started else 3))
    try:
        code = run(args)
    except Fail as e:
        last_words("Stopped: %s" % e)
        code = 1
    except KeyboardInterrupt:
        last_words("\nThis window stopped. A running update goes on in the "
                   "printer; see --list or the page." if args.started else
                   "\nStopped. No update was started.")
        code = 1
    if installer:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        if code and not args.started:
            code = 3
    return code


if __name__ == "__main__":
    status = main()
    # The terminal may be gone: Python would then end with a status of its own.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except OSError:
            os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())
    sys.exit(status)
