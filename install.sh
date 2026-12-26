#!/bin/sh
# MultiAce Pro installer for the Snapmaker U1.
# https://github.com/ArueDesign/MultiAcePro (GPL-3.0)
#
# In a root SSH session on the printer:
#   curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh
# The same line installs, updates and repairs. Options go after "sh -s --":
#   curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --check
#
# Everything below is a function definition or a plain setting. The very last
# line starts the work, so a download that was cut short runs nothing.

set -u

PRO_REPO="ArueDesign/MultiAcePro"
ORIGINAL_REPO="decay71/multiACE"
BASED_ON="2.01.1"        # the multiACE version that MultiAce Pro is based on
SCRIPT_URL="https://raw.githubusercontent.com/$PRO_REPO/main/install.sh"
SUPPORT_URL="https://aruedesign.ca/donate/?for=multiace-pro"
AUTHOR_URL="https://ko-fi.com/K3K610R4F9"

# Snapmaker firmware this release was made for: from FW_MIN up to, not
# including, FW_BELOW. Support for 2.2 comes from multiACE 2.01.1; it was not
# tested by us.
FW_MIN="1.4"
FW_BELOW="2.3"

# The MULTIACE_* variables on the right exist for the tests in tests/install.
API_URL="${MULTIACE_API_URL:-https://api.github.com}"
MOONRAKER="${MULTIACE_MOONRAKER_URL:-http://127.0.0.1:7125}"
PAGE="${MULTIACE_PAGE_URL:-http://127.0.0.1:7126}"
MOUNTS="${MULTIACE_PROC_MOUNTS:-/proc/mounts}"
NEED_MB="${MULTIACE_NEED_MB:-80}"
WAIT_KLIPPER="${MULTIACE_WAIT_KLIPPER:-150}"
WAIT_PAGE="${MULTIACE_WAIT_PAGE:-60}"
BUSY_PAUSE="${MULTIACE_BUSY_PAUSE:-3}"
BOOT_ID="${MULTIACE_BOOT_ID:-/proc/sys/kernel/random/boot_id}"

LAVA="/home/lava"
KLIPPY="$LAVA/klipper/klippy"
EXTRAS="$KLIPPY/extras"
KINEMATICS="$KLIPPY/kinematics"
CONFIG="$LAVA/printer_data/config"
EXTENDED="$CONFIG/extended"
STATE_DIR="$EXTENDED/multiace"
WEB="$LAVA/multiace_web"
WEB_INIT="/etc/init.d/S98multiace-web"
INSTALL_LOG="$LAVA/printer_data/logs/multiace_install.log"
LOCK="/tmp/multiace-pro-install.lock"
RESTART_DUE="/tmp/multiace-restart-needed"
# The touchscreen's own program: a copy stays here, for removing it later.
SCREEN_KEPT="/oem/apps/multiace-screen.sh"
SCREEN_PROG="/oem/apps/helixscreen/latest/bin/stockshim.so"
SCREEN_BEFORE="/oem/apps/before-mp"

OPT_VERSION=""
OPT_CHECK=0
OPT_YES=0
OPT_REBOOT=1
OPT_ACEFW=0
ACEFW_YES=0
OPT_ALL=0
OPT_UNINSTALL=0
OPT_ORIGINAL=0
OPT_SCREEN=""
SCREEN_ASKED=0
_units=""

WORK=""
HAVE_LOCK=0
BACKUP=""
STOPPED_OK=0
FAILED_OK=0
ACEFW_RAN=0

say() { printf '%s\n' "$*"; }
warn() { printf 'Note: %s\n' "$*"; }
fail() {
    # fail CODE LINE...
    _code="$1"; shift
    printf '\n' >&2
    for _l in "$@"; do printf '%s\n' "$_l" >&2; done
    exit "$_code"
}

usage() {
    cat <<EOF
MultiAce Pro installer for the Snapmaker U1

Install, update or repair everything (root SSH session on the printer):
  curl -fsSL $SCRIPT_URL | sh
It asks once, then installs the program, the page, the touchscreen pages and
the open firmware of the ACE 2 Pro units.

With options:
  curl -fsSL $SCRIPT_URL | sh -s -- OPTION...

Options:
  --version TAG    install this release instead of the latest, e.g. v1.1
  --check          show what is installed and what would happen, change nothing
  --all            install everything without asking, also without a terminal
  --yes            answer yes to every question (needed without a terminal);
                   the ACE firmware is written only with --all or --ace-firmware
  --no-reboot      do not restart the printer at the end
  --screen         install our touchscreen pages without asking
  --no-screen      keep Snapmaker's own touchscreen; if our pages are installed,
                   only take them off
  --ace-firmware   afterwards, update the firmware of the ACE 2 Pro units
  --original       go back to the original multiACE by decay71, keep the settings
  --uninstall      remove multiACE and restore the printer's own files
  --help           this text

Exit codes: 0 done, 1 error, 2 managed by the printer's firmware,
3 the printer is busy or its state is unknown, 4 a question needs an answer.
EOF
}

cleanup() {
    [ -n "$WORK" ] && rm -rf "$WORK"
    [ "$HAVE_LOCK" = 1 ] && rm -rf "$LOCK"
    HAVE_LOCK=0
    WORK=""
}

have() { command -v "$1" >/dev/null 2>&1; }

has_terminal() { (exec 3<>/dev/tty) 2>/dev/null; }

# confirm QUESTION: yes with --yes, otherwise asks on the terminal. The
# script itself may arrive on standard input, so the answer is read from
# /dev/tty.
confirm() {
    [ "$OPT_YES" = 1 ] && return 0
    if ! has_terminal; then
        fail 4 "$1" \
            "There is no terminal to answer on. Nothing was changed." \
            "Run the same command again with --yes to agree:" \
            "  curl -fsSL $SCRIPT_URL | sh -s -- $(options_text)--yes"
    fi
    printf '\n%s [y/N] ' "$1" >/dev/tty
    _answer=""
    read -r _answer </dev/tty || _answer=""
    case "$_answer" in
        y|Y|yes|YES|Yes) return 0 ;;
    esac
    fail 4 "Stopped. Nothing was changed."
}

options_text() {
    _o=""
    [ -n "$OPT_VERSION" ] && _o="$_o--version $OPT_VERSION "
    [ "$OPT_ORIGINAL" = 1 ] && _o="$_o--original "
    [ "$OPT_UNINSTALL" = 1 ] && _o="$_o--uninstall "
    [ "$OPT_ACEFW" = 1 ] && _o="$_o--ace-firmware "
    [ "$OPT_REBOOT" = 0 ] && _o="$_o--no-reboot "
    [ "$OPT_SCREEN" = yes ] && _o="$_o--screen "
    [ "$OPT_SCREEN" = no ] && _o="$_o--no-screen "
    printf '%s' "$_o"
}

# fetch URL FILE SECONDS
fetch() {
    if have curl; then
        curl -fsSL --connect-timeout 15 --max-time "$3" -o "$2" "$1" 2>"$WORK/fetch.err"
        return $?
    fi
    if have wget && wget -q -T "$3" -O "$2" "$1" 2>"$WORK/fetch.err"; then
        return 0
    fi
    python3 -I - "$1" "$2" "$3" 2>"$WORK/fetch.err" <<'PY'
import shutil, sys, urllib.request
req = urllib.request.Request(sys.argv[1], headers={"User-Agent": "multiace-pro-install"})
with urllib.request.urlopen(req, timeout=float(sys.argv[3])) as r, open(sys.argv[2], "wb") as f:
    shutil.copyfileobj(r, f)
PY
}

