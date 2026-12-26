#!/usr/bin/env python3
"""Installer tests. Runs the real install.sh as root in a throw-away container
(see run.sh) against a fake Moonraker, a fake page server and a fake release
server. NEVER run this outside a container: it writes to /home/lava and /etc.
"""
import hashlib, http.server, io, json, os, pty, re, select, shutil, signal
import socket, subprocess, sys, tarfile, textwrap, threading, time

SRC = "/src"
LAVA = "/home/lava"
KLIPPY = LAVA + "/klipper/klippy"
EXTRAS = KLIPPY + "/extras"
KIN = KLIPPY + "/kinematics"
CONFIG = LAVA + "/printer_data/config"
EXT = CONFIG + "/extended"
WEB = LAVA + "/multiace_web"
BACKUPS = "/userdata/multiace-backups"
EVENTS = "/tmp/events"
RESTARTED = "/tmp/klipper-restarted"
VERSION = open(SRC + "/multiace/VERSION").read().strip() if os.path.isdir(SRC) else "0"
TAG = "v" + VERSION
_N = [int(n) for n in re.findall(r"\d+", VERSION)[:3]] + [0, 0]
NEXT = "%d.%d" % (_N[0], _N[1] + 1)         # newer than this source
NEWER = "%s.%d.5" % (_N[0], _N[1] + 1)
PRO, ORIGINAL = "ArueDesign/MultiAcePro", "decay71/multiACE"

CASES = {}
def case(f):
    CASES[f.__name__] = f
    return f

def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)

def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()

def events():
    return read(EVENTS).split() if os.path.exists(EVENTS) else []

def check(ok, what, detail=""):
    if not ok:
        raise SystemExit("not true: %s\n%s" % (what, detail))

# ---- fake services --------------------------------------------------------

class World:
    """What the fakes answer. Cases change the attributes."""
    klippy = "ready"
    klippy_after_restart = "ready"
    model, firmware = "Snapmaker U1", "2.1.0"
    objects = {}
    releases = {}      # repo -> list of (tag, archive bytes, checksum text)
    requests = []
    static_name = "pro-"           # "": a folder with files named as the original's
    release_error = None           # HTTP status instead of a release list
    # Path of a file: from the moment it exists a print is running.
    print_when = None

    @classmethod
    def status(cls):
        base = {"print_stats": {"state": "standby"}, "idle_timeout": {"state": "Ready"},
                "virtual_sdcard": {"is_active": False}, "pause_resume": {"is_paused": False},
                "ace": {}}
        for k, v in cls.objects.items():
            base[k] = v
        if cls.print_when and os.path.exists(cls.print_when):
            base["print_stats"] = {"state": "printing"}
        return base

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, obj, code=200):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_HEAD(self): self.send(b"")

class Moonraker(Handler):
    def do_GET(self):
        path = self.path.split("?")[0]
        state = World.klippy
        if os.path.exists(RESTARTED):
            age = time.time() - os.path.getmtime(RESTARTED)
            state = "startup" if age < 1.5 and World.klippy_after_restart == "ready" else World.klippy_after_restart
        if path == "/server/info":
            self.send({"result": {"klippy_connected": state != "disconnected", "klippy_state": state}})
        elif path == "/machine/system_info":
            self.send({"result": {"system_info": {"product_info": {
                "machine_type": World.model, "firmware_version": World.firmware}}}})
        elif path == "/printer/objects/query" and state == "ready":
            self.send({"result": {"status": World.status()}})
        else:
            self.send({"error": "not ready"}, 503)

class Releases(Handler):
    def do_GET(self):
        World.requests.append(self.path)
        if World.release_error and self.path.startswith("/repos/"):
            self.send({"message": "no"}, World.release_error); return
        for repo, rels in World.releases.items():
            for i, (tag, data, digest) in enumerate(rels):
                name = ("multiace-%s.tar.gz" if repo == ORIGINAL else "multiace-pro-%s.tar.gz") % tag
                here = "http://127.0.0.1:8099/dl/%s/%s/" % (repo, tag)
                if self.path == "/repos/%s/releases/tags/%s" % (repo, tag) or (
                        i == 0 and self.path == "/repos/%s/releases/latest" % repo):
                    managed = "multiace-managed-%s.tar.gz" % tag[1:]
                    self.send({"tag_name": tag, "assets": [
                        {"name": n, "browser_download_url": here + n}
                        for n in (managed, managed + ".sha256", name, name + ".sha256")]})
                    return
                if self.path == "/dl/%s/%s/%s" % (repo, tag, name):
                    self.send(data); return
                if self.path == "/dl/%s/%s/%s.sha256" % (repo, tag, name):
                    self.send(digest.encode()); return
        if self.path == "/static/latest.txt":
            self.send((World.static + "\n").encode()); return
        m = re.match(r"/static/multiace-%s(v[^/]+)\.tar\.gz(\.sha256)?$" % World.static_name, self.path)
        if m:
            for tag, data, digest in World.releases[PRO]:
                if tag == m.group(1):
                    self.send(digest.encode() if m.group(2) else data); return
        self.send({"message": "Not Found"}, 404)

def serve(port, handler):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s

