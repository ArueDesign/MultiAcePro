#!/bin/sh
# Builds the release files: multiace-pro-v<VERSION>.tar.gz and its .sha256.
#   scripts/build-release.sh [OUTPUT-FOLDER]     (default: dist)
# The names are the ones install.sh and multiace_update.sh look for. File
# order, times, owners and modes are fixed, so the same source gives the same
# archive again (with the same Python and zlib version).
#
# The touchscreen program is compiled (see screen/README.md) and is not in the
# repository. Its file comes from MULTIACE_SCREEN_PACKAGE, or from
# dist/screen-<version>.tar.gz, and must have the checksum that is written in
# multiace/screen/PACKAGE. MULTIACE_SCREEN_PACKAGE=none builds without it.
set -eu

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
OUT="${1:-$ROOT/dist}"
mkdir -p "$OUT"
OUT="$(CDPATH='' cd -- "$OUT" && pwd)"

python3 -I - "$ROOT" "$OUT" <<'PY'
import gzip, hashlib, io, os, re, sys, tarfile

root, out = sys.argv[1], sys.argv[2]
src = os.path.join(root, "multiace")

def read(path):
    with open(path, "rb") as f:
        return f.read()

version = read(os.path.join(src, "VERSION")).decode().strip()
if not re.fullmatch(r"\d+(\.\d+)*[a-z]?(-pre\d*)?", version):
    sys.exit("multiace/VERSION is not a version number: %r" % version)
ace = read(os.path.join(src, "klipper", "extras", "ace.py")).decode()
m = re.search(r'^MULTIACE_VERSION = "([^"]+)"', ace, re.M)
if not m or m.group(1) != version:
    sys.exit("MULTIACE_VERSION in ace.py (%s) and multiace/VERSION (%s) differ"
             % (m and m.group(1), version))

skip_dirs = {"__pycache__", ".git"}
files = {}
for base, dirs, names in os.walk(src):
    dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
    for n in names:
        if n == ".DS_Store" or n.endswith((".pyc", ".pyo", ".orig", ".rej")):
            continue
        path = os.path.join(base, n)
        if os.path.islink(path):
            sys.exit("links are not packed: " + path)
        # Firmware of other makers is never distributed.
        if n.lower().endswith((".bin", ".swu")):
            sys.exit("firmware file in the source tree: " + path)
        files["multiace/" + os.path.relpath(path, src).replace(os.sep, "/")] = read(path)
# The compiled touchscreen program, only the exact file that PACKAGE names.
pack = os.path.join(src, "screen", "PACKAGE")
where = os.environ.get("MULTIACE_SCREEN_PACKAGE", "")
if where == "none" or not os.path.isfile(pack):
    for n in [n for n in files if n.startswith("multiace/screen/")]:
        del files[n]
    print("NOTE: built without the touchscreen program")
else:
    want = dict(l.split(None, 1) for l in read(pack).decode().splitlines() if l.strip())
    where = where or os.path.join(root, "dist", "screen-%s.tar.gz" % want["version"].strip())
    if not os.path.isfile(where):
        sys.exit("the touchscreen program is missing: %s\nGet it with:\n  gh release download screen-v%s -p 'screen-*.tar.gz' -D dist"
                 % (where, want["version"].strip()))
    data = read(where)
    if hashlib.sha256(data).hexdigest() != want["sha256"].strip():
        sys.exit("the touchscreen program does not have the checksum in multiace/screen/PACKAGE: " + where)
    files["multiace/screen/screen.tar.gz"] = data
# Licence notices of the parts travel with the program.
for n in ("NOTICE.md", "CREDITS.md"):
    if os.path.isfile(os.path.join(root, n)):
        files["multiace/" + n] = read(os.path.join(root, n))

raw = io.BytesIO()
with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as tar:
    dirs = set()
    for name in files:
        parts = name.split("/")[:-1]
        dirs.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    for name in sorted(dirs | set(files)):
        info = tarfile.TarInfo(name)
        info.mtime = 1767225600   # 2026-01-01, fixed
        if name in dirs:
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            tar.addfile(info)
        else:
            data = files[name]
            info.size = len(data)
            info.mode = 0o755 if data.startswith(b"#!") else 0o644
            tar.addfile(info, io.BytesIO(data))
packed = io.BytesIO()
with gzip.GzipFile(filename="", fileobj=packed, mode="wb", compresslevel=9, mtime=0) as z:
    z.write(raw.getvalue())
data = packed.getvalue()
name = "multiace-pro-v%s.tar.gz" % version
with open(os.path.join(out, name), "wb") as f:
    f.write(data)
digest = hashlib.sha256(data).hexdigest()
with open(os.path.join(out, name + ".sha256"), "w") as f:
    f.write("%s  %s\n" % (digest, name))
print("%s  %d files, %d bytes" % (name, len(files), len(data)))
print("sha256 " + digest)
PY