# All JSON reading and version comparing, Python standard library only.
helper() {
    python3 -I - "$@" <<'PY'
import json, re, sys

def load(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None

def version(text):
    """(numbers, letter, final?, pre number) of 2.10.0, 1.30b or 2.01-pre2."""
    m = re.match(r"v?(\d+(?:\.\d+)*)([a-z]?)(?:-pre(\d*))?(?![0-9A-Za-z.])", text.strip())
    if not m:
        return None
    nums = [int(x) for x in m.group(1).split(".")]
    while nums and nums[-1] == 0:
        nums.pop()
    pre = m.group(3)
    return (nums, m.group(2), pre is None, int(pre or 0))

def compare(a, b):
    a, b = version(a), version(b)
    if a is None or b is None:
        return "unknown"
    return "same" if a == b else ("older" if a < b else "newer")

def firmware(text, low, below):
    m = re.match(r"\s*[vV]?(\d+)\.(\d+)", text)
    if not m:
        return "unknown"
    v = (int(m.group(1)), int(m.group(2)))
    if v < tuple(int(x) for x in low.split(".")):
        return "old"
    if v >= tuple(int(x) for x in below.split(".")):
        return "new"
    return "ok"

def product(sysinfo, path):
    d = load(sysinfo)
    info = {}
    try:
        info = d["result"]["system_info"]["product_info"] or {}
    except (TypeError, KeyError):
        pass
    if not info.get("machine_type"):
        info = load(path) or {}
    clean = lambda s: re.sub(r"[^\w .+-]", "", str(s or ""))[:40]
    return "%s|%s" % (clean(info.get("machine_type")), clean(info.get("firmware_version")))

def klippy(server):
    d = load(server)
    try:
        return str(d["result"]["klippy_state"])
    except (TypeError, KeyError):
        return "unknown"

def activity(objects):
    """'idle', 'busy REASON' or 'unknown REASON' from Klipper's own objects."""
    d = load(objects)
    try:
        st = d["result"]["status"]
        job = st["print_stats"]["state"]
        gcode = st["idle_timeout"]["state"]
    except (TypeError, KeyError):
        return "unknown The printer did not report its state."
    if job in ("printing", "paused"):
        return "busy The printer is %s." % job
    if job not in ("standby", "complete", "cancelled", "error"):
        return "unknown The printer reports the state '%s'." % re.sub(r"\W", "", str(job))[:30]
    if (st.get("virtual_sdcard") or {}).get("is_active"):
        return "busy A print file is active."
    if (st.get("pause_resume") or {}).get("is_paused"):
        return "busy A print is paused."
    ace = st.get("ace") or {}
    if ace.get("swap_in_progress"):
        return "busy A filament change is running."
    if ace.get("unload_all_active"):
        return "busy The toolheads are being unloaded."
    if any((ace.get("head_loading") or {}).values()):
        return "busy Filament is being loaded."
    if ace.get("locate_busy"):
        return "busy An ACE unit is moving filament."
    if (ace.get("tag_op") or {}).get("busy"):
        return "busy A spool tag is being read or written."
    if (ace.get("calibration") or {}).get("state", "idle") not in ("idle", "", "done", "error", "complete", "cancelled"):
        return "busy A filament path calibration is open."
    moving = ("feeding", "rollback", "rollback_assisting", "preloading",
              "identifying", "upgrading", "unwinding")
    for unit in ace.get("aces") or []:
        if unit.get("fw_hold"):
            return "busy The firmware of an ACE unit is being updated."
        # Drying is no filament action and does not show up here.
        for slot in unit.get("slots") or []:
            if slot.get("status") in moving or slot.get("slot_status") in moving:
                return "busy An ACE unit is moving filament."
        if unit.get("connected") and unit.get("status") == "busy":
            return "busy An ACE unit is working."
    if gcode == "Printing":
        return "busy The printer is carrying out a command."
    if gcode not in ("Idle", "Ready"):
        return "unknown The printer did not report its state."
    return "idle"

def flashing(*paths):
    """The ACE firmware states of the page: 'yes' while one is written,
    'failed' after an error, 'no' when every one rests, else 'unknown'."""
    states = []
    for p in paths:
        d = load(p)
        states.append(str(d.get("state")) if isinstance(d, dict) else "")
    if any(s in ("releasing", "flashing", "resuming", "preparing", "waiting") for s in states):
        return "yes"
    if "error" in states:
        return "failed"
    return "no" if all(s in ("idle", "done") for s in states) else "unknown"

def acefw_open(path):
    """'no' when the page knows the units and none waits for ACE2-Open."""
    d = load(path)
    units = d.get("units") if isinstance(d, dict) else None
    # An ACE Pro of the first generation is never updated from here.
    if units and all(u.get("kind") == "acepro" for u in units):
        return "no"
    units = [u for u in units or [] if u.get("kind") != "acepro"]
    # A unit that has not told its firmware or serial number yet may still do so.
    done = units and all(u.get("state") in ("current", "newer") or u.get("state") == "unsupported"
                         and "did not report" not in str(u.get("reason")) for u in units)
    return "no" if done else "yes"

def release(path):
    d = load(path)
    if not isinstance(d, dict):
        return "error"
    tag = str(d.get("tag_name") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", tag):
        return "error"
    urls = {}
    for a in d.get("assets") or []:
        u = str(a.get("browser_download_url") or "")
        if re.fullmatch(r"https?://[!-~]+", u):
            urls[u.rsplit("/", 1)[-1]] = u
    # The second name is the one of the original multiACE.
    for want in ("multiace-pro-%s.tar.gz" % tag, "multiace-%s.tar.gz" % tag):
        if want in urls:
            break
    return "%s\n%s\n%s" % (tag, urls.get(want, "-"), urls.get(want + ".sha256", "-"))

def lost_sections(old, new):
    """Config sections of the old ace.cfg that the new one does not have."""
    def names(p):
        with open(p, encoding="utf-8", errors="replace") as f:
            return [l.strip() for l in f if re.match(r"\[[^\]]+\]\s*$", l)]
    try:
        n = set(names(new))
        return " ".join(s for s in dict.fromkeys(names(old)) if s not in n)
    except OSError:
        return ""

def update_repo(path):
    section = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for l in f:
                m = re.match(r"\[([^\]]+)\]", l)
                if m:
                    section = m.group(1).strip()
                m = re.match(r"update_repo\s*[:=]\s*([^#\s]+)", l)
                if m and section == "ace":
                    return m.group(1)
    except OSError:
        pass
    return ""

def address():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))   # picks a route, sends nothing
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()

cmds = {f.__name__: f for f in (compare, firmware, product, klippy, activity, flashing, acefw_open,
                                release, lost_sections, update_repo, address)}
print(cmds[sys.argv[1]](*sys.argv[2:]))
PY
}

parse_options() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --version)
                [ $# -ge 2 ] || fail 1 "--version needs a release tag, for example --version v1.1"
                OPT_VERSION="$2"; shift ;;
            --version=*) OPT_VERSION="${1#--version=}" ;;
            --check) OPT_CHECK=1 ;;
            --yes|-y) OPT_YES=1 ;;
            --all) OPT_ALL=1; OPT_YES=1; OPT_ACEFW=1 ;;
            --no-reboot) OPT_REBOOT=0 ;;
            --screen) OPT_SCREEN=yes ;;
            --no-screen) OPT_SCREEN=no ;;
            --ace-firmware) OPT_ACEFW=1 ;;
            --original) OPT_ORIGINAL=1 ;;
            --uninstall) OPT_UNINSTALL=1 ;;
            --help|-h) usage; exit 0 ;;
            *) fail 1 "Unknown option: $1" "Run with --help for the list. Nothing was changed." ;;
        esac
        shift
    done
    case "$OPT_VERSION" in
        "") ;;
        *[!A-Za-z0-9._+-]*) fail 1 "Not a valid release tag: $OPT_VERSION" ;;
        [0-9]*) OPT_VERSION="v$OPT_VERSION" ;;
    esac
    if [ "$OPT_UNINSTALL" = 1 ] && [ "$((OPT_ORIGINAL + OPT_ACEFW))" -gt 0 ]; then
        fail 1 "--uninstall cannot be combined with --original or --ace-firmware."
    fi
    if [ "$OPT_SCREEN" = yes ] && [ "$((OPT_ORIGINAL + OPT_UNINSTALL))" -gt 0 ]; then
        fail 1 "--screen is a part of MultiAce Pro and cannot be combined with --original or --uninstall."
    fi
    if [ "$OPT_ORIGINAL" = 1 ] && [ "$OPT_ACEFW" = 1 ]; then
        fail 1 "--ace-firmware is a part of MultiAce Pro and cannot be combined with --original."
    fi
}