# The page server's stand-in, started by the real init script as
# "python3 -m uvicorn main:app": answers like the real one where the
# installer looks. A firmware run asked for by the real ace_firmware.py then
# reports what the case has put into /tmp/acefw-run.json. /tmp/acefw-start
# holds another answer to that request: "refused", "running" (refused, because
# somebody else's update runs) or "lost" (started, but no answer arrives).
UVICORN = '''
import http.server, json, os, re, sys, time
UP = time.time()
def units():
    """One unit that can be updated, or what the case has put into
    /tmp/acefw-units: [[seconds after the start of the page, unit], ...]"""
    one = {"ace": 0, "number": 1, "model": "ACE 2 Pro", "firmware": "1.1.31", "state": "can_update"}
    if not os.path.exists("/tmp/acefw-units"): return [one]
    return [dict(one, **u) for t, u in json.load(open("/tmp/acefw-units")) if time.time() - UP >= t]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        ok = self.path == "/api/acefw/auto/start"
        how = open("/tmp/acefw-start").read() if os.path.exists("/tmp/acefw-start") else ""
        if ok and how in ("refused", "running"):
            open("/tmp/acefw-refused", "w").close()
            self.send_response(409); self.end_headers()
            self.wfile.write(b'{"detail": "The service said no."}'); return
        if ok:
            open("/tmp/acefw-started", "wb").write(body)
        if how == "lost": return
        self.send_response(200 if ok else 404); self.end_headers()
        self.wfile.write(b'{"ok": true}' if ok else b"{}")
    def do_GET(self):
        v = re.search(r'MULTIACE_VERSION = "([^"]+)"', open("/home/lava/klipper/klippy/extras/ace.py").read()).group(1)
        flash = "/tmp/ace-flashing"
        d = {"/api/health": {"status": "ok", "version": v},
             "/api/acefw/status": {"state": "flashing" if os.path.exists(flash) else "error" if os.path.exists("/tmp/acefw-card-error") else "idle"},
             "/api/acefw/auto": {"target": "1.1.60O", "stock": "1.1.31", "note": "",
                 "running": os.path.exists("/tmp/acefw-refused") and open("/tmp/acefw-start").read() == "running",
                 "units": units()},
             "/api/acefw/auto/status": {"state": "idle", "index": 0, "total": 0, "msg": "", "results": []}}.get(self.path)
        if self.path == "/api/acefw/auto/status" and os.path.exists("/tmp/acefw-started"):
            d = json.load(open("/tmp/acefw-run.json"))
        if "/acefw/" in self.path and os.path.exists("/tmp/acefw-silent"):
            d = None
        b = json.dumps(d).encode()
        self.send_response(200 if d else 404); self.end_headers(); self.wfile.write(b)
port = int(sys.argv[sys.argv.index("--port") + 1])
http.server.ThreadingHTTPServer.allow_reuse_address = True
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''

# ---- the printer ----------------------------------------------------------

PRINTER_CFG = """[include fluidd.cfg]
[include extended/*.nothing]

[printer]
kinematics: cartesian

#*# <---------------------- SAVE_CONFIG ---------------------->
#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.
#*# [extruder]
#*# pid_kp = 21.5
"""

def stub(name, text):
    write("/usr/local/bin/" + name, "#!/bin/sh\n" + text + "\n", 0o755)

def printer(debug=True):
    check(os.path.exists("/.dockerenv"), "this runs in a throw-away container")
    if subprocess.run(["id", "lava"], capture_output=True).returncode:
        with open("/etc/passwd", "a") as f: f.write("lava:x:1234:1234::/home/lava:/bin/sh\n")
        with open("/etc/group", "a") as f: f.write("lava:x:1234:\n")
        with open("/etc/shadow", "a") as f: f.write("lava:*:19000:0:99999:7:::\n")
    for d in (EXTRAS, KIN, "/oem/printer_data/config/snapmaker", "/oem/printer_data/logs",
              "/userdata", "/etc/init.d", "/etc/nginx/fluidd.d"):
        os.makedirs(d, exist_ok=True)
    os.symlink("/oem/printer_data", LAVA + "/printer_data")
    for f in ("extras/filament_feed", "extras/filament_switch_sensor", "kinematics/extruder"):
        write("%s/%s.py" % (KLIPPY, f), "# stock %s\n" % f)
    write(KLIPPY + "/mcu.py", "TRSYNC_TIMEOUT = 0.025\n")
    write(CONFIG + "/printer.cfg", PRINTER_CFG)
    if debug: write("/oem/.debug", "")
    write("/etc/init.d/S60klipper", "#!/bin/sh\n[ \"$1\" = restart ] && echo klipper-restart >>%s && touch %s\nexit 0\n" % (EVENTS, RESTARTED), 0o755)
    stub("reboot", "echo reboot >>" + EVENTS)
    stub("nginx", "exit 0")
    stub("pip3", "exit 0")
    v = "%d.%d" % sys.version_info[:2]
    site = "%s/.local/lib/python%s/site-packages/uvicorn/" % (LAVA, v)
    write(site + "__init__.py", "")
    write(site + "__main__.py", UVICORN)
    subprocess.run(["chown", "-R", "lava:lava", LAVA, "/oem/printer_data"], check=True)
    serve(7125, Moonraker)
    serve(8099, Releases)

def archive(version=VERSION, original=False, change=None):
    """A release archive with another version number. original: without the
    traces of this fork, as decay71's own multiACE looks to the installer."""
    out = "/tmp/build"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(SRC + "/multiace", out + "/multiace")
    if os.path.isdir(SRC + "/scripts"): shutil.copytree(SRC + "/scripts", out + "/scripts")
    ace = out + "/multiace/klipper/extras/ace.py"
    text = re.sub(r'^MULTIACE_VERSION = .*$', 'MULTIACE_VERSION = "%s"' % version, read(ace), flags=re.M)
    if original: text = text.replace(PRO, ORIGINAL)
    write(ace, text)
    write(out + "/multiace/VERSION", version + "\n")
    if change: change(out + "/multiace")
    # Without the touchscreen program, unless the case puts its own there.
    pack = out + "/dist/screen.tar.gz"
    subprocess.run(["sh", out + "/scripts/build-release.sh", "/tmp/dist"], check=True, capture_output=True,
                   env=dict(os.environ, MULTIACE_SCREEN_PACKAGE=pack if os.path.exists(pack) else "none"))
    with open("/tmp/dist/multiace-pro-v%s.tar.gz" % version, "rb") as f: data = f.read()
    return "v" + version, data, read("/tmp/dist/multiace-pro-v%s.tar.gz.sha256" % version)

def installed(version, original=False, data=None):
    """Puts a version on the fake printer with multiACE's own installer."""
    if data is None: _, data, _ = archive(version, original)
    shutil.rmtree("/tmp/old", ignore_errors=True)
    tarfile.open(fileobj=io.BytesIO(data)).extractall("/tmp/old")
    r = subprocess.run(["bash", "/tmp/old/multiace/install_multiace.sh", "--install-web"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env())
    check(r.returncode == 0, "the old version is installed", r.stdout[-2000:] + r.stderr)
    # What a user changes.
    cfg = read(EXT + "/ace.cfg")
    cfg = cfg.replace("display_index_base: 1", "display_index_base: 0")
    cfg = cfg.replace("[ace]\n", "[ace]\nenable_ace_v1: true\n", 1).replace("#enable_ace_v1: true", "", 1)
    write(EXT + "/ace.cfg", cfg + "\n[gcode_macro MY_OWN]\ngcode:\n  M117 hello\n")
    write(EXT + "/multiace/ace_vars.cfg", "[Variables]\nace__mode = 'head'\nace__spools = {'1': {'brand': 'Overture'}}\n")
    write(EXT + "/multiace/slot_overrides.json", '{"0_1": {"material": "PETG"}}')

def settings_kept():
    cfg = read(EXT + "/ace.cfg")
    check(re.search(r"^display_index_base: 0$", cfg, re.M), "a changed setting is kept")
    check(re.search(r"^enable_ace_v1: true$", cfg, re.M), "a switched on setting is kept")
    check("'Overture'" in read(EXT + "/multiace/ace_vars.cfg"), "the spool list is kept")
    check("PETG" in read(EXT + "/multiace/slot_overrides.json"), "the slot labels are kept")

def formats_installed():
    """The tag format decoder with exactly the supplied files, readable for
    Klipper, and loadable from where they were put."""
    LAVA_UID = __import__("pwd").getpwnam("lava").pw_uid
    def tree(top):
        return {os.path.relpath(os.path.join(b, n), top): open(os.path.join(b, n), "rb").read()
                for b, _, names in os.walk(top) for n in names}
    data = EXTRAS + "/ace_tag_formats_data"
    check(tree(data) == tree(SRC + "/multiace/tag_formats"), "the supplied tag formats are installed", str(sorted(tree(data))))
    for base, _, names in os.walk(data):
        for p, mode in [(base, 0o755)] + [(os.path.join(base, n), 0o644) for n in names]:
            st = os.stat(p)
            check(st.st_mode & 0o777 == mode and st.st_uid == LAVA_UID, "owner and mode of " + p, "%o %d" % (st.st_mode, st.st_uid))
    check(os.stat(EXT + "/multiace/tag_formats").st_uid == LAVA_UID, "the folder for own formats belongs to lava")
    r = subprocess.run(["python3", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import ace_tag_formats as t; "
                        "r = t.load([(t.supplied_dir(), 'builtin'), (sys.argv[2], 'user')]); print(r.status(), r.errors)",
                        EXTRAS, EXT + "/multiace/tag_formats"], capture_output=True, text=True, cwd="/", user="lava")
    n = len([x for x in os.listdir(SRC + "/multiace/tag_formats") if x.endswith(".json")])
    own = os.path.exists(OWN_FORMAT)
    check(r.returncode == 0 and "'count': %d, 'user': %d," % (n + own, own) in r.stdout and r.stdout.strip().endswith("[]"), "all of them load", r.stdout + r.stderr)

OWN_FORMAT = EXT + "/multiace/tag_formats/my-own.json"
SPOOLS = CONFIG + "/persistent/multiace_spools.json"

def own_data():
    """A tag format and a spool list of the user."""
    fmt = json.loads(read(SRC + "/multiace/tag_formats/json-generic.json"))
    write(OWN_FORMAT, json.dumps(dict(fmt, id="my-own", name="mine")))
    write(SPOOLS, '{"spools": {"1": {"brand": "Overture"}}}')

def own_data_kept(what):
    check(os.path.exists(OWN_FORMAT) and "mine" in read(OWN_FORMAT), what + ": the own tag format")
    check(os.path.exists(SPOOLS) and "Overture" in read(SPOOLS), what + ": the spool list")

def env(**extra):
    path = "/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    if os.path.isdir("/bbox"): path = "/usr/local/bin:/bbox:" + path
    e = {"PATH": path, "HOME": "/root", "MULTIACE_API_URL": "http://127.0.0.1:8099",
         "MULTIACE_WAIT_KLIPPER": "14", "MULTIACE_WAIT_PAGE": "14", "MULTIACE_WAIT_UNITS": "6", "MULTIACE_BUSY_PAUSE": "0",
         "MULTIACE_NEED_MB": "5", "SSH_CONNECTION": "192.168.1.9 50000 192.168.1.50 22"}
    if os.path.exists("/tmp/boot-id"): e["MULTIACE_BOOT_ID"] = "/tmp/boot-id"
    e.update(extra)
    return e

def shell():
    return ["/bbox/sh"] if os.path.isdir("/bbox") else ["sh"]

def install(*args, script=None, answer=None, extra=None, user=None):
    """Exactly the documented way: the script arrives on standard input.
    Without `answer` there is no terminal, as with ssh HOST "command".
    `answer`: one for each question, in their order."""
    text = script if script is not None else open(SRC + "/install.sh", "rb").read()
    cmd = shell() + (["-s", "--"] + list(args) if args else [])
    if answer is None:
        r = subprocess.run(cmd, input=text, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           env=env(**(extra or {})), start_new_session=True, timeout=110, user=user)
        return r.returncode, r.stdout.decode(errors="replace")
    rfd, wfd = os.pipe()
    pid, tty = pty.fork()
    if pid == 0:
        os.dup2(rfd, 0); os.close(wfd)
        os.execvpe(cmd[0], cmd, env(**(extra or {})))
    os.close(rfd)
    os.write(wfd, text) if len(text) < 60000 else check(False, "script fits in a pipe")
    os.close(wfd)
    answers = [answer] if isinstance(answer, str) else list(answer)
    out, sent = b"", 0
    end = time.time() + 110
    while time.time() < end:
        if select.select([tty], [], [], 0.5)[0]:
            try: b = os.read(tty, 65536)
            except OSError: break
            if not b: break
            out += b
        if out.count(b"[y/N] ") + out.count(b"[y/c/n] ") > sent:
            check(sent < len(answers), "no more questions than expected", out.decode(errors="replace"))
            os.write(tty, answers[sent].encode() + b"\n"); sent += 1
    _, st = os.waitpid(pid, 0)
    check(sent == len(answers), "every question was asked", out.decode(errors="replace"))
    return os.waitstatus_to_exitcode(st), out.decode(errors="replace")

def on_terminal(*args, login=False):
    """Starts the installer on a terminal of its own; returns pid and tty.
    login: below a login shell as with ssh. When the terminal goes away the
    login shell ends and with it everything that does not catch the signal."""
    rfd, wfd = os.pipe()
    pid, tty = pty.fork()
    if pid == 0:
        os.dup2(rfd, 0); os.close(wfd)
        cmd = shell() + ["-s", "--"] + list(args)
        if login: cmd = shell() + ["-c", '"$0" "$@"; exit $?'] + cmd
        os.execvpe(cmd[0], cmd, env())
    os.close(rfd)
    text = open(SRC + "/install.sh", "rb").read()
    check(len(text) < 60000, "script fits in a pipe")
    os.write(wfd, text); os.close(wfd)
    return pid, tty

def read_until(tty, words, seconds=90):
    """The terminal's output up to `words`; words=None: up to the end."""
    out, end = b"", time.time() + seconds
    while time.time() < end:
        if select.select([tty], [], [], 0.5)[0]:
            try: b = os.read(tty, 65536)
            except OSError: b = b""
            if not b: break
            out += b
            if words and words.encode() in out: return out.decode(errors="replace")
    check(words is None, "the output says: %s" % words, out.decode(errors="replace"))
    return out.decode(errors="replace")

def snapshot():
    out = {}
    for top in (LAVA, "/oem", "/etc", "/userdata"):
        for base, dirs, files in os.walk(top):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "logs")]
            for n in files:
                p = os.path.join(base, n)
                if os.path.islink(p): out[p] = os.readlink(p); continue
                with open(p, "rb") as f: out[p] = hashlib.md5(f.read()).hexdigest()
    return out

def unchanged(before, out):
    after = snapshot()
    diff = [p for p in set(before) | set(after) if before.get(p) != after.get(p)]
    check(not diff, "nothing was changed", "%s\n%s" % (diff[:10], out))
    left = [n for n in os.listdir("/tmp") if n.startswith("multiace-pro")]
    check(not left, "no temporary files are left: %s" % left)

def refused(code, words, *args, **kw):
    before, ev = snapshot(), events()
    rc, out = install(*args, **kw)
    check(rc == code, "exit code %d (is %d)" % (code, rc), out)
    check(words in out, "the reason is given: " + words, out)
    unchanged(before, out)
    time.sleep(0.2)
    check(events() == ev, "nothing was restarted")
    return out

def version_installed():
    return re.search(r'^MULTIACE_VERSION = "([^"]+)"', read(EXTRAS + "/ace.py"), re.M).group(1)

def wait_reboot():
    for _ in range(50):
        if "reboot" in events(): return True
        time.sleep(0.2)
    return False

# ---- cases ----------------------------------------------------------------

@case
def fresh():
    printer(debug=False)
    World.releases[PRO] = [archive()]
    rc, out = install()
    check(rc == 0, "exit code 0 (is %d)" % rc, out)
    check(version_installed() == VERSION, "the version is installed", out)
    cfg = read(CONFIG + "/printer.cfg")
    check(cfg.index("[include extended/ace.cfg]") < cfg.index("SAVE_CONFIG"), "the include is before SAVE_CONFIG")
    check("pid_kp = 21.5" in cfg, "saved values are kept")
    check(read(EXTRAS + "/filament_feed.py") == read(EXTRAS + "/filament_feed_ace.py"), "ACE files are active")
    check(events() == ["klipper-restart"] and wait_reboot(), "Klipper, then the printer is restarted", str(events()))
    for w in ("http://192.168.1.50/multiacepro/", "ACE firmware", "https://aruedesign.ca/donate/?for=multiace-pro",
              "https://ko-fi.com/K3K610R4F9", "Wi-Fi password", "unload all toolheads", "The page answers"):
        check(w in out, "the output says: " + w, out)
    b = os.listdir(BACKUPS)
    check(len(b) == 1 and os.stat(BACKUPS + "/" + b[0]).st_mode & 0o077 == 0, "one private backup")
    names = tarfile.open(BACKUPS + "/" + b[0]).getnames()
    check("oem/printer_data/config/printer.cfg" in names and EXTRAS[1:] + "/filament_feed.py" in names, "the backup has the files", str(names))
    p = [l for l in read("/proc/%s/status" % read("/tmp/multiace_web.pid").strip()).splitlines() if l.startswith("SigIgn")]
    check(int(p[0].split()[1], 16) & ((1 << 14) | 1) == 0, "the page server can be stopped by a signal", str(p))
    if os.path.exists(SRC + "/multiace/tools/ace_firmware.py"):
        check(os.path.exists(WEB + "/tools/ace_firmware.py"), "the ACE firmware tool is installed")
    formats_installed()
    print(out)

@case
def update():
    printer()
    installed("1.0")
    own_data()
    # A format that a release no longer has must not stay behind.
    write(EXTRAS + "/ace_tag_formats_data/old-one.json", "{}")
    World.releases[PRO] = [archive()]
    rc, out = install()
    check(rc == 0 and "update from 1.0 to " + VERSION in out, "updated", out)
    check(version_installed() == VERSION, "the version is installed")
    settings_kept()
    own_data_kept("after the update")
    formats_installed()
    names = tarfile.open(BACKUPS + "/" + os.listdir(BACKUPS)[0]).getnames()
    for p in (OWN_FORMAT, SPOOLS):
        check(os.path.realpath(p)[1:] in names, "the backup has " + p, str(names))
    check(EXTRAS[1:] + "/ace_tag_formats.py" in names and EXTRAS[1:] + "/ace_tag_formats_data/old-one.json" in names,
          "the backup has the supplied formats", str(names))
    check("[gcode_macro MY_OWN]" in out, "an own macro in ace.cfg that is not carried over is named", out)
    time.sleep(4)
    check(events() == ["klipper-restart"], "only Klipper is restarted", str(events()))
    # The backup really brings the old state back.
    b = BACKUPS + "/" + os.listdir(BACKUPS)[0]
    subprocess.run(["tar", "-xzf", b, "-C", "/"], check=True, env=env())
    check(version_installed() == "1.0" and "MY_OWN" in read(EXT + "/ace.cfg"), "the backup restores the old version")
    check(os.path.islink(LAVA + "/printer_data"), "printer_data is still a link")
    print(out)

@case
def repair():
    printer()
    installed(VERSION)
    World.releases[PRO] = [archive()]
    # A broken installation: Klipper has stopped with an error.
    write(EXTRAS + "/ace_spool.py", "broken")
    os.unlink(EXTRAS + "/ace_swap.py")
    World.klippy = "error"
    rc, out = install()
    check(rc == 0 and "repair " + VERSION in out, "repaired", out)
    for f in ("ace_spool.py", "ace_swap.py"):
        check(read(EXTRAS + "/" + f) == read(SRC + "/multiace/klipper/extras/" + f), f + " is whole again")
    settings_kept()

@case
def busy():
    printer()
    installed("1.0")
    World.releases[PRO] = [archive()]
    unit = lambda **k: {"ace": {"aces": [dict({"connected": True, "status": "ready", "slots": []}, **k)]}}
    for words, objects in (
        ("is printing", {"print_stats": {"state": "printing"}}),
        ("is paused", {"print_stats": {"state": "paused"}}),
        ("carrying out a command", {"idle_timeout": {"state": "Printing"}}),
        ("reports the state", {"print_stats": {"state": "surprise"}}),
        ("did not report its state", {"print_stats": {}}),
        ("filament change", {"ace": {"swap_in_progress": True}}),
        ("Filament is being loaded", {"ace": {"head_loading": {"0": False, "2": True}}}),
        ("spool tag", {"ace": {"tag_op": {"busy": True}}}),
        ("moving filament", unit(slots=[{"status": "feeding"}])),
        ("firmware of an ACE", unit(fw_hold=True)),
    ):
        World.objects = objects
        refused(3, words)
    World.objects = {}
    write("/tmp/ace-flashing", "")
    refused(3, "firmware of an ACE unit is being updated")
    # The page writes the firmware, so it goes on when Klipper has stopped.
    for state in ("shutdown", "error", "disconnected"):
        World.klippy = state
        refused(3, "firmware of an ACE unit is being updated", "--yes")
        refused(3, "firmware of an ACE unit is being updated", "--uninstall", "--yes")
    World.klippy = "ready"
    os.unlink("/tmp/ace-flashing")
    # A run that has failed: not without a clear yes, whatever Klipper does.
    write("/tmp/acefw-started", "")
    write("/tmp/acefw-run.json", '{"state": "error"}')
    for state in ("ready", "shutdown"):
        World.klippy = state
        refused(4, "last ACE firmware update ended with an error")
        refused(4, "Stopped", answer="n")
    World.klippy = "ready"
    os.unlink("/tmp/acefw-started")
    for state in ("startup", "surprise"):
        World.klippy = state
        refused(3, "Klipper is starting")
    World.klippy = "disconnected"
    refused(4, "Klipper is not running")
    World.klippy = "ready"
    # Drying is no reason to wait.
    World.objects = unit(dryer_status={"status": "drying", "remain_time": 90})
    before = snapshot()
    rc, out = install("--check")
    check(rc == 0 and "ready to install" in out, "drying is fine", out)
    unchanged(before, out)

@case
def no_moonraker():
    printer()
    installed("1.0")
    World.releases[PRO] = [archive()]
    before = snapshot()
    write(CONFIG + "/snapmaker/product_info.json", '{"machine_type": "Snapmaker U1", "firmware_version": "2.0.0"}')
    refused(3, "Moonraker, the printer's local service, does not answer", extra={"MULTIACE_MOONRAKER_URL": "http://127.0.0.1:7199"})
    # --yes answers questions, it does not override an unknown state.
    refused(3, "does not answer", "--yes", extra={"MULTIACE_MOONRAKER_URL": "http://127.0.0.1:7199"})

@case
def downloads():
    printer()
    installed("1.0")
    good = archive()
    World.releases[PRO] = [(good[0], good[1][:-1] + b"X", good[2])]
    refused(1, "checksum of the download is wrong")
    World.releases[PRO] = [(good[0], good[1], "")]
    refused(1, "checksum of the download is wrong")
    World.releases[PRO] = [(good[0], good[1][:50000], good[2])]
    refused(1, "checksum of the download is wrong")
    # Right checksum, wrong content.
    World.releases[PRO] = [("v2.00.9", good[1], good[2])]
    refused(1, "does not contain version 2.00.9")
    evil = io.BytesIO()
    with tarfile.open(fileobj=evil, mode="w:gz") as t:
        i = tarfile.TarInfo("../etc/evil"); i.size = 1; t.addfile(i, io.BytesIO(b"x"))
    evil = evil.getvalue()
    World.releases[PRO] = [(TAG, evil, hashlib.sha256(evil).hexdigest())]
    # Which of the two checks stops it depends on the tar program.
    refused(1, "The ", "--yes")
    check(not os.path.exists("/etc/evil") and not os.path.exists("/tmp/etc/evil"), "nothing is written outside")
    World.releases = {}
    refused(1, "could not be read from GitHub")
    World.releases[PRO] = [good]
    refused(1, "could not be read from GitHub", "--version", "v9.9")
    refused(1, "Not a valid release tag", "--version", "../../x")
    # No space left.
    refused(1, "Not enough free space", extra={"MULTIACE_NEED_MB": "99999999"})

@case
def managed():
    printer()
    installed("1.0")
    World.releases[PRO] = [archive()]
    write(EXT + "/multiace/.multiace-managed", "")
    write("/tmp/mounts", "none %s/ace.py none rw 0 0\n" % EXTRAS)
    for args in ((), ("--yes",), ("--uninstall", "--yes"), ("--original", "--yes")):
        refused(2, "belongs to the paxx Extended Firmware", *args, extra={"MULTIACE_PROC_MOUNTS": "/tmp/mounts"})
    refused(2, "belongs to the paxx Extended Firmware", extra={"MULTIACE_MANAGED": "1"})
    # A marker without the mount is left over from an earlier firmware.
    rc, out = install("--check")
    check(rc == 0, "a stale marker does not block", out)

@case
def truncated():
    printer()
    World.releases[PRO] = [archive()]
    text = open(SRC + "/install.sh", "rb").read()
    check(text.rstrip().splitlines()[-1] == b'{ main "$@"; exit $?; }', "the last line starts the work")
    size = len(text.rstrip())
    before = snapshot()
    cuts = sorted(set(list(range(size - 60, size)) + list(range(0, size, size // 90))))
    for n in cuts:
        rc, out = install(script=text[:n])
        check("MultiAce Pro installer" not in out and "Printer:" not in out, "cut after %d of %d bytes: nothing runs" % (n, size), out)
    check(not World.requests and not events(), "no request, no restart")
    unchanged(before, "")

@case
def versions():
    """Never silently back to an older version."""
    printer()
    installed(NEWER)
    World.releases[PRO] = [archive(), archive("1.0")]
    out = refused(4, "OLDER")
    check("sh -s -- --yes" in out, "it says how to agree without a terminal", out)
    refused(4, "Stopped", answer="n")
    refused(4, "Stopped", answer="")
    rc, out = install("--yes", "--no-reboot")
    check(rc == 0 and version_installed() == VERSION, "goes back with --yes", out)
    # The shown command keeps the other options.
    out = refused(4, "OLDER", "--version", "v1.0", "--no-reboot")
    check("--version v1.0 --no-reboot --yes" in out, "options are repeated", out)
    rc, out = install("--version", "1.0", answer=("y", "c", "n", "n"))
    check(rc == 0 and version_installed() == "1.0", "goes back after a yes on the terminal", out)
    settings_kept()

@case
def from_the_first_numbers():
    """2.10.0 to 2.12.0 were the first releases, 1.1 came after them."""
    for old in ("2.10.0", "2.12.0"):
        printer() if old == "2.10.0" else None
        installed(old)
        World.releases[PRO] = [archive(), archive("2.12.0")]
        rc, out = install("--no-reboot")
        check(rc == 0 and "update from %s to %s" % (old, VERSION) in out and "OLDER" not in out, "updated without a question", out)
        check(version_installed() == VERSION, "the new version is installed")
        settings_kept()
    refused(4, "OLDER", "--version", "v2.12.0", "--no-reboot")

@case
def from_original_newer():
    printer()
    installed("2.02-pre", original=True)
    World.releases[PRO] = [archive()]
    out = refused(4, "newer than the multiACE this release is based on")
    check("multiACE 2.02-pre by decay71" in out, "the original is recognised", out)
    rc, out = install("--yes")
    check(rc == 0 and version_installed() == VERSION, "switches with --yes", out)
    settings_kept()

@case
def from_original_2011():
    """The version this release is based on: older, no question."""
    printer()
    installed("2.01.1", original=True)
    World.releases[PRO] = [archive()]
    rc, out = install("--no-reboot")
    check("multiACE 2.01.1 by decay71" in out, "the original is recognised", out)
    check(rc == 0 and "switch from multiACE 2.01.1 to MultiAce Pro " + VERSION in out, "switches without a question", out)
    check(version_installed() == VERSION, "MultiAce Pro is installed")
    settings_kept()

@case
def from_original_and_back():
    printer()
    installed("2.00", original=True)
    World.releases[PRO] = [archive()]
    World.releases[ORIGINAL] = [archive("2.00", original=True)]
    rc, out = install()
    check(rc == 0 and "switch from multiACE 2.00 to MultiAce Pro" in out, "switches with the plain line", out)
    settings_kept()
    check(PRO in read(EXTRAS + "/ace.py"), "MultiAce Pro is installed")
    refused(4, "original multiACE 2.00", "--original")
    rc, out = install("--original", "--yes")
    check(rc == 0 and version_installed() == "2.00", "goes back to the original", out)
    check(PRO not in read(EXTRAS + "/ace.py"), "the original program is installed")
    settings_kept()
    check(len(os.listdir(BACKUPS)) == 2, "each step made a backup")

@case
def original_on_firmware_22():
    printer()
    installed(VERSION)
    World.firmware = "2.2.0"
    World.releases[ORIGINAL] = [archive("2.00", original=True)]
    refused(1, "multiACE 2.00 does not support the printer's firmware 2.2.0", "--original", "--yes")
    check(version_installed() == VERSION, "MultiAce Pro stays installed")
    World.releases[ORIGINAL] = [archive("2.01.1", original=True)]
    rc, out = install("--original", "--yes")
    check(rc == 0 and version_installed() == "2.01.1", "a release that supports 2.2 is installed", out)

@case
def real_original():
    """With decay71's own release files, when a folder with them is given
    (MULTIACE_TEST_DOCKER_ARGS="-v FOLDER:/upstream:ro")."""
    files = {}
    for v in ("2.00", "2.01.1"):
        p = "/upstream/multiace-v%s.tar.gz" % v
        if not os.path.exists(p):
            print("skipped: no release files of the original"); return
        with open(p, "rb") as f: files[v] = f.read()
    printer()
    installed("2.01.1", data=files["2.01.1"])
    World.releases[PRO] = [archive()]
    World.releases[ORIGINAL] = [("v" + v, d, hashlib.sha256(d).hexdigest() + "  x\n") for v, d in files.items()]
    rc, out = install("--no-reboot")
    check(rc == 0 and "switch from multiACE 2.01.1 to MultiAce Pro" in out and version_installed() == VERSION, "2.01.1 to MultiAce Pro without a question", out)
    settings_kept()
    time.sleep(2)
    rc, out = install("--original", "--yes")
    check(rc == 0 and version_installed() == "2.00", "back to the original's latest release", out)
    check(PRO not in read(LAVA + "/multiace_update.sh"), "with the original's updater")
    settings_kept()
    time.sleep(2)
    rc, out = install()
    check(rc == 0 and "switch from multiACE 2.00 to MultiAce Pro" in out, "2.00 to MultiAce Pro without a question", out)
    settings_kept()
    rc, out = install("--original", "--version", "v2.01.1", "--check")
    check("switch to the original multiACE 2.01.1" in out, "a chosen release of the original", out)

@case
def update_source_note():
    printer()
    installed("2.00", original=True)
    write(EXT + "/ace.cfg", read(EXT + "/ace.cfg").replace("[ace]\n", "[ace]\nupdate_repo: decay71/multiACE\n", 1))
    World.releases[PRO] = [archive()]
    rc, out = install("--check")
    check("ace.cfg sets update_repo: decay71/multiACE" in out, "--check names it", out)

@case
def failed_install():
    printer()
    installed("1.0")
    def broken(root):
        p = root + "/install_multiace.sh"
        write(p, read(p).replace('log "Verifying install integrity..."', 'log "ERROR: test"; exit 1'), 0o755)
    World.releases[PRO] = [archive(change=broken)]
    rc, out = install()
    check(rc == 1 and "previous state is restored" in out, "the failure is reported", out)
    check(version_installed() == "1.0", "the old program is back")
    settings_kept()
    check("MY_OWN" in read(EXT + "/ace.cfg"), "the old ace.cfg is back")
    check(events() == [], "nothing was restarted", str(events()))

@case
def failed_first_install():
    """Nothing of a failed first installation stays, except /oem/.debug."""
    printer(debug=False)
    # Settings of an earlier installation are not lost by the way back.
    write(EXT + "/ace.cfg", "[ace]\nlanguage: de\n")
    write(EXT + "/multiace/ace_vars.cfg", "[Variables]\nace__mode = 'head'\n")
    def broken(root):
        p = root + "/install_multiace.sh"
        write(p, read(p).replace('log "=== Installation complete ==="', 'log "ERROR: test"; exit 1'), 0o755)
    World.releases[PRO] = [archive(change=broken)]
    before = snapshot()
    rc, out = install()
    check(rc == 1 and "previous state is restored" in out, "the failure is reported", out)
    check("/oem/.debug is still there" in out and "rm /oem/.debug" in out, "the file that stays is named", out)
    after = snapshot()
    skip = lambda p: p == "/oem/.debug" or p.startswith((BACKUPS, LAVA + "/.local"))
    diff = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p) and not skip(p))
    # The installer's own copies of the old ace.cfg are harmless.
    diff = [p for p in diff if not re.search(r"/ace\.cfg\.bak\.", p)]
    check(not diff, "the state before is back", str(diff))
    check(subprocess.run(["pgrep", "-f", "uvicorn main:app"], capture_output=True).returncode == 1, "no page server is left")
    check(events() == [], "nothing was restarted", str(events()))
    # The next run is a first installation again.
    World.releases[PRO] = [archive()]
    rc, out = install()
    check(rc == 0 and "no multiACE program" in out and wait_reboot(), "the next run is a first installation", out)

@case
def print_during_install():
    """Someone starts a print while the files are copied."""
    printer()
    installed("1.0")
    World.print_when = "/tmp/print-now"
    def starts(root):
        p = root + "/install_multiace.sh"
        write(p, read(p).replace('log "Verifying install integrity..."', 'touch /tmp/print-now'), 0o755)
    World.releases[PRO] = [archive(change=starts)]
    rc, out = install("--ace-firmware", "--yes")
    check(rc == 3 and "Klipper was not restarted. The printer is printing." in out, "it is said", out)
    check("Restart the printer when it is idle" in out and "ACE firmware step was skipped" in out, "what is left to do is said", out)
    check(version_installed() == VERSION, "the new program is installed", out)
    time.sleep(4)
    check(events() == [] and not os.path.exists("/tmp/acefw-started"), "nothing was restarted, no firmware written", str(events()))

@case
def print_before_reboot():
    """The print starts after Klipper's restart, before the printer's."""
    printer(debug=False)
    World.print_when = RESTARTED
    World.releases[PRO] = [archive()]
    rc, out = install()
    check(rc == 3 and "The printer was not restarted. The printer is printing." in out, "it is said", out)
    time.sleep(4)
    check(events() == ["klipper-restart"], "the printer is not restarted", str(events()))

@case
def print_during_uninstall():
    printer()
    installed(VERSION)
    World.print_when = "/tmp/print-now"
    p = EXT + "/multiace/uninstall_multiace.sh"
    write(p, read(p).replace('log "=== Uninstall complete ==="', "touch /tmp/print-now"), 0o755)
    rc, out = install("--uninstall", "--yes")
    check(rc == 3 and "The printer was not restarted. The printer is printing." in out, "it is said", out)
    time.sleep(4)
    check(events() == [], "the printer is not restarted", str(events()))
    os.unlink("/tmp/print-now")
    rc, out = install("--uninstall", "--yes")
    check(rc == 1 and "still has to be restarted to finish an earlier run" in out, "a second run names the restart that is due", out)

@case
def firmware_during_install():
    """An ACE update is started in the page while the files are copied: the
    page server, which writes it, stays as it is."""
    printer()
    installed("1.0")
    pid = read("/tmp/multiace_web.pid")
    def starts(root):
        p = root + "/install_multiace.sh"
        write(p, read(p).replace('log "Verifying install integrity..."', 'touch /tmp/ace-flashing'), 0o755)
    World.releases[PRO] = [archive(change=starts)]
    rc, out = install()
    check(rc == 3 and "firmware of an ACE unit is being updated" in out, "it is said", out)
    check(read("/tmp/multiace_web.pid") == pid and os.path.exists("/proc/" + pid.strip()), "the page server goes on")
    time.sleep(4)
    check(events() == [], "nothing was restarted", str(events()))
    r = subprocess.run(["bash", EXT + "/multiace/uninstall_multiace.sh", "--yes"], capture_output=True, text=True, env=env())
    check(r.returncode == 1 and version_installed() == VERSION, "the uninstall program refuses as well", r.stdout)

def release_errors(extra=None):
    printer()
    World.releases[PRO] = [archive()]
    for status in (403, 429):
        World.release_error = status
        out = refused(1, "limited number of requests per hour", extra=extra)
        check("internet connection" not in out, "no wrong hint", out)
    World.release_error = 404
    out = refused(1, "There is no final release yet", extra=extra)
    check("--version TAG" in out and "internet connection" not in out, "how to choose one is said", out)
    refused(1, "GitHub knows no release with this name", "--version", "v9.9", extra=extra)
    World.release_error = 500
    refused(1, "internet connection", extra=extra)

@case
def github_answers():
    release_errors()

@case
def github_answers_without_curl():
    release_errors({"PATH": no_curl()})

@case
def failed_merge():
    """Settings are never replaced by the defaults."""
    printer()
    installed("1.0")
    World.releases[PRO] = [archive(change=lambda r: write(r + "/tools/merge_ace_cfg.py", "raise SystemExit(2)\n"))]
    rc, out = install()
    check(rc == 0 and "could not be merged" in out, "it is said", out)
    settings_kept()
    check(os.path.exists(EXT + "/ace.cfg.new"), "the new defaults are next to it")

@case
def connection_lost():
    """The SSH connection drops while files are replaced: the work is
    finished, with a terminal (hang-up signal) and without (closed pipe)."""
    printer()
    World.releases[PRO] = [archive()]
    text = open(SRC + "/install.sh", "rb").read()
    for terminal in (True, False):
        shutil.rmtree(EXTRAS); os.makedirs(EXTRAS)
        for f in ("filament_feed", "filament_switch_sensor"): write("%s/%s.py" % (EXTRAS, f), "# stock extras/%s\n" % f)
        for f in (EVENTS, RESTARTED):
            if os.path.exists(f): os.unlink(f)
        if terminal:
            rfd, wfd = os.pipe()
            pid, out = pty.fork()
            if pid == 0:
                os.dup2(rfd, 0); os.close(wfd)
                os.execvpe(shell()[0], shell(), env())
            os.close(rfd); os.write(wfd, text); os.close(wfd)
            os.write(out, b"c\nn\nn\n")
        else:
            p = subprocess.Popen(shell(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env(), start_new_session=True)
            p.stdin.write(text); p.stdin.close(); out, pid = p.stdout.fileno(), p.pid
        seen = b""
        while b"Installing." not in seen:
            b = os.read(out, 4096)
            check(b, "the installer gets to work", seen.decode(errors="replace"))
            seen += b
        os.close(out)
        os.waitpid(pid, 0)
        check(version_installed() == VERSION and read(EXTRAS + "/filament_feed.py") == read(EXTRAS + "/filament_feed_ace.py"), "all files are in place")
        check("klipper-restart" in events() and wait_reboot(), "the restart follows (terminal: %s)" % terminal, str(events()))
        time.sleep(2)

@case
def klipper_not_ready():
    printer()
    World.releases[PRO] = [archive()]
    World.klippy_after_restart = "error"
    rc, out = install()
    check(rc == 1 and "Klipper did not get ready" in out and "tar -xzf " + BACKUPS in out, "says so and how to go back", out)
    check("sh -s -- --uninstall" in out, "after a first installation the way back is to uninstall", out)
    time.sleep(4)
    check("reboot" not in events(), "the printer is not restarted")

@case
def wrong_machine():
    printer()
    World.releases[PRO] = [archive()]
    World.firmware = "2.2.0"
    rc, out = install("--check")
    check(rc == 0 and "comes from multiACE 2.01.1. It was not tested by us" in out, "firmware 2.2 is supported, with a note", out)
    World.firmware = "2.3.0"
    refused(1, "newer than this release supports", "--yes")
    rc, out = install("--check")
    check(rc == 1 and "Blocked" in out, "--check says it is blocked", out)
    World.firmware = "1.3.0"
    refused(1, "too old", "--yes")
    World.firmware = ""
    refused(4, "firmware version of this printer could not be read")
    World.firmware, World.model = "2.1.0", "Snapmaker J1"
    refused(1, "is a Snapmaker J1")
    World.model = "Snapmaker U1"
    refused(1, "must run as root", user="lava")
    refused(1, "Unknown option", "--what")
    rc, out = install("--help")
    check(rc == 0 and "--ace-firmware" in out, "help", out)
    os.rename(LAVA + "/klipper", LAVA + "/klipper2")
    refused(1, "This is not a Snapmaker U1")

@case
def uninstall():
    printer()
    installed(VERSION)
    own_data()
    write(CONFIG + "/persistent/multiace_tag_captures.json", "{}")
    out = refused(4, "Remove multiACE", "--uninstall")
    check("The spool list and your own tag formats stay on the printer" in out, "it says what stays", out)
    refused(4, "Stopped", "--uninstall", answer="n")
    World.objects = {"print_stats": {"state": "printing"}}
    refused(3, "is printing", "--uninstall", "--yes")
    World.objects = {}
    rc, out = install("--uninstall", "--yes")
    check(rc == 0 and wait_reboot(), "removed and restarted", out)
    check(read(EXTRAS + "/filament_feed.py") == "# stock extras/filament_feed\n", "the printer's own file is back")
    check(not os.path.exists(EXTRAS + "/ace.py") and not os.path.exists(WEB), "the program is gone")
    left = [n for n in os.listdir(EXTRAS) if n.startswith("ace")]
    check(not left, "no module and no supplied tag format is left", str(left))
    own_data_kept("after the removal")
    check(os.listdir(EXT + "/multiace") == ["tag_formats"], "only the own tag formats are left of the settings", str(os.listdir(EXT + "/multiace")))
    check(not os.path.exists(CONFIG + "/persistent/multiace_tag_captures.json"), "raw tag data is gone")
    for w in ("The spool list was kept", SPOOLS, "Your own tag formats were kept", EXT + "/multiace/tag_formats"):
        check(w in out, "the output says: " + w, out)
    os.unlink(OWN_FORMAT); os.unlink(SPOOLS)
    check("extended/ace.cfg" not in read(CONFIG + "/printer.cfg"), "the include is gone")
    check(os.path.exists("/oem/.debug") and "rm /oem/.debug && reboot" in out, "/oem/.debug stays and is named", out)
    check("The page answers" not in out, "the page is not promised", out)
    subprocess.run(["tar", "-xzf", BACKUPS + "/" + os.listdir(BACKUPS)[0], "-C", "/"], check=True, env=env())
    settings_kept()
    own_data_kept("after unpacking the backup")
    check("extended/ace.cfg" in read(CONFIG + "/printer.cfg") and version_installed() == VERSION, "the backup brings all of it back")

@case
def ace_firmware():
    """The tool is called with the page running; a stand-in records how."""
    printer()
    tool = 'import sys\nopen("%s", "a").write("acefw:" + ",".join(sys.argv[1:]) + "\\n")\n' % EVENTS
    World.releases[PRO] = [archive(change=lambda r: write(r + "/tools/ace_firmware.py", tool))]
    rc, out = install("--ace-firmware", "--yes", "--no-reboot")
    check(rc == 0 and events() == ["klipper-restart", "acefw:--update,--yes"], "Klipper first, then the tool", out + str(events()))
    rc, out = install("--ace-firmware", "--no-reboot")
    check(events()[-1] == "acefw:--list" and "only with --yes" in out, "without a terminal it only lists", out)

RUNNING = {"state": "flashing", "ace": 0, "index": 1, "total": 1, "pct": 40, "msg": "Writing", "results": []}

def firmware_run(state, end, login=False, args=("--yes",), started=True):
    """A first installation with --ace-firmware, the real command line tool
    and a page whose update reports `state`. end(tty) returns the output that
    follows, or None when the terminal is gone (then rc is None as well)."""
    printer(debug=False)
    World.releases[PRO] = [archive()]
    write("/tmp/acefw-run.json", json.dumps(state))
    pid, tty = on_terminal("--ace-firmware", *args, login=login)
    out = end(tty)
    rc = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    if out is None:
        rc = None
        for _ in range(100):
            if not os.path.exists("/tmp/multiace-pro-install.lock"): break
            time.sleep(0.2)
        else: check(False, "the installer has ended")
    check(os.path.exists("/tmp/acefw-started") == started, "an update was started: %s" % started, str(out))
    return rc, out

def not_restarted(rc, out):
    """After a run that did not end well nothing is restarted."""
    page = read("/tmp/multiace_web.pid").strip()
    if out is not None:
        check(rc == 1, "exit code 1 (is %d)" % rc, out)
        check("NOT restarted" in out and "Do not restart the printer" in out, "it is said", out)
        check("The printer restarts now" not in out, "no restart is announced", out)
    time.sleep(5)
    check(events() == ["klipper-restart"], "the printer is not restarted", "%s\n%s" % (events(), out))
    check(read("/tmp/multiace_web.pid").strip() == page and os.path.exists("/proc/" + page), "the page server goes on")

@case
def firmware_interrupted():
    """Ctrl-C while a unit is written closes only the display."""
    def end(tty):
        out = read_until(tty, "Writing 40%")
        os.write(tty, b"\x03")
        return out + read_until(tty, None)
    not_restarted(*firmware_run(RUNNING, end))

@case
def firmware_connection_lost():
    def end(tty):
        read_until(tty, "Writing 40%")
        os.close(tty)
    not_restarted(*firmware_run(RUNNING, end, login=True))

@case
def firmware_unit_failed():
    why = "Leave the unit powered and do not restart the printer."
    state = dict(RUNNING, state="error", msg=why, results=[{"ace": 0, "ok": False, "msg": why}])
    not_restarted(*firmware_run(state, lambda tty: read_until(tty, None)))

@case
def firmware_done():
    """Only a run that ended well is followed by the restart."""
    state = dict(RUNNING, state="done", msg="All units are done.", results=[{"ace": 0, "ok": True, "msg": "1.1.60O"}])
    rc, out = firmware_run(state, lambda tty: read_until(tty, None))
    check(rc == 0 and "All units are done." in out, "done", out)
    check(wait_reboot() and events() == ["klipper-restart", "reboot"], "then the printer is restarted", str(events()))

def ended_before_start(rc, out):
    """No update was started: the restart after a first installation follows."""
    if out is not None:
        check(rc == 1, "exit code 1 (is %d)" % rc, out)
        check("ended before an update was started" in out, "it is said", out)
        check("Do not restart the printer" not in out and "NOT restarted" not in out, "no wrong advice", out)
    check(wait_reboot() and events() == ["klipper-restart", "reboot"], "the printer is restarted", "%s\n%s" % (events(), out))

QUESTION = "Type yes to go on:"

@case
def firmware_declined():
    def end(tty):
        out = read_until(tty, QUESTION)
        os.write(tty, b"no\n")
        return out + read_until(tty, None)
    ended_before_start(*firmware_run(RUNNING, end, args=(), started=False))

@case
def firmware_question_interrupted():
    def end(tty):
        out = read_until(tty, QUESTION)
        time.sleep(1)    # Python misses a signal between the prompt and its read
        os.write(tty, b"\x03")
        return out + read_until(tty, None)
    ended_before_start(*firmware_run(RUNNING, end, args=(), started=False))

def question_lost(login):
    def end(tty):
        read_until(tty, QUESTION)
        os.close(tty)
    ended_before_start(*firmware_run(RUNNING, end, login=login, args=(), started=False))

@case
def firmware_question_connection_lost():
    """The tool gets the hang-up signal."""
    question_lost(True)

@case
def firmware_question_terminal_gone():
    """The tool gets no signal, only the end of its input."""
    question_lost(False)

@case
def firmware_start_refused():
    write("/tmp/acefw-start", "refused")
    rc, out = firmware_run(RUNNING, lambda tty: read_until(tty, None), started=False)
    check("The service said no." in out, "the reason is given", out)
    ended_before_start(rc, out)

@case
def firmware_start_refused_other_run():
    """Refused because an update from the page has just begun; its status
    address still shows the state before."""
    write("/tmp/acefw-start", "running")
    not_restarted(*firmware_run(RUNNING, lambda tty: read_until(tty, None), started=False))

@case
def firmware_start_answer_lost():
    """The request arrived, the answer did not: an update may run. Even when
    the page shows none, nothing is restarted."""
    write("/tmp/acefw-start", "lost")
    not_restarted(*firmware_run(dict(RUNNING, state="idle", msg=""), lambda tty: read_until(tty, None)))

@case
def firmware_tool_status():
    """Status 3 is for the installer only; for everybody else 1 stays 1."""
    printer()
    installed(VERSION)
    for extra, want in (({}, 1), ({"MULTIACE_INSTALLER": "1"}, 3)):
        r = subprocess.run(["python3", WEB + "/tools/ace_firmware.py", "--update"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, env=env(**extra))
        check(r.returncode == want and "Add --yes" in r.stderr, "status %d (is %d)" % (want, r.returncode), r.stderr)

# ---- touchscreen ----

# Stands in for multiace/screen/screen.sh. /tmp/screen-check and
# /tmp/screen-fail hold a reason to refuse or to fail.
SCREEN_SH = """#!/bin/sh
S=/oem/apps/fake-screen
case "$1" in
  check) [ ! -f /tmp/screen-check ] || { cat /tmp/screen-check; exit 5; } ;;
  status) if [ -f /tmp/screen-other ]; then echo other; elif [ -f $S ]; then echo "installed $(cat $S)$(cat /tmp/screen-off 2>/dev/null)"; else echo none; fi ;;
  install) [ ! -f /tmp/screen-fail ] || { cat /tmp/screen-fail; exit 1; }
     mkdir -p /oem/apps; tar -xzOf "$2" VERSION >$S; echo screen-install >>/tmp/events ;;
  remove) if [ -f /tmp/screen-remove-fail ]; then rm -f $S; mkdir -p /oem/apps/before-mp; echo "No space for the earlier settings."; exit 1; fi
     rm -rf $S /oem/apps/before-mp; echo screen-remove >>/tmp/events ;;
esac
"""

def with_screen(version="1.0.0", pro=VERSION):
    def change(tree):
        shutil.rmtree(tree + "/screen", ignore_errors=True)
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as t:
            i = tarfile.TarInfo("VERSION"); i.size = len(version) + 1
            t.addfile(i, io.BytesIO(version.encode() + b"\n"))
        write(tree + "/screen/screen.sh", SCREEN_SH, 0o755)
        write(tree + "/screen/PACKAGE", "version %s\nsha256 %s\n" % (version, hashlib.sha256(raw.getvalue()).hexdigest()))
        os.makedirs(tree + "/../dist", exist_ok=True)
        with open(tree + "/../dist/screen.tar.gz", "wb") as f: f.write(raw.getvalue())
    return archive(pro, change=change)

FAKE, KEPT = "/oem/apps/fake-screen", "/oem/apps/multiace-screen.sh"

@case
def screen_question():
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install()
    check(rc == 0 and "add --screen" in out and not os.path.exists(FAKE), "without a terminal it is only named", out)
    rc, out = install(answer=("c", "n", "n"))
    check(rc == 0 and "stays Snapmaker's own" in out and not os.path.exists(FAKE), "no means no", out)
    check(events() == ["klipper-restart"] * 2, "no restart of the printer for it", str(events()))
    rc, out = install(answer=("c", "n", "y"))
    check(rc == 0 and read(FAKE).strip() == "1.0.0" and os.path.exists(KEPT), "yes installs it", out)
    check(not os.path.exists("/tmp/acefw-started"), "and no ACE firmware", out)
    check(events()[-2:] == ["klipper-restart", "screen-install"] or wait_reboot(), "it comes after Klipper", str(events()))
    check(wait_reboot(), "the printer restarts once", str(events()))

DONE = dict(RUNNING, state="done", msg="All units are done.", results=[{"ace": 0, "ok": True, "msg": "1.1.60O"}])
ALL = ["klipper-restart", "screen-install", "reboot"]

def everything_new(units=None):
    printer(debug=False)
    World.releases[PRO] = [with_screen()]
    write("/tmp/acefw-run.json", json.dumps(DONE))
    if units is not None: write("/tmp/acefw-units", json.dumps(units))

@case
def everything_in_one_line():
    """The documented line on a new printer: one question, then the program,
    the page, the touchscreen, the ACE firmware and one restart."""
    everything_new()
    rc, out = install(answer="y")
    check(rc == 0 and version_installed() == VERSION, "the program", out)
    check("not from Anycubic" in out and "stay unusable" in out, "the risk is named before the answer", out)
    check(read(FAKE).strip() == "1.0.0", "the touchscreen", out)
    check(os.path.exists("/tmp/acefw-started") and "All units are done." in out, "the ACE firmware", out)
    check("Type yes to go on" not in out and "Not installed: the ACE firmware" not in out, "nothing is left to do", out)
    check(wait_reboot() and events() == ALL, "one restart at the end", str(events()))

@case
def everything_without_terminal():
    everything_new()
    rc, out = install()
    check(rc == 0 and "--all" in out and not os.path.exists(FAKE) and not os.path.exists("/tmp/acefw-started"), "without a terminal the rest is only named", out)
    check("Not installed: the ACE firmware" in out and "answer y" in out, "how to add the firmware", out)
    check(wait_reboot(), "restart")
    time.sleep(2); os.unlink(EVENTS)
    rc, out = install("--all")
    check(rc == 0 and os.path.exists(FAKE) and os.path.exists("/tmp/acefw-started"), "--all installs everything", out)
    check(wait_reboot() and events() == ALL, "one restart at the end", str(events()))

@case
def everything_stopped():
    everything_new()
    refused(4, "Stopped", answer="n")
    refused(4, "Stopped", answer="")

@case
def everything_choose():
    everything_new()
    rc, out = install(answer=("c", "y", "n"))
    check(rc == 0 and os.path.exists("/tmp/acefw-started") and not os.path.exists(FAKE), "only the ACE firmware", out)
    check(wait_reboot() and events() == ["klipper-restart", "reboot"], "one restart at the end", str(events()))

@case
def everything_is_there():
    """An update of a complete installation asks nothing."""
    everything_new([[0, {"state": "current", "firmware": "1.1.60O"}]])
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    check(rc == 0 and os.path.exists(FAKE), "the touchscreen is there", out)
    rc, out = install(answer=())
    check(rc == 0 and "can install everything" not in out and not os.path.exists("/tmp/acefw-started"), "no question", out)
    check("Not installed: the ACE firmware" not in out, "a unit that has it is not named as open", out)

@case
def everything_leaves_an_ace_pro():
    """The first ACE Pro is never offered or updated by the installer."""
    old = {"kind": "acepro", "firmware": "V1.3.863", "target": "CV1.3.871"}
    everything_new([[0, {}], [0, dict(old, ace=1, number=2)]])
    rc, out = install(answer="y")
    check(rc == 0 and json.loads(read("/tmp/acefw-started"))["aces"] == [0], "only the ACE 2 Pro is updated", out)
    check("Unit 2: an ACE Pro reads" in out and "--update --ace 2" in out, "it is said how to update it", out)

@case
def everything_with_only_an_ace_pro():
    everything_new([[0, {"kind": "acepro", "firmware": "V1.3.863"}]])
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    rc, out = install(answer=())
    check(rc == 0 and "can install everything" not in out and not os.path.exists("/tmp/acefw-started"), "no question", out)

@case
def everything_only_what_was_named():
    """What the question did not name is not installed, also after a yes."""
    everything_new([[0, {"state": "current", "firmware": "1.1.60O"}]])
    installed(VERSION)
    pid, tty = on_terminal("--no-reboot")
    out = read_until(tty, "[y/c/n]")
    check("ACE2-Open" not in out and "touchscreen" in out, "only the touchscreen is offered", out)
    write("/tmp/acefw-units", "[[0, {}]]")
    os.write(tty, b"y\n")
    out += read_until(tty, None); os.waitpid(pid, 0)
    check(os.path.exists(FAKE) and not os.path.exists("/tmp/acefw-started"), "no firmware for a unit that came later", out)
    write("/tmp/screen-off", " (off)")
    rc, out = install("--no-reboot", answer="y")
    check(rc == 0 and "as you chose" in out and events().count("screen-install") == 1, "pages that were switched off stay off", out)
    check(os.path.exists("/tmp/acefw-started"), "the unit is updated now", out)
    rc, out = install("--all", "--no-reboot")
    check(rc == 0 and "as you chose" in out and events().count("screen-install") == 1, "the same with --all", out)

@case
def everything_after_a_failed_unit():
    everything_new()
    installed(VERSION)
    write("/tmp/acefw-card-error", "")
    refused(3, "partly written", "--all")

@case
def everything_names_what_is_left():
    everything_new([[0, {}], [0, {"ace": 1, "number": 2, "state": "offline", "reason": "This unit is not connected."}]])
    rc, out = install(answer="y")
    check(rc == 0 and "Not updated now:" in out and "Unit 2: offline" in out and "run the same line again" in out, "it is said", out)
    check(json.loads(read("/tmp/acefw-started"))["aces"] == [0], "the other one is updated")

@case
def everything_units_late():
    """The units connect one after another after Klipper's restart."""
    everything_new([[2, {}], [3, {"ace": 1, "number": 2}]])
    rc, out = install(answer="y")
    check(rc == 0 and "Waiting for the ACE units" in out, "it waits", out)
    check(json.loads(read("/tmp/acefw-started"))["aces"] == [0, 1], "both units are updated", read("/tmp/acefw-started"))

@case
def everything_without_units():
    """Installed before the units are connected: the rest is finished."""
    everything_new([])
    rc, out = install(answer="y")
    check(rc == 0 and "No ACE unit found." in out and "run the same line again" in out, "it is said", out)
    check(not os.path.exists("/tmp/acefw-started") and os.path.exists(FAKE), "the rest is installed", out)
    check(wait_reboot() and events() == ALL, "and the printer restarts", str(events()))

@case
def screen_update_and_remove():
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install("--yes", "--no-reboot")
    check(rc == 0 and os.path.exists(FAKE) and "Restart the printer" in out, "--yes includes it", out)
    rc, out = install()
    check(rc == 0 and "1.0.0 are installed" in out and events().count("screen-install") == 1, "the same version is not installed twice", out)
    World.releases[PRO] = [with_screen("1.1.0")]
    rc, out = install("--no-reboot")
    check(rc == 0 and "update from 1.0.0 to 1.1.0" in out and read(FAKE).strip() == "1.1.0", "an update needs no question", out)
    rc, out = install("--check")
    check(rc == 0 and "pages, version 1.1.0" in out, "--check names it", out)
    write("/tmp/screen-off", " (off)")
    World.releases[PRO] = [with_screen("1.2.0")]
    rc, out = install("--yes", "--no-reboot")
    check(rc == 0 and "as you chose" in out and read(FAKE).strip() == "1.1.0", "a screen that was switched off stays off", out)
    World.releases[PRO] = [with_screen("1.1.0")]
    rc, out = install("--no-screen", "--no-reboot")
    check(rc == 0 and not os.path.exists(FAKE) and not os.path.exists(KEPT), "--no-screen takes it off", out)
    check(version_installed() == VERSION, "the rest stays", out)

@case
def screen_not_possible():
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    write("/tmp/screen-check", "It needs the Extended Firmware.\n")
    rc, out = install("--yes")
    check(rc == 0 and "stays Snapmaker's own. It needs the Extended Firmware." in out, "the reason is given", out)
    rc, out = install("--screen")
    check(rc == 0 and "not installed: It needs the Extended Firmware." in out and not os.path.exists(FAKE), "also when it was asked for", out)
    os.remove("/tmp/screen-check")
    write("/tmp/screen-other", "")
    rc, out = install("--screen")
    check(rc == 0 and "another program" in out and not os.path.exists(FAKE), "another program is left alone", out)
    os.remove("/tmp/screen-other")
    write("/tmp/screen-fail", "The disk is full.\n")
    rc, out = install("--screen")
    check(rc == 0 and "stays as it was: The disk is full." in out and version_installed() == VERSION, "a failure changes nothing else", out)
    check(not wait_reboot() and not os.path.exists(KEPT), "and restarts nothing", str(events()))
    refused(1, "cannot be combined", "--screen", "--uninstall")

@case
def screen_uninstall():
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    check(rc == 0 and os.path.exists(FAKE), "installed", out)
    rc, out = install("--uninstall", "--yes")
    check(rc == 0 and not os.path.exists(FAKE) and not os.path.exists(KEPT), "removed together", out)
    check(events()[-1:] == ["reboot"] or wait_reboot(), "one restart", str(events()))

@case
def screen_original():
    printer()
    World.releases[PRO] = [with_screen()]
    World.releases[ORIGINAL] = [archive("2.01.1", original=True)]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    check(rc == 0 and os.path.exists(FAKE), "installed", out)
    rc, out = install("--original", "--yes", "--no-reboot")
    check(rc == 0 and not os.path.exists(FAKE) and version_installed() == "2.01.1", "the original comes with Snapmaker's screen", out)

@case
def screen_alone():
    """--no-screen with our pages installed takes only them off, whatever else is wrong."""
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    check(rc == 0 and os.path.exists(FAKE), "installed", out)
    before = events().count("klipper-restart")
    World.firmware, World.klippy_after_restart, World.klippy, World.release_error = "2.3.0", "error", "error", 404
    rc, out = install("--no-screen", "--no-reboot")
    check(rc == 0 and not os.path.exists(FAKE) and not os.path.exists(KEPT), "new firmware, Klipper in error, no internet: off", out)
    check(events().count("klipper-restart") == before and version_installed() == VERSION and "Nothing was changed" not in out, "multiACE is not touched", out)

@case
def screen_off_during_print():
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    World.objects = {"print_stats": {"state": "printing"}}
    rc, out = install("--no-screen")
    check(rc == 3 and os.path.exists(FAKE), "not while it prints", out)

@case
def screen_original_klipper_error():
    printer()
    World.releases[PRO] = [with_screen()]
    World.releases[ORIGINAL] = [archive("2.01.1", original=True)]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    os.path.exists(RESTARTED) and os.unlink(RESTARTED)
    World.klippy_after_restart = "error"
    rc, out = install("--original", "--yes")
    check(rc == 1 and "Klipper did not get ready" in out and not os.path.exists(FAKE), "our pages are off although Klipper failed", out)

@case
def screen_remove_twice():
    """A removal that failed half way is finished by the next one."""
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    write("/tmp/screen-remove-fail", "")
    rc, out = install("--no-screen", "--no-reboot")
    check(rc == 1 and "No space for the earlier" in out and "--no-screen" in out and os.path.exists(KEPT), "it says so", out)
    os.unlink("/tmp/screen-remove-fail")
    rc, out = install("--no-screen", "--no-reboot")
    check(rc == 0 and not os.path.exists("/oem/apps/before-mp") and not os.path.exists(KEPT), "the second one finishes it", out)

@case
def screen_after_firmware_update():
    """The new firmware has a screen program that the pages do not know."""
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    write("/tmp/screen-check", "Nobody tried this version.\n")
    rc, out = install("--yes", "--no-reboot")
    check(rc == 0 and "do not fit this printer firmware: Nobody tried" in out and "1.0.0 are installed\n" not in out, "it is said", out)
    # They have switched themselves off; a release that fits is installed.
    write("/tmp/screen-off", " (off)")
    cfg = EXT + "/extended2.cfg"
    old = read(cfg) if os.path.exists(cfg) else ""
    write(cfg, old + "\n[components]\ngui: helixscreen\n")
    rc, out = install("--yes", "--no-reboot")
    check(rc == 0 and "do not fit" in out and "as you chose" not in out, "not called the user's choice", out)
    os.unlink("/tmp/screen-check")
    World.releases[PRO] = [with_screen("1.1.0")]
    rc, out = install("--yes", "--no-reboot")
    check(rc == 0 and "update from 1.0.0 to 1.1.0" in out and read(FAKE).strip() == "1.1.0", "the next release that fits comes on", out)

@case
def screen_script_lost():
    printer()
    World.releases[PRO] = [with_screen()]
    installed(VERSION)
    rc, out = install("--screen", "--no-reboot")
    os.unlink(KEPT)
    rc, out = install("--yes", "--no-reboot")
    check(rc == 0 and os.path.exists(KEPT), "the copy is made again", out)
    os.unlink(KEPT)
    write("/oem/apps/helixscreen/latest/bin/stockshim.so", "x")
    rc, out = install("--uninstall", "--yes", "--no-reboot")
    check(rc == 0 and "pages are still installed" in out and "--no-screen" in out, "uninstall says that they stay", out)
    rc, out = install("--no-screen", "--no-reboot")
    check(rc == 0 and not os.path.exists(FAKE), "--no-screen gets the program from the release", out)
    rc, out = install("--screen", "--yes", "--no-reboot")
    check(rc == 0 and os.path.exists(FAKE), "installed again", out)
    os.unlink(EXT + "/multiace/uninstall_multiace.sh")
    rc, out = install("--uninstall", "--yes", "--no-reboot")
    check(rc == 0 and not os.path.exists(FAKE), "--uninstall also takes off pages that are left alone", out)

@case
def restart_remembered():
    """A restart that was held back is done by the next run, once."""
    write("/tmp/boot-id", "boot one\n")
    state = dict(RUNNING, state="error", msg="Failed.", results=[{"ace": 0, "ok": False, "msg": "Failed."}])
    not_restarted(*firmware_run(state, lambda tty: read_until(tty, None)))
    due = "still has to be restarted to finish an earlier run"
    rc, out = install("--check")
    check(due in out, "--check names it", out)
    # The unit is repaired, the second run does not touch the units.
    os.unlink("/tmp/acefw-started")
    rc, out = install("--no-reboot")
    check(rc == 0 and due in out and "Restart the printer to finish the installation" in out, "with --no-reboot it is named", out)
    time.sleep(4)
    check("reboot" not in events(), "and not done", str(events()))
    rc, out = install()
    check(rc == 0 and "repair" in out and "The printer restarts now" in out, "the next run restarts the printer", out)
    check(wait_reboot(), "the printer is restarted", str(events()))
    # After the restart, even if /tmp has kept the file.
    write("/tmp/boot-id", "boot two\n")
    check(os.path.exists("/tmp/multiace-restart-needed"), "the file is still there")
    rc, out = install()
    check(rc == 0 and due not in out and "restarts now" not in out, "nothing is due any more", out)
    time.sleep(4)
    check(events().count("reboot") == 1, "no second restart", str(events()))

@case
def restart_remembered_after_print():
    """Held back by a print, before Klipper's restart; then the update button."""
    printer(debug=False)
    World.print_when = "/tmp/print-now"
    def starts(root):
        p = root + "/install_multiace.sh"
        write(p, read(p).replace('log "Verifying install integrity..."', 'touch /tmp/print-now'), 0o755)
    World.releases[PRO] = [archive(change=starts)]
    rc, out = install()
    check(rc == 3 and "Klipper was not restarted" in out and events() == [], "held back", out)
    os.unlink("/tmp/print-now")
    World.releases[PRO] = [archive(NEWER), archive()]
    World.static = "v" + NEWER
    r = subprocess.run(["bash", LAVA + "/multiace_update.sh", "apply"], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       env=env(MULTIACE_UPDATE_URL_BASE="http://127.0.0.1:8099/static", MULTIACE_WEB_PID="1"))
    check(r.returncode == 0 and "STATUS: klipper_restarted" in r.stdout and "STATUS: please_reboot_printer" in r.stdout,
          "the update button says that the restart is due", r.stdout + r.stderr)
    World.releases[PRO] = [archive(NEWER)]
    time.sleep(2)
    rc, out = install()
    check(rc == 0 and wait_reboot(), "the next run restarts the printer", out)

def stand_in_tool(text):
    printer(debug=False)
    World.releases[PRO] = [archive(change=lambda r: write(r + "/tools/ace_firmware.py", text))]

@case
def firmware_state_unreadable():
    """The tool reports success, but the page does not answer any more."""
    stand_in_tool('open("/tmp/acefw-silent", "w")\n')
    not_restarted(*install("--ace-firmware", "--yes"))

@case
def firmware_still_running():
    """The tool reports success, but the page still writes. Without a reboot
    the advice to restart the printer is left out as well."""
    stand_in_tool('open("/tmp/ace-flashing", "w")\n')
    rc, out = install("--ace-firmware", "--yes", "--no-reboot")
    not_restarted(rc, out)
    check("Restart the printer to finish" not in out, "no wrong advice", out)

@case
def firmware_only_listed():
    """Without a terminal and without --yes nothing is written, so the
    restart after a first installation is not held back."""
    printer(debug=False)
    World.releases[PRO] = [archive()]
    rc, out = install("--ace-firmware")
    check(rc == 1 and "only with --yes" in out and not os.path.exists("/tmp/acefw-started"), "only listed", out)
    check(wait_reboot(), "the printer is restarted", out)

@case
def two_at_once():
    printer()
    World.releases[PRO] = [archive()]
    write("/tmp/multiace-pro-install.lock/pid", str(os.getpid()))
    rc, out = install()
    check(rc == 1 and "already running" in out, "a second run stops", out)
    write("/tmp/multiace-pro-install.lock/pid", "99999999")
    rc, out = install("--no-reboot")
    check(rc == 0, "a left over lock does not block", out)

def no_curl():
    """A PATH with everything but curl."""
    os.makedirs("/nocurl")
    for d in reversed(env()["PATH"].split(":")):
        for n in os.listdir(d) if os.path.isdir(d) else ():
            if n != "curl":
                try: os.symlink(d + "/" + n, "/nocurl/" + n)
                except FileExistsError: os.unlink("/nocurl/" + n); os.symlink(d + "/" + n, "/nocurl/" + n)
    return "/nocurl"

@case
def without_curl():
    printer()
    World.releases[PRO] = [archive()]
    rc, out = install("--no-reboot", extra={"PATH": no_curl()})
    check(rc == 0 and version_installed() == VERSION, "works with wget", out)

@case
def version_compare():
    lines = read(SRC + "/install.sh").rstrip().splitlines()
    write("/tmp/lib.sh", "\n".join(lines[:-1]) + "\n")
    rows = [("2.00", "2.00.1", "older"), ("2.00.1", "2.00", "newer"), ("2.00.1", "2.00.1", "same"),
            ("v2.00.1", "2.00.1", "same"), ("2.01-pre", "2.00.1", "newer"), ("2.01-pre", "2.01", "older"),
            ("2.01-pre2", "2.01-pre", "newer"), ("2.01.1", "2.00.1", "newer"), ("1.99.1", "2.00.1", "older"),
            ("1.27b", "2.00.1", "older"), ("1.30b-pre1", "1.30b", "older"), ("2.00.9", "2.00.10", "older"),
            ("?", "2.00.1", "unknown"), ("2.00.1-pre", "2.00", "newer"), ("2.01.1", "2.10.0", "older"),
            ("2.9", "2.10.0", "older"), ("2.10", "2.10.0", "same"), ("2.10.0", "2.10.1", "older"), ("2.11-pre", "2.10.0", "newer")]
    for a, b, want in rows:
        r = subprocess.run(shell() + ["-c", '. /tmp/lib.sh; helper compare "$1" "$2"', "x", a, b],
                           capture_output=True, text=True, env=env())
        check(r.stdout.strip() == want, "%s against %s is %s" % (a, b, want), r.stdout + r.stderr)
    for v, want in (("1.4.0", "ok"), ("1.3.9", "old"), ("2.1.2", "ok"), ("V2.1.0", "ok"), ("2.2.0", "ok"), ("2.2.9", "ok"), ("2.3.0", "new"), ("", "unknown")):
        r = subprocess.run(shell() + ["-c", '. /tmp/lib.sh; helper firmware "$1" "$FW_MIN" "$FW_BELOW"', "x", v],
                           capture_output=True, text=True, env=env())
        check(r.stdout.strip() == want, "firmware %s is %s" % (v, want), r.stdout + r.stderr)

@case
def page_updater():
    """multiace_update.sh, the program behind the update button."""
    printer()
    installed("1.0")
    World.releases[PRO] = [archive()]
    def run(*a, **e):
        r = subprocess.run(["bash", LAVA + "/multiace_update.sh"] + list(a), capture_output=True, text=True,
                           env=env(MULTIACE_UPDATE_URL_BASE="http://127.0.0.1:8099/static", **e), stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr
    def set_version(v):
        write(EXTRAS + "/ace.py", re.sub(r'^MULTIACE_VERSION = .*$', 'MULTIACE_VERSION = "%s"' % v, read(EXTRAS + "/ace.py"), flags=re.M))
    for cur, lat, want in (("1.0", TAG, "update_available"), (VERSION, TAG, "STATUS: up_to_date"),
                           (NEXT + "-pre", TAG, "newer_than"), (NEXT, TAG, "newer_than"), ("2.10.0", TAG, "update_available"), ("2.12.0", TAG, "update_available"),
                           (VERSION, "v1.0", "newer_than"), (VERSION, "v2.12.0", "newer_than"), ("2.01-pre", "v2.01", "update_available"),
                           ("2.00.9", "v2.00.10", "update_available"), ("1.30b", "v2.00", "update_available")):
        set_version(cur); World.static = lat
        rc, out = run("check")
        check(rc == 0 and want in out, "%s with release %s: %s" % (cur, lat, want), out)
    World.static = TAG
    set_version(NEXT + "-pre")
    rc, out = run("apply")
    check(rc == 0 and "refusing_downgrade" in out and version_installed() == NEXT + "-pre", "no silent downgrade", out)
    set_version("1.0")
    before = snapshot()
    World.objects = {"print_stats": {"state": "printing"}}
    rc, out = run("apply")
    check(rc == 1 and "a print is running" in out, "refused while printing", out)
    World.objects = {}
    write("/tmp/ace-flashing", "")
    rc, out = run("apply")
    check(rc == 1 and "ACE unit is being updated" in out, "refused while an ACE is flashed", out)
    os.unlink("/tmp/ace-flashing")
    # A run that has failed: a unit may be half written. Both addresses count.
    write("/tmp/acefw-run.json", '{"state": "error"}')
    for flag in ("/tmp/acefw-started", "/tmp/acefw-card-error"):
        write(flag, "")
        rc, out = run("apply")
        check(rc == 1 and "STATUS: not_updated - the last ACE firmware update ended with an error" in out, "refused after a failed unit", out)
        check("repair it first" in out and "restart the printer" in out, "the way on is named", out)
        check(snapshot() == before and events() == [], "nothing was changed")
        os.unlink(flag)
    for words, ace in (("filament change", {"swap_in_progress": True}),
                       ("loaded or unloaded", {"head_loading": {"0": False, "2": True}}),
                       ("moving filament", {"aces": [{"slots": [{"status": "feeding"}]}]})):
        World.objects = {"ace": ace}
        rc, out = run("apply")
        check(rc == 1 and words in out and "STATUS: not_updated" in out, "refused: " + words, out)
    World.objects = {}
    rc, out = run("apply", MULTIACE_NEED_MB="99999999")
    check(rc == 1 and "not enough free space" in out, "refused without space", out)
    check(snapshot() == before and events() == [], "nothing was changed")
    # Klipper busy with a command (ACE_UPDATE_APPLY itself) or stopped is no
    # reason to refuse.
    World.objects = {"idle_timeout": {"state": "Printing"}}
    rc, out = run("apply")
    check(rc == 0 and version_installed() == VERSION and "done from=1.0" in out, "updated", out)
    check("please_reboot" not in out, "no restart of the printer is asked for", out)
    settings_kept()
    # A folder on a web server with files that are named like the original's.
    World.static_name = ""
    rc, out = run("assets")
    check(rc == 0 and "/static/multiace-%s.tar.gz\n" % TAG in out and "/static/multiace-%s.tar.gz.sha256" % TAG in out, "the old name is found as well", out)
    World.static_name = "pro-"
    rc, out = run("assets")
    check(rc == 0 and "/static/multiace-pro-%s.tar.gz\n" % TAG in out, "the new name comes first", out)
    # --force passes the refusal, Klipper is restarted as well.
    World.objects = {}
    time.sleep(2)
    write("/tmp/acefw-started", "")
    rc, out = run("apply", "--force", MULTIACE_WEB_PID="1")
    check(rc == 0 and "STATUS: klipper_restarted" in out, "--force passes", out)
    os.unlink("/tmp/acefw-started")
    # The run fails while the files are copied: Klipper is left alone.
    def fails(root):
        p = root + "/install_multiace.sh"
        write(p, read(p).replace('log "Verifying install integrity..."', 'touch /tmp/acefw-started'), 0o755)
    World.releases[PRO] = [archive(change=fails)]
    set_version("1.0")
    time.sleep(2)
    n = len(events())
    rc, out = run("apply", MULTIACE_WEB_PID="1")
    check(rc == 0 and "repair that unit first - Klipper not restarted" in out and "please_reboot" in out, "it is said", out)
    check(len(events()) == n, "Klipper is not restarted", str(events()))

@case
def page_update_failed():
    """The disk is full in the middle: a cut off module, ace.py already new.
    The version before is put back and the update is offered again."""
    printer()
    installed("1.0")
    # A file system fault in the middle of copying, or right before the end.
    for place, text in (('log "  Klipper kinematics installed"', 'head -c 100 "$EXTRAS_DIR/ace_protocol.py" >/tmp/x; cat /tmp/x >"$EXTRAS_DIR/ace_protocol.py"; exit 1'),
                        ('log "=== Installation complete ==="', 'exit 1')):
        def broken(root):
            p = root + "/install_multiace.sh"
            check(place in read(p), "the place exists")
            write(p, read(p).replace(place, text), 0o755)
        World.releases[PRO] = [archive(change=broken)]
        World.static = TAG
        before = snapshot()
        def run(*a):
            r = subprocess.run(["bash", LAVA + "/multiace_update.sh"] + list(a), capture_output=True, text=True, stdin=subprocess.DEVNULL,
                               env=env(MULTIACE_UPDATE_URL_BASE="http://127.0.0.1:8099/static", MULTIACE_WEB_PID="1"))
            return r.returncode, r.stdout + r.stderr
        rc, out = run("apply")
        check(rc == 1 and "the previous version is restored" in out, "the failure is reported", out)
        after = snapshot()
        diff = [p for p in before if before[p] != after.get(p)]
        check(not diff, "every file is the old one", str(diff))
        check(version_installed() == "1.0" and events() == [], "the old version, nothing restarted", out)
        rc, out = run("check")
        check("update_available" in out, "the update is offered again", out)
    settings_kept()
    World.releases[PRO] = [archive()]
    rc, out = run("apply")
    check(rc == 0 and version_installed() == VERSION, "and works the next time", out)

@case
def page_updater_github_answers():
    printer()
    installed("1.0")
    # The updater asks api.github.com itself: a curl that asks the fake.
    real = shutil.which("curl", path="/usr/bin:/bin")
    stub("curl", 'for a; do shift; case "$a" in https://api.github.com/*) a="http://127.0.0.1:8099/${a#https://api.github.com/}" ;; esac; set -- "$@" "$a"; done; exec %s "$@"' % real)
    for status, words in ((403, "limited number of requests per hour"), (404, "no final release"), (500, "internet connection")):
        World.release_error = status
        r = subprocess.run(["bash", LAVA + "/multiace_update.sh", "check"], capture_output=True, text=True, env=env(), stdin=subprocess.DEVNULL)
        check(r.returncode == 1 and words in r.stdout, "%d: %s" % (status, words), r.stdout + r.stderr)

@case
def actions_pinned():
    """Actions by full commit, and none in the job that may write releases."""
    folder = SRC + "/.github/workflows/"
    for n in os.listdir(folder):
        for line in re.findall(r"^\s*-?\s*uses:\s*(.+)$", read(folder + n), re.M):
            check(line.startswith("./") or re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v[\d.]+", line), "%s: %s" % (n, line))
    job = read(folder + "release.yml").split("\n  publish:\n")[1]
    check("contents: write" in job and "uses:" not in job, "no action in the publish job")

@case
def update_repo_default():
    """Unset means this fork, a value in ace.cfg wins, in all three places."""
    import ast
    main = ast.parse(read(SRC + "/multiace/web/backend/main.py"))
    ns = {"Path": __import__("pathlib").Path, "re": re, "_resolve_cfg_path": lambda: "/tmp/ace.cfg"}
    want = {"_read_update_cfg", "_extract_params", "_LEGACY_UPDATE_URL_BASE", "_DEFAULT_UPDATE_REPO"}
    for node in main.body:
        names = {getattr(node, "name", None)} | {getattr(t, "id", None) for t in getattr(node, "targets", [])}
        if names & want or (isinstance(node, ast.Assign) and any(str(n).endswith("_RE") for n in names)):
            try: exec(compile(ast.Module([node], []), "main.py", "exec"), ns)
            except NameError: pass
    for cfg, repo in (("[ace]\nlanguage: en\n", PRO), ("[ace]\nupdate_repo:\n", PRO),
                      ("[ace]\nupdate_repo: decay71/multiACE\n", ORIGINAL), ("[ace]\nupdate_repo: some/fork\n", "some/fork")):
        write("/tmp/ace.cfg", cfg)
        got = ns["_read_update_cfg"]()["MULTIACE_UPDATE_REPO"]
        check(got == repo, "%r gives %s (is %s)" % (cfg, repo, got))
    ace = read(SRC + "/multiace/klipper/extras/ace.py")
    check("DEFAULT_UPDATE_REPO = '%s'" % PRO in ace and "config.get('update_repo', '')" in ace, "ace.py")
    check(":-%s}" % PRO in read(SRC + "/multiace/tools/multiace_update.sh"), "multiace_update.sh")
    check(re.search(r'^MULTIACE_VERSION = "%s"' % re.escape(VERSION), ace, re.M), "one version everywhere")
    check(re.search(r'^MULTIACE_VERSION\s*=\s*["\']([^"\']+)["\']', ace[:4096], re.M), "the page finds the version")

if __name__ == "__main__":
    if sys.argv[1:] == ["--list"]:
        print(" ".join(CASES)); sys.exit()
    bb = os.environ.get("MULTIACE_TEST_BUSYBOX") or shutil.which("busybox") or "/opt/bb/busybox"
    if os.path.exists(bb) and os.environ.get("MULTIACE_TEST_BUSYBOX") != "off":
        os.makedirs("/bbox")
        for a in subprocess.run([bb, "--list"], capture_output=True, text=True).stdout.split():
            # The init daemons of the image and the fakes stay in charge.
            if a not in ("reboot", "nginx", "bash", "init", "linuxrc"):
                os.symlink(bb, "/bbox/" + a)
    t = time.time()
    CASES[sys.argv[1]]()
    print("%s: %.0f s" % (sys.argv[1], time.time() - t))