check_root() {
    [ "$(id -u)" = 0 ] || fail 1 \
        "This must run as root on the printer. Connect with: ssh root@PRINTER-IP" \
        "Nothing was changed."
}

check_tools() {
    for _t in python3 bash tar sha256sum awk sed df mktemp; do
        have "$_t" || fail 1 "The program '$_t' is missing on this machine. Is this the printer?" \
            "Nothing was changed."
    done
}

# Same rule as install_multiace.sh: a marker alone may be left over from an
# earlier firmware, it counts only while ace.py is mounted by the platform.
is_managed() {
    case "${MULTIACE_MANAGED:-0}" in 1|true) return 0 ;; esac
    [ -e "${MULTIACE_MANAGED_MARKER:-$STATE_DIR/.multiace-managed}" ] || return 1
    [ -n "${MULTIACE_MANAGED_MARKER:-}" ] && return 0
    awk -v p="$EXTRAS/ace.py" '$2 == p { f = 1 } END { exit f ? 0 : 1 }' "$MOUNTS" 2>/dev/null
}

check_managed() {
    is_managed || return 0
    fail 2 "multiACE on this printer belongs to the paxx Extended Firmware, which installs and updates it itself." \
        "Two installers for the same files would break both, so this one stops here." \
        "To use MultiAce Pro: switch multiACE off in the settings page of the Extended Firmware" \
        "(http://PRINTER-IP/firmware-config/), restart the printer, then run this command again." \
        "Nothing was changed."
}

read_product() {
    MODEL=""; FIRMWARE=""
    fetch "$MOONRAKER/machine/system_info" "$WORK/system.json" 10 || : >"$WORK/system.json"
    _p="$(helper product "$WORK/system.json" "$CONFIG/snapmaker/product_info.json")"
    MODEL="${_p%%|*}"
    FIRMWARE="${_p#*|}"
}

check_printer() {
    for _d in "$EXTRAS" "$KINEMATICS" "$CONFIG"; do
        [ -d "$_d" ] || fail 1 "This is not a Snapmaker U1: the folder $_d does not exist." "Nothing was changed."
    done
    read_product
    case "$MODEL" in
        *U1*) ;;
        "")
            # The model is not reported: accept only the U1's own layout.
            if [ ! -d /oem ] || [ ! -f "$EXTRAS/filament_feed.py" ]; then
                fail 1 "This does not look like a Snapmaker U1. Nothing was changed."
            fi
            MODEL="Snapmaker U1" ;;
        *) fail 1 "This printer is a $MODEL. MultiAce Pro is for the Snapmaker U1. Nothing was changed." ;;
    esac
    FW_STATE="$(helper firmware "$FIRMWARE" "$FW_MIN" "$FW_BELOW")"
    say "Printer:   $MODEL, firmware ${FIRMWARE:-unknown}"
    case "$FW_STATE:${FIRMWARE#[Vv]}" in
        ok:2.2|ok:2.2.*) say "           Support for firmware 2.2 comes from multiACE 2.01.1. It was not tested by us." ;;
    esac
}

check_firmware() {
    case "$FW_STATE" in
        ok) ;;
        old) fail 1 "Firmware $FIRMWARE is too old. Update the printer to firmware $FW_MIN or later first." \
                "Nothing was changed." ;;
        new)
            if [ "$OPT_ORIGINAL" = 1 ]; then
                warn "check the notes of the original release for firmware $FIRMWARE."
            else
                fail 1 "Firmware $FIRMWARE is newer than this release supports (up to, not including, $FW_BELOW)." \
                    "Installing anyway could stop the printer from starting. Look for a newer MultiAce Pro release:" \
                    "  https://github.com/$PRO_REPO/releases" \
                    "Nothing was changed."
            fi ;;
        *) confirm "The firmware version of this printer could not be read. This release is for $FW_MIN up to, not including, $FW_BELOW. Go on?" ;;
    esac
}

free_mb() { df -Pk "$1" 2>/dev/null | awk 'NR == 2 { print int($4 / 1024) }'; }

check_space() {
    for _d in "$LAVA" "$KEEP_PARENT"; do
        _f="$(free_mb "$_d")"
        case "$_f" in ''|*[!0-9]*) fail 1 "The free space of $_d could not be read. Nothing was changed." ;; esac
        [ "$_f" -ge "$NEED_MB" ] || fail 1 \
            "Not enough free space at $_d: $_f MB, needed: $NEED_MB MB." \
            "Delete old print files or videos on the printer, then try again. Nothing was changed."
    done
}

klipper_process() {
    for _c in /proc/[0-9]*/cmdline; do
        tr '\0' ' ' <"$_c" 2>/dev/null | grep -q 'klippy\.py' && return 0
    done
    return 1
}

# Asks the page, which writes the ACE firmware, and sets FLASH: yes, failed,
# no or unknown. A page that does not answer is not writing anything that a
# repair could cut, but after a firmware run "unknown" counts as "not sure".
read_flash() {
    if fetch "$PAGE/api/acefw/status" "$WORK/fw1.json" 5; then :; else : >"$WORK/fw1.json"; fi
    if fetch "$PAGE/api/acefw/auto/status" "$WORK/fw2.json" 5; then :; else : >"$WORK/fw2.json"; fi
    FLASH="$(helper flashing "$WORK/fw1.json" "$WORK/fw2.json")"
}

# read_state [TRIES]: sets STATE (idle, stopped, busy, unknown), STATE_TEXT
# and FLASH.
read_state() {
    # First of all, and whatever Klipper does: the page writes the ACE
    # firmware, not Klipper, so it goes on when Klipper has stopped.
    read_flash
    if [ "$FLASH" = yes ]; then
        STATE="busy"; STATE_TEXT="The firmware of an ACE unit is being updated."
        return 0
    fi
    STATE="unknown"
    STATE_TEXT="Moonraker, the printer's local service, does not answer, so it is unknown whether a print is running. Restart the printer and try again."
    fetch "$MOONRAKER/server/info" "$WORK/server.json" 10 || return 0
    case "$(helper klippy "$WORK/server.json")" in
        ready) ;;
        error|shutdown)
            # Klipper has stopped itself; no print can be running.
            STATE="idle"; STATE_TEXT="Klipper reports an error"
            return 0 ;;
        disconnected)
            if klipper_process; then
                STATE_TEXT="Klipper is starting or does not answer. Try again in a minute, or restart the printer."
            else
                STATE="stopped"; STATE_TEXT="Klipper is not running, so no print can be running."
            fi
            return 0 ;;
        *)  STATE_TEXT="Klipper is starting. Try again in a minute."; return 0 ;;
    esac
    # Short commands from the page or the screen come and go: look several times.
    _try=1
    while :; do
        if ! fetch "$MOONRAKER/printer/objects/query?print_stats&idle_timeout&virtual_sdcard&pause_resume&ace" \
                "$WORK/objects.json" 15; then
            STATE="unknown"; STATE_TEXT="The printer did not report its state."
            return 0
        fi
        _a="$(helper activity "$WORK/objects.json")"
        STATE="${_a%% *}"; STATE_TEXT="${_a#* }"
        [ "$STATE" = busy ] || return 0
        case "$STATE_TEXT" in
            *"printing."|*"paused."|*"active."|*"updated.") return 0 ;;
        esac
        [ "$_try" -lt "${1:-3}" ] || return 0
        _try=$((_try + 1))
        sleep "$BUSY_PAUSE"
    done
}

# Once files are replaced nothing may ask or stop with "nothing was changed"
# any more. This looks again right before Klipper or the printer is
# restarted. Only a certain "busy" holds it back: a repair must also be
# finished when Klipper does not run.
may_restart() {
    read_state 10
    if [ "$STATE" = unknown ]; then sleep "$BUSY_PAUSE"; read_state 10; fi
    [ "$STATE" != busy ] || return 1
    # An error that is not the one the user has already agreed to is new.
    if [ "$FLASH" = failed ] && [ "$FAILED_OK" = 0 ]; then
        STATE_TEXT="An ACE firmware update ended with an error. Repair that unit in the page first."
        return 1
    fi
}

require_idle() {
    read_state
    case "$STATE" in
        idle|stopped)
            if [ "$FLASH" = failed ] && [ "$FAILED_OK" = 0 ]; then
                [ "$OPT_ALL" = 0 ] || fail 3 "The last ACE firmware update ended with an error, and a unit may be only partly written." \
                    "Leave the units powered and repair it first in the page (docs/ACE-FIRMWARE.md). Nothing was changed."
                confirm "The last ACE firmware update ended with an error. If a unit was only partly written, repair it first in the page (docs/ACE-FIRMWARE.md): this command restarts Klipper and the page. Go on?"
                FAILED_OK=1
            fi ;;
    esac
    case "$STATE" in
        idle) return 0 ;;
        stopped)
            [ "$STOPPED_OK" = 1 ] && return 0
            confirm "Klipper is not running on this printer (this can be the result of a broken installation). Go on?"
            STOPPED_OK=1 ;;
        busy) fail 3 "$STATE_TEXT" "Run this again when the printer is idle. Nothing was changed." ;;
        *) fail 3 "$STATE_TEXT" "Nothing was changed." ;;
    esac
}

read_installed() {
    INSTALLED=""; EDITION="none"
    if [ -f "$EXTRAS/ace.py" ]; then
        INSTALLED="$(sed -n "s/^MULTIACE_VERSION *= *[\"']\([^\"']*\)[\"'].*/\1/p" "$EXTRAS/ace.py" | head -n 1)"
        if grep -q "$PRO_REPO" "$EXTRAS/ace.py" 2>/dev/null; then EDITION="pro"; else EDITION="original"; fi
    fi
    case "$EDITION" in
        pro) say "Installed: MultiAce Pro ${INSTALLED:-(version unknown)}" ;;
        original) say "Installed: multiACE ${INSTALLED:-(version unknown)} by decay71" ;;
        *)
            if [ -f "$EXTENDED/ace.cfg" ]; then
                say "Installed: no multiACE program, settings of an earlier installation are present"
            else
                say "Installed: no multiACE"
            fi ;;
    esac
}

find_release() {
    if [ "$OPT_ORIGINAL" = 1 ]; then REPO="$ORIGINAL_REPO"; PRODUCT="multiACE"; else REPO="$PRO_REPO"; PRODUCT="MultiAce Pro"; fi
    if [ -n "$OPT_VERSION" ]; then _u="$API_URL/repos/$REPO/releases/tags/$OPT_VERSION"; else _u="$API_URL/repos/$REPO/releases/latest"; fi
    if ! fetch "$_u" "$WORK/release.json" 40; then
        # curl, wget and python all name the HTTP status in their message.
        if grep -qE '([Ee]rror:?|HTTP/[0-9.]+) (403|429)' "$WORK/fetch.err" 2>/dev/null; then
            fail 1 "The release ${OPT_VERSION:-list} of $REPO could not be read from GitHub." \
                "GitHub allows only a limited number of requests per hour from one internet address." \
                "Try again in an hour. Nothing was changed."
        elif grep -qE '([Ee]rror:?|HTTP/[0-9.]+) 404' "$WORK/fetch.err" 2>/dev/null; then
            if [ -n "$OPT_VERSION" ]; then
                fail 1 "The release $OPT_VERSION of $REPO could not be read from GitHub." \
                    "GitHub knows no release with this name. Nothing was changed."
            fi
            fail 1 "The release list of $REPO could not be read from GitHub." \
                "There is no final release yet. Choose one with --version TAG. Nothing was changed."
        fi
        fail 1 "The release ${OPT_VERSION:-list} of $REPO could not be read from GitHub." \
            "$(head -n 2 "$WORK/fetch.err" 2>/dev/null)" \
            "Check the printer's internet connection${OPT_VERSION:+ and the version name}, then try again. Nothing was changed."
    fi
    _r="$(helper release "$WORK/release.json")"
    TAG="$(printf '%s\n' "$_r" | sed -n 1p)"
    TAR_URL="$(printf '%s\n' "$_r" | sed -n 2p)"
    SHA_URL="$(printf '%s\n' "$_r" | sed -n 3p)"
    [ "$TAG" != error ] || fail 1 "GitHub's answer for $REPO could not be read. Nothing was changed."
    if [ "$TAR_URL" = - ] || [ "$SHA_URL" = - ]; then
        _n=multiace-pro; [ "$OPT_ORIGINAL" != 1 ] || _n=multiace
        fail 1 "Release $TAG has no file $_n-$TAG.tar.gz with a checksum. Nothing was changed."
    fi
    say "Release:   $PRODUCT ${TAG#v}"
    # Before 2.01, multiACE does not support firmware 2.2.
    if [ "$OPT_ORIGINAL" = 1 ] && [ "$(helper firmware "$FIRMWARE" "$FW_MIN" 2.2)" = new ] \
        && [ "$(helper compare "$TAG" 2.01)" = older ]; then
        fail 1 "multiACE ${TAG#v} does not support the printer's firmware $FIRMWARE. Nothing was changed." \
            "Choose a newer release with --original --version v2.01.1."
    fi
}

# The first releases of MultiAce Pro were numbered 2.10.0 to 2.12.0. They are
# older than 1.1.
own_number() {
    case "$1" in
        2.10.0|2.11.0|2.12.0) echo "0.${1#2.}" ;;
        *) echo "$1" ;;
    esac
}

# Sets ACTION and, when the user must agree first, QUESTION.
plan() {
    QUESTION=""
    _new="${TAG#v}"
    if [ "$OPT_ORIGINAL" = 1 ]; then
        ACTION="switch to the original multiACE $_new"
        QUESTION="Replace the installed version (${INSTALLED:-none}) with the original multiACE $_new by decay71? The settings are kept."
        return 0
    fi
    if [ "$EDITION" = none ]; then ACTION="install $_new"; return 0; fi
    if [ "$EDITION" = original ]; then
        # The two have separate version numbers: compare with multiACE itself.
        _c="$(helper compare "${INSTALLED:-?}" "$BASED_ON")"
        ACTION="switch from multiACE ${INSTALLED:-?} to MultiAce Pro $_new"
        case "$_c" in
            newer) QUESTION="Your multiACE $INSTALLED is newer than the multiACE this release is based on. Changes that came after it are missing in MultiAce Pro $_new. Go on?" ;;
            unknown) QUESTION="The installed multiACE version could not be read. Replace it with MultiAce Pro $_new?" ;;
        esac
        return 0
    fi
    _c="$(helper compare "$(own_number "${INSTALLED:-?}")" "$(own_number "$_new")")"
    case "$_c" in
        same) ACTION="repair $_new" ;;
        older) ACTION="update from $INSTALLED to $_new" ;;
        newer)
            ACTION="go back from $INSTALLED to $_new"
            QUESTION="Version $INSTALLED is installed. Release $_new is OLDER. Go back to it?" ;;
        *)
            ACTION="replace the installed version with $_new"
            QUESTION="The installed version could not be read. Replace it with $_new?" ;;
    esac
}

download() {
    say "Downloading ${TAR_URL##*/}"
    if ! fetch "$TAR_URL" "$WORK/release.tar.gz" 600; then
        fail 1 "The download failed. $(head -n 1 "$WORK/fetch.err" 2>/dev/null)" "Nothing was changed."
    fi
    fetch "$SHA_URL" "$WORK/release.sha256" 60 || fail 1 "The checksum could not be downloaded. Nothing was changed."
    _want="$(awk 'NR == 1 { print $1 }' "$WORK/release.sha256")"
    _got="$(sha256sum "$WORK/release.tar.gz" | awk '{ print $1 }')"
    if [ "${#_want}" != 64 ] || [ "$_want" != "$_got" ]; then
        fail 1 "The checksum of the download is wrong. The file is damaged or was changed on the way." \
            "  expected: $_want" "  received: $_got" "Nothing was changed."
    fi
    say "Checksum is correct"
    if ! tar -tzf "$WORK/release.tar.gz" >"$WORK/list" 2>/dev/null || grep -qE '^/|(^|/)\.\.(/|$)' "$WORK/list"; then
        fail 1 "The downloaded archive cannot be used. Nothing was changed."
    fi
    mkdir "$WORK/new" && tar -xzf "$WORK/release.tar.gz" -C "$WORK/new" || fail 1 \
        "The downloaded archive could not be unpacked. Nothing was changed."
    SRC="$WORK/new/multiace"
    _v="$(head -n 1 "$SRC/VERSION" 2>/dev/null | tr -d '\r')"
    if [ ! -f "$SRC/install_multiace.sh" ] || [ "v${_v#v}" != "v${TAG#v}" ]; then
        fail 1 "The archive does not contain version ${TAG#v}. Nothing was changed."
    fi
}

# A restart of the printer that is due but may be held back, for the next
# run. The file holds the boot id of the running system, which is new after
# every start: a file that outlives a restart no longer counts.
need_restart() {
    rm -f "$RESTART_DUE"
    # -C: never through a link that somebody else put there.
    (umask 022; set -C; cat "$BOOT_ID" >"$RESTART_DUE") 2>/dev/null
}

restart_due() {
    [ -f "$RESTART_DUE" ] && [ "$(cat "$RESTART_DUE")" = "$(cat "$BOOT_ID" 2>/dev/null)" ]
}

add_backup() { [ -e "$1" ] && printf '%s\n' "${1#/}" >>"$WORK/backup.list"; }

make_backup() {
    mkdir -p "$KEEP" && chmod 700 "$KEEP" || fail 1 "The backup folder $KEEP could not be created. Nothing was changed."
    # printer_data is a link on the U1. Real paths, so that unpacking at /
    # puts the files back through no link.
    _cfg="$(cd -P "$CONFIG" && pwd)"
    : >"$WORK/backup.list"
    add_backup "$_cfg/printer.cfg"
    add_backup "$_cfg/extended"
    add_backup "$_cfg/persistent/multiace_spools.json"
    for _f in "$EXTRAS"/ace*.py "$EXTRAS"/ace_tag_formats_data "$EXTRAS"/filament_feed*.py "$EXTRAS"/filament_switch_sensor*.py \
              "$KINEMATICS"/extruder*.py "$KLIPPY/mcu.py" "$KLIPPY/mcu.py.pre_multiace" \
              "$WEB" "$LAVA/multiace_update.sh" "$LAVA/multiace/tools/multiace_update.sh" \
              "$LAVA/bin/multiace_merge_cfg.py" /usr/local/bin/multiace_merge_cfg.py \
              /etc/init.d/S59multiace-prewarm "$WEB_INIT" /etc/udev/rules.d/99-multiace-rs485.rules \
              /etc/nginx/fluidd.d/multiace-web.conf /etc/nginx/sites-available/fluidd \
              /etc/sudoers.d/multiace-debug; do
        add_backup "$_f"
    done
    BACKUP="$KEEP/multiace-$(date '+%Y%m%d-%H%M%S').tar.gz"
    # shellcheck disable=SC2046  # one path per line, none contains a space
    if ! (umask 077; cd / && tar -czf "$BACKUP" $(cat "$WORK/backup.list")) 2>"$WORK/tar.err" \
       || ! tar -tzf "$BACKUP" >/dev/null 2>&1; then
        rm -f "$BACKUP"
        fail 1 "The backup could not be written: $(head -n 1 "$WORK/tar.err")" "Nothing was changed."
    fi
    say "Backup:    $BACKUP"
    # Keep the first one (the state before MultiAce Pro) and the newest five.
    ls -1 "$KEEP"/multiace-*.tar.gz 2>/dev/null | sort | awk '{ a[NR] = $0 } END { for (i = 2; i <= NR - 5; i++) print a[i] }' \
        | while IFS= read -r _old; do rm -f "$_old"; done
}

restore_backup() { tar -xzf "$BACKUP" -C / 2>>"$WORK/tar.err"; }

# A dropped SSH connection or Ctrl-C must not leave half of the files: from
# here on this script carries on, and what it starts runs in a session of its
# own. The signals are caught, not ignored: an ignored signal would be
# inherited by Klipper and the page server, which then could not be stopped.
begin_critical() { trap ':' HUP INT TERM PIPE; }

detached() {
    python3 -I -c '
import os, signal, sys
try:
    os.setsid()
except OSError:
    pass
for s in (signal.SIGPIPE, signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
    signal.signal(s, signal.SIG_DFL)
os.execvp(sys.argv[1], sys.argv[1:])' "$@" </dev/null
}

run_installer() {
    begin_critical
    say "Installing. This takes about a minute. Do not switch the printer off."
    DEBUG_BEFORE=0; [ -e /oem/.debug ] && DEBUG_BEFORE=1
    cp "$EXTENDED/ace.cfg" "$WORK/ace.cfg.before" 2>/dev/null
    if ! detached bash "$SRC/install_multiace.sh" --install-web >"$WORK/install.log" 2>&1; then
        tail -n 15 "$WORK/install.log" >&2
        say "The installation failed. Putting the previous files back."
        if [ "$DEBUG_BEFORE" = 0 ] && [ -e /oem/.debug ]; then need_restart; fi
        # After a failed first installation the backup alone would leave all
        # new files in place: the release's own uninstall program removes them.
        _clean=1
        if [ "$EDITION" = none ]; then
            detached bash "$SRC/uninstall_multiace.sh" --yes >"$WORK/uninstall.log" 2>&1 || _clean=0
        fi
        if restore_backup; then
            if [ "$EDITION" = none ]; then
                [ "$_clean" = 1 ] || fail 1 "The printer's own files are restored, but some new files could not be removed." \
                    "To remove them: curl -fsSL $SCRIPT_URL | sh -s -- --uninstall" "Details: $INSTALL_LOG"
                debug_left
                fail 1 "The previous state is restored: the printer's own files are back and the new ones are removed." "Details: $INSTALL_LOG"
            fi
            read_flash
            if [ "$FLASH" = yes ]; then
                warn "the page was not restarted, because the firmware of an ACE unit is being updated."
            elif [ -x "$WEB_INIT" ]; then
                detached "$WEB_INIT" restart >/dev/null 2>&1
            fi
            fail 1 "The previous state is restored: your version, settings and the printer's own files." "Details: $INSTALL_LOG"
        fi
        fail 1 "The previous files could not be restored completely. Do not print." \
            "Try: tar -xzf $BACKUP -C /" "Details: $INSTALL_LOG"
    fi
    # Upstream asks for a restart of the printer after a first installation,
    # and /oem/.debug, which keeps the files, takes effect at the next start.
    if [ "$EDITION" = none ] || [ "$DEBUG_BEFORE" = 0 ]; then need_restart; fi
    _now="$(sed -n "s/^MULTIACE_VERSION *= *[\"']\([^\"']*\)[\"'].*/\1/p" "$EXTRAS/ace.py" | head -n 1)"
    [ "$_now" = "${TAG#v}" ] || warn "the installed version reads '$_now', expected '${TAG#v}'."
    say "Installed: $PRODUCT $_now"
    grep -i 'WARN' "$WORK/install.log" | sed 's/^[^]]*\] */  /' | head -n 8
    if [ -f "$WORK/ace.cfg.before" ]; then
        say "Your settings were carried over (spools, slots, lengths, ACE names)."
        _lost="$(helper lost_sections "$WORK/ace.cfg.before" "$EXTENDED/ace.cfg")"
        [ -z "$_lost" ] || warn "these sections of your old ace.cfg are not in the new one: $_lost
      Copy them from the backup if you added them yourself."
    fi
    _r="$(helper update_repo "$EXTENDED/ace.cfg")"
    if [ -n "$_r" ] && [ "$_r" != "$REPO" ]; then
        warn "ace.cfg sets 'update_repo: $_r'. The update button in the page will use that source.
      Remove the line to get updates from $REPO."
    fi
}

restart_klipper() {
    for _i in /etc/init.d/S60klipper /etc/init.d/S55klipper /etc/init.d/S58klipper /etc/init.d/klipper /etc/init.d/S99klipper; do
        if [ -x "$_i" ]; then detached "$_i" restart >/dev/null 2>&1; return $?; fi
    done
    return 1
}

# Waits until Klipper is ready. KLIPPER_END: ready, error, shutdown, ...
wait_klipper() {
    _t=0; _bad=0; KLIPPER_END="unknown"
    sleep 2
    while [ "$_t" -lt "$WAIT_KLIPPER" ]; do
        if fetch "$MOONRAKER/server/info" "$WORK/server.json" 5; then
            KLIPPER_END="$(helper klippy "$WORK/server.json")"
        fi
        case "$KLIPPER_END" in
            ready) return 0 ;;
            error|shutdown) _bad=$((_bad + 1)); [ "$_bad" -ge 5 ] && return 1 ;;
            *) _bad=0 ;;
        esac
        sleep 2; _t=$((_t + 2))
    done
    return 1
}

wait_page() {
    _t=0
    while [ "$_t" -lt "$WAIT_PAGE" ]; do
        if fetch "$PAGE/api/health" "$WORK/health.json" 5 && grep -q '"status" *: *"ok"' "$WORK/health.json"; then return 0; fi
        sleep 2; _t=$((_t + 2))
    done
    return 1
}

undo_text() {
    say "To go back to the state before this run:"
    if [ "$EDITION" = none ]; then
        say "  curl -fsSL $SCRIPT_URL | sh -s -- --uninstall"
        say "The files and settings from before are also in the backup. To unpack it:"
        say "  tar -xzf $BACKUP -C / && reboot"
    else
        say "  tar -xzf $BACKUP -C / && reboot"
    fi
}

# The installer creates /oem/.debug when it is missing. Another change to the
# printer may need it as well, so it is never deleted here, only named.
debug_left() {
    [ -e /oem/.debug ] || return 0
    say "The file /oem/.debug is still there. It makes the printer keep changed system files after a restart."
    say "If nothing else on your printer needs it, remove it with: rm /oem/.debug && reboot"
}

debug_note() {
    [ "$DEBUG_BEFORE" = 0 ] || return 0
    warn "/oem/.debug was created so that the files stay after a restart.
      After the next start the printer may ask for the Wi-Fi password on its screen."
}

page_address() {
    _ip=""
    # Third field of SSH_CONNECTION: the address the user connected to.
    # shellcheck disable=SC2086
    [ -n "${SSH_CONNECTION:-}" ] && _ip="$(set -- $SSH_CONNECTION; printf '%s' "${3:-}")"
    case "$_ip" in *[!0-9.]*|"") _ip="$(helper address)" ;; esac
    # The original multiACE has its page under /multiace/ only.
    _page=multiace
    grep -qs 'location /multiacepro/' /etc/nginx/fluidd.d/multiace-web.conf /etc/nginx/sites-available/fluidd && _page=multiacepro
    printf 'http://%s/%s/' "${_ip:-PRINTER-IP}" "$_page"
}

# reboot_printer [TEXT]
reboot_printer() {
    say ""
    say "The printer restarts now.${1:+ $1}"
    cleanup
    # In a session of its own before this script ends, so that the end of the
    # SSH session cannot stop it.
    python3 -I -c '
import os, sys
r, w = os.pipe()
if os.fork() == 0:
    os.setsid()
    os.close(w)
    os.execvp("sh", ["sh", "-c", "sleep 3; sync; reboot"])
os.close(w)
os.read(r, 1)' >/dev/null 2>&1 </dev/null || reboot
}

# One question for everything, before anything is changed. Without a terminal
# and with --yes, --screen, --no-screen or --ace-firmware nothing is asked here.
ask_all() {
    [ "$OPT_YES$OPT_ORIGINAL$OPT_ACEFW$OPT_SCREEN" = 000 ] || return 0
    screen_state "$SCREEN_KEPT"
    fetch "$PAGE/api/acefw/auto" "$WORK/units.json" 15 || : >"$WORK/units.json"
    _units="$(helper acefw_open "$WORK/units.json")"
    if [ "$SCREEN_STATE" != none ] && [ "$_units" = no ]; then return 0; fi
    if ! has_terminal; then
        say "Not asked: the touchscreen pages and the ACE firmware. --all installs everything without a question"
        return 0
    fi
    {
        printf '\nThis run can install everything:\n\n'
        printf '  - MultiAce Pro and its page\n'
        [ "$SCREEN_STATE" != none ] || printf '%s\n' \
            "  - Our Home and Filament pages on the printer's touchscreen, if they fit its" \
            "    firmware. The other pages stay Snapmaker's, and --no-screen undoes it."
        [ "$_units" = no ] || printf '%s\n' \
            "  - ACE2-Open on every connected ACE 2 Pro, so that it reads the tags of Bambu Lab" \
            "    and other brands. This is community firmware by Simon-CR, not from Anycubic." \
            "    It may end the warranty, and in rare cases a unit can stay unusable for good."
        printf '\nUnload all toolheads first. Do not cut the power of the printer or of an ACE until it is done.\n'
        printf 'y = everything, c = choose, n = stop [y/c/n] '
    } >/dev/tty
    _answer=""
    read -r _answer </dev/tty || _answer=""
    case "$_answer" in
        # Only what was named above.
        y|Y|yes|YES|Yes)
            [ "$SCREEN_STATE" != none ] || OPT_SCREEN=yes
            [ "$_units" = no ] || { OPT_ACEFW=1; ACEFW_YES=1; } ;;
        c|C|choose)
            [ "$_units" = no ] || if ask "Install ACE2-Open on the ACE 2 Pro units?"; then OPT_ACEFW=1; ACEFW_YES=1; fi
            [ "$SCREEN_STATE" != none ] || if ask "Install our Home and Filament pages on the touchscreen?"; then OPT_SCREEN=yes; else SCREEN_ASKED=1; fi ;;
        *) fail 4 "Stopped. Nothing was changed." ;;
    esac
}

# ask QUESTION: a part of the installation; no is an answer, not a stop.
ask() {
    printf '%s [y/N] ' "$1" >/dev/tty
    _answer=""
    read -r _answer </dev/tty || _answer=""
    case "$_answer" in y|Y|yes|YES|Yes) return 0 ;; esac
    return 1
}

run_ace_firmware() {
    _tool=""
    for _p in "$WEB/tools/ace_firmware.py" "$WEB/backend/ace_firmware.py" "$LAVA/multiace/tools/ace_firmware.py"; do
        [ -f "$_p" ] && { _tool="$_p"; break; }
    done
    if [ -z "$_tool" ]; then warn "this release has no ACE firmware tool."; return 1; fi
    say ""
    say "ACE firmware"
    # From here on only two ends of the tool mean that no unit is being
    # written or half written: exit code 0, and 3, which it gives only to this
    # script and only when it ended before an update was started.
    if [ "$OPT_YES" = 1 ] || [ "$ACEFW_YES" = 1 ]; then
        ACEFW_RAN=1
        MULTIACE_INSTALLER=1 python3 "$_tool" --update --yes </dev/null
    elif has_terminal; then
        ACEFW_RAN=1
        MULTIACE_INSTALLER=1 python3 "$_tool" --update </dev/tty
    else
        python3 "$_tool" --list </dev/null
        warn "without a terminal the ACE firmware is updated only with --yes."
        return 1
    fi
}

# ---- the touchscreen (optional, multiace/screen in the release) ----

# screen_state SCRIPT: sets SCREEN_STATE to none, other, unknown or the
# installed version of our pages. SCREEN_OFF=1: installed, but the user went
# back to Snapmaker's screen in its menu.
screen_state() {
    SCREEN_STATE="none"; SCREEN_OFF=0
    [ -f "$1" ] || return 0
    _s="$(sh "$1" status 2>/dev/null </dev/null)" || _s="unknown"
    case "$_s" in
        none|other) SCREEN_STATE="$_s" ;;
        "installed "*" (off)") SCREEN_OFF=1; _s="${_s#installed }"; SCREEN_STATE="${_s% (off)}" ;;
        "installed "*) SCREEN_STATE="${_s#installed }" ;;
        *) SCREEN_STATE="unknown" ;;
    esac
}

screen_is_ours() { case "$SCREEN_STATE" in none|other|unknown) return 1 ;; esac; }

# Also what is left when an earlier removal did not finish: screen.sh then
# keeps the settings from before in this folder and has to run again.
screen_is_left() {
    screen_is_ours || [ -e "$SCREEN_PROG" ] || { [ -f "$SCREEN_KEPT" ] && [ -d "$SCREEN_BEFORE" ]; }
}

keep_screen_script() {
    cp "$1" "$SCREEN_KEPT.new" 2>/dev/null && mv "$SCREEN_KEPT.new" "$SCREEN_KEPT" ||
        warn "$SCREEN_KEPT could not be written. It is needed for --no-screen and --uninstall."
}

# Decides before anything is changed. SCREEN_DO: install, remove or empty.
plan_screen() {
    SCREEN_DO=""
    _sh="$SRC/screen/screen.sh"
    if [ "$OPT_SCREEN" = no ] || [ "$OPT_ORIGINAL" = 1 ]; then
        [ -f "$SCREEN_KEPT" ] && _sh="$SCREEN_KEPT"
        screen_state "$_sh"
        if screen_is_left; then SCREEN_DO=remove; cp "$_sh" "$WORK/screen.sh"; fi
        return 0
    fi
    if [ ! -f "$_sh" ] || [ ! -f "$SRC/screen/screen.tar.gz" ]; then
        [ "$OPT_SCREEN" != yes ] || warn "release ${TAG#v} has no touchscreen pages."
        return 0
    fi
    screen_state "$_sh"
    _new="$(awk '$1 == "version" { print $2 }' "$SRC/screen/PACKAGE" 2>/dev/null)"
    # Lost, or the pages were installed without this installer.
    if screen_is_ours && [ ! -f "$SCREEN_KEPT" ]; then keep_screen_script "$_sh"; fi
    # A new printer firmware can bring a screen program that nobody tried. The
    # pages then switch themselves off, which is not the user's choice.
    _fits=1; _why="$(sh "$_sh" check 2>&1 </dev/null)" || _fits=0
    if [ "$SCREEN_OFF" = 1 ] && grep -qE '^[[:space:]]*gui[[:space:]]*[:=][[:space:]]*helixscreen' "$EXTENDED/extended2.cfg" 2>/dev/null; then
        SCREEN_OFF=0; [ "$_fits" = 0 ] || [ "$SCREEN_STATE" != "$_new" ] || SCREEN_STATE="$_new (off)"
    fi
    if [ "$SCREEN_OFF" = 1 ] && [ "$OPT_SCREEN" != yes ]; then
        say "Screen:    stays Snapmaker's own, as you chose. --screen switches our pages on again"
        return 0
    fi
    if [ "$_fits" = 0 ] && screen_is_ours; then
        warn "our touchscreen pages $SCREEN_STATE are installed, but they do not fit this printer firmware: $_why
      Go back to Snapmaker's own screen with --no-screen until a release fits."
        return 0
    fi
    if [ "$SCREEN_STATE" = "$_new" ] && [ "$OPT_SCREEN" != yes ]; then
        say "Screen:    our touchscreen pages $_new are installed"
        return 0
    fi
    if [ "$_fits" = 0 ]; then
        if [ "$OPT_SCREEN" = yes ] || [ "$SCREEN_STATE" != none ]; then
            warn "the touchscreen pages are not installed: $_why"
        else
            say "Screen:    stays Snapmaker's own. $_why"
        fi
        return 0
    fi
    case "$SCREEN_STATE" in
        none) ;;
        other|unknown)
            warn "another program runs the printer's screen, so it is left alone."
            return 0 ;;
        *) SCREEN_DO=install; say "Screen:    update from $SCREEN_STATE to $_new"; return 0 ;;
    esac
    if [ "$OPT_SCREEN" != yes ] && [ "$OPT_YES" = 0 ]; then
        if [ "$SCREEN_ASKED" = 1 ] || has_terminal; then
            say "Screen:    stays Snapmaker's own"
        else
            say "Screen:    our touchscreen pages are available, add --screen to install them"
        fi
        return 0
    fi
    SCREEN_DO=install
    say "Screen:    our pages $_new"
}

# Runs after Klipper is ready again. A failure here never undoes the rest.
# Returns 0 when the printer has to restart for the screen.
run_screen() {
    [ -n "$SCREEN_DO" ] || return 1
    if [ "$SCREEN_DO" = remove ]; then
        if detached sh "$WORK/screen.sh" remove >"$WORK/screen.log" 2>&1; then
            rm -f "$SCREEN_KEPT"
            say "The printer's screen is Snapmaker's own again after the restart"
            return 0
        fi
        warn "our touchscreen pages could not be removed completely: $(tail -n 2 "$WORK/screen.log")
      Run this installer with --no-screen to try again."
        return 1
    fi
    if detached sh "$SRC/screen/screen.sh" install "$SRC/screen/screen.tar.gz" >"$WORK/screen.log" 2>&1; then
        keep_screen_script "$SRC/screen/screen.sh"
        say "The touchscreen pages are installed"
        return 0
    fi
    warn "the touchscreen pages were not installed, the screen stays as it was: $(tail -n 2 "$WORK/screen.log")"
    return 1
}

# Takes our pages off the touchscreen and leaves everything else alone. Works
# without internet, with any firmware and while Klipper reports an error.
do_screen_off() {
    if [ -f "$SCREEN_KEPT" ]; then cp "$SCREEN_KEPT" "$WORK/screen.sh"; else
        find_release
        download
        cp "$SRC/screen/screen.sh" "$WORK/screen.sh" 2>/dev/null ||
            fail 1 "release ${TAG#v} has no touchscreen program. Nothing was changed."
    fi
    require_idle
    say "Now:       remove our touchscreen pages, multiACE stays as it is"
    SCREEN_DO=remove
    begin_critical
    if ! run_screen; then
        say "Restart the printer when it is idle: a part may be removed already."
        exit 1
    fi
    need_restart
    finish_restart
}

# The end of the ways that only need a restart of the printer.
finish_restart() {
    if [ "$OPT_REBOOT" = 0 ]; then say "Restart the printer to finish."; return 0; fi
    if ! may_restart; then
        say ""
        say "The printer was not restarted. $STATE_TEXT"
        say "Restart the printer when it is idle, to finish."
        cleanup
        exit 3
    fi
    reboot_printer
}

do_check() {
    say "Would do:  $ACTION"
    [ -z "$QUESTION" ] || say "           It asks first: $QUESTION"
    _r="$(helper update_repo "$EXTENDED/ace.cfg")"
    [ -z "$_r" ] || say "Updates:   ace.cfg sets update_repo: $_r"
    screen_state "$SCREEN_KEPT"
    [ "$SCREEN_STATE" = none ] || say "Screen:    our touchscreen pages, version $SCREEN_STATE"
    if [ "$FW_STATE" = old ] || { [ "$FW_STATE" = new ] && [ "$OPT_ORIGINAL" = 0 ]; }; then
        say "Blocked:   firmware $FIRMWARE is not supported ($FW_MIN up to, not including, $FW_BELOW)"
        say "Nothing was changed."
        exit 1
    fi
    read_state
    case "$STATE" in
        idle) say "State:     idle, ready to install" ;;
        *) say "State:     $STATE_TEXT"; say "Nothing was changed."; exit 3 ;;
    esac
    say "Nothing was changed."
    exit 0
}

do_uninstall() {
    _u="$STATE_DIR/uninstall_multiace.sh"
    screen_state "$SCREEN_KEPT"
    if [ ! -f "$_u" ] && screen_is_left; then
        say "multiACE itself is not installed, our touchscreen pages still are."
        do_screen_off
        return 0
    fi
    [ -f "$_u" ] || fail 1 "multiACE's uninstall program was not found at $_u." "Nothing was changed."
    require_idle
    confirm "Remove multiACE from this printer? Unload the toolheads first. The settings are removed too, a backup is kept. The spool list and your own tag formats stay on the printer."
    make_backup
    require_idle
    cp "$_u" "$WORK/uninstall.sh"
    SCREEN_DO=""
    if [ -f "$SCREEN_KEPT" ] && screen_is_left; then SCREEN_DO=remove; cp "$SCREEN_KEPT" "$WORK/screen.sh"; fi
    begin_critical
    if ! detached bash "$WORK/uninstall.sh" --yes >"$WORK/uninstall.log" 2>&1; then
        tail -n 15 "$WORK/uninstall.log" >&2
        fail 1 "Removing multiACE failed." "The state before is in: $BACKUP" \
            "To put it back: tar -xzf $BACKUP -C / && reboot"
    fi
    need_restart
    say "multiACE is removed and the printer's own files are back."
    if [ -z "$SCREEN_DO" ] && [ -e "$SCREEN_PROG" ]; then
        warn "our touchscreen pages are still installed, $SCREEN_KEPT was not found.
      Run this installer with --no-screen to take them off."
    fi
    run_screen || :
    say "The firmware inside the ACE units was not changed."
    [ ! -f "$CONFIG/persistent/multiace_spools.json" ] || say "The spool list was kept: $CONFIG/persistent/multiace_spools.json"
    for _f in "$STATE_DIR"/tag_formats/*.json; do
        if [ -f "$_f" ]; then say "Your own tag formats were kept: $STATE_DIR/tag_formats"; break; fi
    done
    say "To put multiACE back with all settings: tar -xzf $BACKUP -C / && reboot"
    debug_left
    finish_restart
}

do_install() {
    if [ "$OPT_SCREEN" = no ] && [ "$OPT_CHECK$OPT_ORIGINAL$OPT_ACEFW$OPT_VERSION" = 000 ]; then
        screen_state "$SCREEN_KEPT"
        if screen_is_left; then do_screen_off; return 0; fi
    fi
    find_release
    plan
    [ "$OPT_CHECK" = 1 ] && do_check
    check_firmware
    require_idle
    [ -z "$QUESTION" ] || confirm "$QUESTION"
    ask_all
    say "Now:       $ACTION"
    download
    plan_screen
    make_backup
    # The download may have taken minutes.
    require_idle
    run_installer
    # Back to Snapmaker's screen first: it must not depend on what follows.
    _reboot=0
    if [ "$SCREEN_DO" = remove ]; then
        if run_screen; then _reboot=1; need_restart; fi
        SCREEN_DO=""
    fi

    # Someone may have started a print during the installation.
    if ! may_restart; then
        say ""
        say "Klipper was not restarted. $STATE_TEXT"
        say "The new program is installed. Restart the printer when it is idle."
        [ "$OPT_ACEFW" = 0 ] || say "The ACE firmware step was skipped. Run the same command again after the restart."
        [ -z "$SCREEN_DO" ] || say "The touchscreen step was skipped. Run the same command again after the restart."
        debug_note
        cleanup
        exit 3
    fi
    say "Restarting Klipper with the new program"
    # From this run (see run_installer) or held back in an earlier one.
    if [ "$EDITION" = none ] || [ "$DEBUG_BEFORE" = 0 ] || restart_due; then _reboot=1; fi
    if ! restart_klipper; then
        _reboot=1
        need_restart
    elif ! wait_klipper; then
        say ""
        say "Klipper did not get ready after the installation (state: $KLIPPER_END). Do not print."
        say "Read the message on the printer's screen or in Fluidd, and $LAVA/printer_data/logs/klippy.log."
        [ -z "$SCREEN_DO" ] || say "The touchscreen step was skipped."
        undo_text
        cleanup
        exit 1
    else
        say "Klipper is ready"
    fi
    _page=1
    if wait_page; then say "The page answers"; else
        _page=0
        warn "the page does not answer yet. The printer needs internet access during the first installation.
      See $INSTALL_LOG, then run the same command again."
    fi

    if run_screen; then _reboot=1; need_restart; fi

    _acefw=0
    if [ "$OPT_ACEFW" = 1 ]; then
        if [ "$_page" = 1 ]; then run_ace_firmware || _acefw=$?; else _acefw=1; warn "the ACE firmware step was skipped."; fi
    fi
    # Interrupted, connection lost, a unit failed, or the page cannot say how
    # it ended: a unit may be in the middle of a write or half written. Then
    # nothing is restarted here, neither the printer nor Klipper nor the page.
    _hold=0
    if [ "$ACEFW_RAN" = 1 ]; then
        read_flash
        case "$_acefw:$FLASH" in
            0:no|3:no|3:unknown) ;;
            *) _hold=1 ;;
        esac
    fi

    say ""
    say "Done: $ACTION"
    say ""
    say "Page:      $(page_address)"
    if [ "$OPT_ORIGINAL" = 1 ]; then
        say "Back to MultiAce Pro: curl -fsSL $SCRIPT_URL | sh"
    else
        # Nothing is left to do when every unit has the open firmware already.
        [ "$OPT_ACEFW" = 1 ] || [ "$_units" = no ] || say "Not installed: the ACE firmware that reads the tags of Bambu Lab and other brands.
           To add it, run the same line again and answer y, or use --ace-firmware."
        [ "$EDITION" != none ] || say "Before the first use: unload all toolheads on the printer's screen."
        say "Support the project (voluntary): $SUPPORT_URL"
        say "Support decay71, the author of multiACE: $AUTHOR_URL"
    fi
    debug_note
    if [ "$_hold" = 0 ] && [ "$_acefw" = 3 ]; then
        say ""
        say "The ACE firmware step ended before an update was started. This run wrote to no ACE unit."
        say "You can update the units later in the page or with --ace-firmware."
    fi
    if [ "$_hold" = 1 ]; then
        say ""
        say "The ACE firmware step did not finish here, or its result is not known. Do not restart the printer"
        say "and leave the ACE units powered until the page shows that no unit is being written."
        say "If a unit failed, repair it first: https://github.com/$PRO_REPO/blob/main/docs/ACE-FIRMWARE.md"
        [ "$_reboot" = 0 ] || say "The printer was NOT restarted. Restart it after that, to finish the installation."
        cleanup
        exit 1
    fi
    if [ "$_reboot" = 1 ]; then
        if [ "$OPT_REBOOT" = 0 ]; then
            say ""; say "Restart the printer to finish the installation."
        elif may_restart; then
            reboot_printer "The page answers again in two to three minutes."
        else
            say ""
            say "The printer was not restarted. $STATE_TEXT"
            say "Restart the printer when it is idle, to finish the installation."
            cleanup
            exit 3
        fi
    fi
    [ "$_page" = 1 ] && [ "$_acefw" = 0 ] || exit 1
}

main() {
    parse_options "$@"
    check_root
    check_tools
    KEEP_PARENT="/userdata"
    { [ -d "$KEEP_PARENT" ] && [ -w "$KEEP_PARENT" ]; } || KEEP_PARENT="$LAVA/printer_data"
    KEEP="$KEEP_PARENT/multiace-backups"
    WORK="$(mktemp -d /tmp/multiace-pro.XXXXXX)" || fail 1 "No temporary folder could be created. Nothing was changed."
    trap cleanup EXIT
    trap 'exit 130' HUP INT TERM

    say "MultiAce Pro installer"
    check_managed
    check_printer
    if [ "$OPT_CHECK" = 0 ]; then
        if ! mkdir "$LOCK" 2>/dev/null; then
            _pid="$(cat "$LOCK/pid" 2>/dev/null)"
            if [ -n "$_pid" ] && kill -0 "$_pid" 2>/dev/null; then
                fail 1 "This installer is already running. Nothing was changed."
            fi
            rm -rf "$LOCK"; mkdir "$LOCK" 2>/dev/null || fail 1 "This installer is already running. Nothing was changed."
        fi
        HAVE_LOCK=1
        echo $$ >"$LOCK/pid"
        check_space
    fi
    read_installed
    if restart_due; then say "Restart:   the printer still has to be restarted to finish an earlier run"; fi
    if [ "$OPT_UNINSTALL" = 1 ]; then
        if [ "$OPT_CHECK" = 1 ]; then ACTION="remove multiACE"; QUESTION=""; FW_STATE="ok"; do_check; fi
        do_uninstall
    else
        do_install
    fi
}

{ main "$@"; exit $?; }
