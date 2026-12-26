#!/bin/sh
# Usage: multiace_update.sh [check | assets | apply [--force] [--keep-web] [--install-web] | --help]
#   check          compare the installed version with the latest release
#   assets         print the exact standalone archive and checksum selected
#   apply          download and install the latest release
#     --force        reinstall even when already on latest / older release,
#                    also after an ACE firmware update that ended with an error
#     --keep-web     leave the web UI untouched
#     --install-web  also (re)install the web UI
# Environment:
#   MULTIACE_UPDATE_REPO        GitHub repo for the release lookup (owner/name),
#                               default ArueDesign/MultiAcePro
#   MULTIACE_UPDATE_URL_BASE    static base URL with latest.txt / beta.txt instead of GitHub
#   MULTIACE_UPDATE_PRERELEASE  1 = consider prereleases / beta.txt

set -e

if [ "${MULTIACE_MANAGED:-0}" = "1" ] || \
   [ "${MULTIACE_MANAGED:-}" = "true" ] || \
   [ "${MULTIACE_DISABLE_UPDATES:-0}" = "1" ] || \
   [ "${MULTIACE_DISABLE_UPDATES:-}" = "true" ] || \
   [ -e "${MULTIACE_MANAGED_MARKER:-${MULTIACE_CONFIG_DIR:-/home/lava/printer_data/config}/extended/multiace/.multiace-managed}" ]; then
    echo "multiACE updates are managed by the platform; use its multiACE integration" >&2
    exit 2
fi

REPO="${MULTIACE_UPDATE_REPO:-ArueDesign/MultiAcePro}"
STATIC_BASE="${MULTIACE_UPDATE_URL_BASE:-}"
USE_STATIC=0
if [ -n "$STATIC_BASE" ]; then
    USE_STATIC=1
    STATIC_BASE="${STATIC_BASE%/}"
    if [ "${MULTIACE_UPDATE_PRERELEASE:-0}" = "1" ]; then
        STATIC_INDEX_URL="$STATIC_BASE/beta.txt"
    else
        STATIC_INDEX_URL="$STATIC_BASE/latest.txt"
    fi
elif [ "${MULTIACE_UPDATE_PRERELEASE:-0}" = "1" ]; then
    API="https://api.github.com/repos/$REPO/releases"
else
    API="https://api.github.com/repos/$REPO/releases/latest"
fi
ACE_PY="/home/lava/klipper/klippy/extras/ace.py"
INSTALL_BASE="/home/lava/multiace"
CONFIG_DIR="${MULTIACE_CONFIG_DIR:-/home/lava/printer_data/config}"
NEED_MB="${MULTIACE_NEED_MB:-60}"
# Answers only a certain "yes": called from a Klipper command, Moonraker
# cannot answer until that command returns, hence the short timeout.
print_running() {
    url="http://127.0.0.1:7125/printer/objects/query?print_stats"
    if command -v curl >/dev/null 2>&1; then
        st="$(curl -sf -m 5 "$url" 2>/dev/null)"
    else
        st="$(wget -q -T 5 -O - "$url" 2>/dev/null)"
    fi
    case "$st" in
        *'"state": "printing"'*|*'"state": "paused"'*|*'"state":"printing"'*|*'"state":"paused"'*)
            return 0 ;;
    esac
    return 1
}
ace_flash_state() {
    # Prints "running", "error" or nothing. The page server writes the ACE
    # firmware; an update replaces and restarts that server and would cut the
    # transfer. After an error a unit may be half written. The page server
    # keeps both states in memory only: its next start, so also a restart of
    # the printer, clears an error, and so does a later firmware update there
    # that ends well.
    found=""
    for path in /api/acefw/status /api/acefw/auto/status; do
        url="http://127.0.0.1:7126$path"
        if command -v curl >/dev/null 2>&1; then
            st="$(curl -sf -m 5 "$url" 2>/dev/null)" || st=""
        else
            st="$(wget -q -T 5 -O - "$url" 2>/dev/null)" || st=""
        fi
        case "$(printf '%s' "$st" | tr -d ' ')" in
            *'"state":"releasing"'*|*'"state":"flashing"'*|*'"state":"resuming"'*|\
            *'"state":"preparing"'*|*'"state":"waiting"'*) echo running; return 0 ;;
            *'"state":"error"'*) found="error" ;;
        esac
    done
    echo "$found"
}
restart_due() {
    # install.sh leaves the boot id here while a restart of the printer is due.
    [ -f /tmp/multiace-restart-needed ] && \
        [ "$(cat /tmp/multiace-restart-needed)" = "$(cat "${MULTIACE_BOOT_ID:-/proc/sys/kernel/random/boot_id}" 2>/dev/null)" ]
}
filament_action() {
    # Prints what the ACE units are doing, nothing when they rest. Only a
    # certain answer counts: a broken installation must stay updatable, and
    # during ACE_UPDATE_APPLY Moonraker cannot answer. The general "a command
    # is running" sign is left out, because that command itself sets it.
    command -v python3 >/dev/null 2>&1 || return 0
    python3 -I - <<'PYEOF' 2>/dev/null || true
import json, urllib.request
url = "http://127.0.0.1:7125/printer/objects/query?ace"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(url, timeout=5) as r:
    ace = json.load(r)["result"]["status"].get("ace") or {}
def action():
    if ace.get("swap_in_progress"):
        return "a filament change is running"
    if ace.get("unload_all_active") or any((ace.get("head_loading") or {}).values()):
        return "filament is being loaded or unloaded"
    if ace.get("locate_busy"):
        return "an ACE unit is moving filament"
    if (ace.get("tag_op") or {}).get("busy"):
        return "a spool tag is being read or written"
    if (ace.get("calibration") or {}).get("state", "idle") not in (
            "idle", "", None, "done", "error", "complete", "cancelled"):
        return "a filament path calibration is open"
    moving = ("feeding", "rollback", "rollback_assisting", "preloading",
              "identifying", "unwinding")
    for unit in ace.get("aces") or []:
        for slot in unit.get("slots") or []:
            if slot.get("status") in moving or slot.get("slot_status") in moving:
                return "an ACE unit is moving filament"
    return ""
print(action())
PYEOF
}
refuse() {
    # The page shows the STATUS line, the log and the console show both.
    echo "ERROR: $1" >&2
    echo "STATUS: not_updated - $1"
}
restart_klipper_service() {
    # New Python code only loads with a fresh Klipper PROCESS: RESTART and
    # FIRMWARE_RESTART keep the already imported extras in memory (HW
    # 2026-10-10: banner stayed on the old build after firmware_restart).
    # The init script needs root; Moonraker's provider is "none" on the U1,
    # so /machine/services/restart is not available. Never during a print.
    if print_running; then
        echo "WARN: a print is running - Klipper not restarted" >&2
        return 1
    fi
    flash="$(ace_flash_state)"
    if [ "$flash" = running ]; then
        echo "WARN: the firmware of an ACE unit is being updated - Klipper not restarted" >&2
        return 1
    fi
    if [ "$flash" = error ] && [ "$FORCE" -eq 0 ]; then
        echo "WARN: an ACE firmware update ended with an error, repair that unit first - Klipper not restarted" >&2
        return 1
    fi
    what="$(filament_action)"
    if [ -n "$what" ]; then
        echo "WARN: $what - Klipper not restarted" >&2
        return 1
    fi
    if [ "$(id -u)" -eq 0 ]; then
        for init in /etc/init.d/S60klipper /etc/init.d/S55klipper \
                    /etc/init.d/S58klipper /etc/init.d/klipper \
                    /etc/init.d/S99klipper; do
            if [ -x "$init" ]; then
                "$init" restart >/dev/null 2>&1 && return 0
            fi
        done
    fi
    if command -v systemctl >/dev/null 2>&1; then
        systemctl restart klipper >/dev/null 2>&1 && return 0
    fi
    return 1
}
current_version() {
    if [ -f "$ACE_PY" ]; then
        sed -n -e "s/^MULTIACE_VERSION *= *'\([^']*\)'.*/\1/p" \
               -e 's/^MULTIACE_VERSION *= *"\([^"]*\)".*/\1/p' \
               "$ACE_PY" | head -1
    fi
}
fetch_url() {
    url="$1"
    if command -v curl >/dev/null 2>&1; then
        curl -sSfL "$url"
        return $?
    fi
    if command -v wget >/dev/null 2>&1; then
        if [ "${url#https://}" = "$url" ]; then
            wget -qO- "$url"
            return $?
        fi
        out="$(wget -qO- "$url" 2>&1)"
        rc=$?
        if [ "$rc" = "0" ]; then
            printf '%s' "$out"
            return 0
        fi
        case "$out" in
            *"not an http or ftp url"*|*"SSL_init"*|*"not compiled"*) ;;
            *) printf '%s' "$out" >&2; return "$rc" ;;
        esac
    fi
    if command -v python3 >/dev/null 2>&1; then
        python3 - "$url" <<'PYEOF'
import sys, ssl, urllib.request
url = sys.argv[1]
try:
    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": "multiace-update/1.0"})
    with urllib.request.urlopen(req, context=ctx, timeout=20) as r:
        sys.stdout.buffer.write(r.read())
except Exception as e:
    sys.stderr.write("python urlopen failed: %s\n" % e)
    sys.exit(1)
PYEOF
        return $?
    fi
    echo "ERROR: need curl, wget-with-SSL, or python3" >&2
    return 2
}
fetch_json() {
    fetch_url "$API"
}
fetch_static_tag() {
    fetch_url "$STATIC_INDEX_URL" | head -1 | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'
}
resolve_latest() {
    if [ "$USE_STATIC" -eq 1 ]; then
        LATEST="$(fetch_static_tag || true)"
        if [ -z "$LATEST" ]; then
            echo "ERROR: could not fetch $STATIC_INDEX_URL" >&2
            return 1
        fi
        PUBLISHED=""
        TARBALL_URL="$STATIC_BASE/multiace-pro-${LATEST}.tar.gz"
        # Without a file of that name there, the one of the original multiACE.
        fetch_url "$TARBALL_URL.sha256" >/dev/null 2>&1 || \
            TARBALL_URL="$STATIC_BASE/multiace-${LATEST}.tar.gz"
        SHA_URL="$TARBALL_URL.sha256"
        return 0
    fi
    fetch_err="$(mktemp)"
    if ! JSON="$(fetch_json 2>"$fetch_err")"; then
        why="$(cat "$fetch_err")"; rm -f "$fetch_err"
        # curl, wget and python all name the HTTP status in their message.
        if printf '%s\n' "$why" | grep -qE '([Ee]rror:?|HTTP/[0-9.]+) (403|429)'; then
            refuse "GitHub allows only a limited number of requests per hour from one internet address, try again in an hour"
        elif printf '%s\n' "$why" | grep -qE '([Ee]rror:?|HTTP/[0-9.]+) 404'; then
            refuse "there is no final release of $REPO yet"
        else
            printf '%s\n' "$why" >&2
            refuse "the release list of $REPO could not be read from GitHub, check the internet connection"
        fi
        return 1
    fi
    rm -f "$fetch_err"
    LATEST="$(echo "$JSON" | json_field tag_name)"
    PUBLISHED="$(echo "$JSON" | json_field published_at)"
    if [ -z "$LATEST" ]; then
        echo "ERROR: could not parse latest tag from $API" >&2
        return 1
    fi
    TARBALL_NAME="multiace-pro-${LATEST}.tar.gz"
    TARBALL_URL="$(printf '%s\n' "$JSON" | json_asset_url "$TARBALL_NAME" || true)"
    if [ -z "$TARBALL_URL" ]; then
        # update_repo can name the original multiACE, its files are called so.
        TARBALL_URL="$(printf '%s\n' "$JSON" | json_asset_url "multiace-${LATEST}.tar.gz" || true)"
        if [ -n "$TARBALL_URL" ]; then TARBALL_NAME="multiace-${LATEST}.tar.gz"; fi
    fi
    SHA_NAME="${TARBALL_NAME}.sha256"
    SHA_URL="$(printf '%s\n' "$JSON" | json_asset_url "$SHA_NAME" || true)"
    if [ -z "$TARBALL_URL" ]; then
        echo "ERROR: release $LATEST is missing the exact standalone asset $TARBALL_NAME" >&2
        return 1
    fi
    if [ -z "$SHA_URL" ]; then
        echo "ERROR: release $LATEST is missing the matching checksum $SHA_NAME" >&2
        return 1
    fi
    return 0
}
json_field() {
    sed -n "s/.*\"$1\":[[:space:]]*\"\([^\"]*\)\".*/\1/p" | head -1
}
json_asset_urls() {
    sed -n 's/.*"browser_download_url":[[:space:]]*"\([^"]*\)".*/\1/p'
}
json_asset_url() {
    expected="$1"
    json_asset_urls | while IFS= read -r url; do
        if [ "${url##*/}" = "$expected" ]; then
            printf '%s\n' "$url"
            break
        fi
    done
}
# Version = base ('1.30b') plus an optional pre-release suffix
# ('-pre', '-pre2'). The suffix is kept: a tester on 1.30b-pre1 must see
# 1.30b-pre2 and the final 1.30b as updates, and a release user must
# never be offered a pre-release of the version he already runs.
normalize_version() {
    echo "${1:-}" | sed -n 's/^v\?\([0-9][0-9.]*[a-z]\?\(-pre[0-9]*\)\?\).*/\1/p'
}
# update_repo can name the original multiACE, which has its own version
# numbers: then the multiACE version that MultiAce Pro is based on counts.
comparable_version() {
    case "$USE_STATIC$REPO" in
        0decay71/multiACE) echo "2.01.1" ;;
        *) normalize_version "$1" ;;
    esac
}
version_base() {
    echo "${1%%-pre*}"
}
version_pre() {
    # pre-release number: '' = final, 0 = bare '-pre', N = '-preN'
    case "$1" in
        *-pre) echo 0 ;;
        *-pre*) echo "${1##*-pre}" ;;
        *) echo "" ;;
    esac
}
# The first releases of MultiAce Pro were numbered 2.10.0 to 2.12.0. They are
# older than 1.1.
own_number() {
    case "$1" in
        2.10.0|2.11.0|2.12.0) echo "0.${1#2.}" ;;
        *) echo "$1" ;;
    esac
}
is_newer() {
    cur="$(own_number "$1")"
    lat="$(own_number "$2")"
    [ -z "$lat" ] && return 1
    [ -z "$cur" ] && return 0
    [ "$cur" = "$lat" ] && return 1
    cur_b="$(version_base "$cur")"
    lat_b="$(version_base "$lat")"
    if [ "$cur_b" != "$lat_b" ]; then
        newest="$(printf '%s\n%s\n' "$cur_b" "$lat_b" | sort -V | tail -1)"
        [ "$newest" = "$lat_b" ] && return 0
        return 1
    fi
    cur_p="$(version_pre "$cur")"
    lat_p="$(version_pre "$lat")"
    [ -z "$lat_p" ] && return 0          # final beats any pre of the same base
    [ -z "$cur_p" ] && return 1          # a release never downgrades to a pre
    [ "$lat_p" -gt "$cur_p" ] 2>/dev/null && return 0
    return 1
}
cmd_check() {
    CUR="$(current_version || true)"
    resolve_latest || return 1
    echo "STATUS: current=$CUR latest=$LATEST published=$PUBLISHED"
    cur_norm="$(comparable_version "$CUR")"
    lat_norm="$(normalize_version "$LATEST")"
    if [ "$cur_norm" = "$lat_norm" ]; then
        echo "STATUS: up_to_date"
        return 0
    fi
    if is_newer "$cur_norm" "$lat_norm"; then
        echo "STATUS: update_available from=$CUR to=$LATEST"
    else
        echo "STATUS: up_to_date current=$CUR newer_than latest=$LATEST"
    fi
    return 0
}
cmd_assets() {
    resolve_latest || return 1
    printf 'STATUS: release=%s\n' "$LATEST"
    printf 'TARBALL_URL=%s\n' "$TARBALL_URL"
    printf 'SHA_URL=%s\n' "$SHA_URL"
}
# Everything install_multiace.sh replaces that this user may put back.
backup_files() {
    cfg="$(cd -P "${CONFIG_DIR}" 2>/dev/null && pwd)" || cfg=""
    for f in ${cfg:+"$cfg/printer.cfg" "$cfg/extended" "$cfg/persistent/multiace_spools.json"} \
             "$EXTRAS_DIR"/ace_tag_formats_data "$EXTRAS_DIR"/ace*.py "$EXTRAS_DIR"/filament_feed*.py \
             "$EXTRAS_DIR"/filament_switch_sensor*.py "$KINEMATICS_DIR"/extruder*.py \
             "$(dirname "$EXTRAS_DIR")/mcu.py" /home/lava/multiace_web \
             /home/lava/multiace_update.sh "$INSTALL_BASE/tools/multiace_update.sh" \
             /home/lava/bin/multiace_merge_cfg.py /usr/local/bin/multiace_merge_cfg.py \
             /etc/init.d/S59multiace-prewarm \
             /etc/init.d/S98multiace-web /etc/udev/rules.d/99-multiace-rs485.rules \
             /etc/nginx/fluidd.d/multiace-web.conf /etc/nginx/sites-available/fluidd \
             /etc/sudoers.d/multiace-debug; do
        # As lava the installer leaves the folders of root alone.
        if [ -e "$f" ] && [ -w "$(dirname "$f")" ]; then printf '%s\n' "${f#/}"; fi
    done
}
cmd_apply() {
    FORCE=0
    KEEP_WEB=0
    INSTALL_WEB_FLAG=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --force)    FORCE=1 ;;
            --keep-web) KEEP_WEB=1 ;;
            --install-web) INSTALL_WEB_FLAG="--install-web" ;;
            *) echo "WARN: ignoring unknown flag: $1" >&2 ;;
        esac
        shift
    done
    # Only require elevation if the install targets are not actually writable
    # by the current user. install_multiace.sh chowns the klipper extras and
    # kinematics dirs to the printer_data owner (lava) on a root install, so
    # the lava-spawned web service can apply updates directly. The U1 has no
    # sudo, and a hard "must be root" check broke the web-update path on SSH
    # installs even though the dirs were already writable as lava. Test
    # writability first; fall back to the sudo re-exec only when genuinely
    # not writable (kept for setups where the dirs stay root-owned).
    EXTRAS_DIR="$(dirname "$ACE_PY")"
    KINEMATICS_DIR="$(dirname "$EXTRAS_DIR")/kinematics"
    NEED_ELEVATION=0
    [ -w "$EXTRAS_DIR" ] || NEED_ELEVATION=1
    if [ -d "$KINEMATICS_DIR" ] && [ ! -w "$KINEMATICS_DIR" ]; then
        NEED_ELEVATION=1
    fi
    if [ "$NEED_ELEVATION" -eq 1 ] && [ "$(id -u)" -ne 0 ]; then
        SUDO_BIN=""
        for c in /usr/bin/sudo /bin/sudo /usr/local/bin/sudo; do
            if [ -x "$c" ]; then SUDO_BIN="$c"; break; fi
        done
        if [ -z "$SUDO_BIN" ] && command -v sudo >/dev/null 2>&1; then
            SUDO_BIN="sudo"
        fi
        if [ -n "$SUDO_BIN" ]; then
            REEXEC_FLAGS=""
            if [ "$FORCE" -eq 1 ]; then REEXEC_FLAGS="$REEXEC_FLAGS --force"; fi
            if [ "$KEEP_WEB" -eq 1 ]; then REEXEC_FLAGS="$REEXEC_FLAGS --keep-web"; fi
            echo "STATUS: re-execing as root via $SUDO_BIN (klipper extras dir not writable)"
            exec "$SUDO_BIN" -n "$0" apply $REEXEC_FLAGS $INSTALL_WEB_FLAG
        else
            echo "ERROR: klipper extras dir ($EXTRAS_DIR) not writable as $(id -un) and sudo not found - re-run install_multiace.sh as root to fix ownership" >&2
            return 1
        fi
    fi
    # Before anything is replaced: some modules are loaded only when needed,
    # so new files under a running print would mix two versions.
    if print_running; then
        refuse "a print is running or paused - update when the printer is idle"
        return 1
    fi
    flash="$(ace_flash_state)"
    if [ "$flash" = running ]; then
        refuse "the firmware of an ACE unit is being updated - try again when it is done"
        return 1
    fi
    if [ "$flash" = error ] && [ "$FORCE" -eq 0 ]; then
        refuse "the last ACE firmware update ended with an error. If a unit failed, repair it first in the page under Devices. Then restart the printer, which clears this message, and update again"
        return 1
    fi
    what="$(filament_action)"
    if [ -n "$what" ]; then
        refuse "$what - update when the printer is idle"
        return 1
    fi
    CUR="$(current_version || true)"
    resolve_latest || return 1
    cur_norm="$(comparable_version "$CUR")"
    lat_norm="$(normalize_version "$LATEST")"
    if [ "$FORCE" -eq 0 ]; then
        if [ "$cur_norm" = "$lat_norm" ]; then
            echo "STATUS: already_on_latest version=$CUR - pass --force to reinstall"
            return 0
        fi
        if ! is_newer "$cur_norm" "$lat_norm"; then
            echo "STATUS: refusing_downgrade current=$CUR latest=$LATEST - pass --force to override"
            return 0
        fi
    fi
    if [ -z "$TARBALL_URL" ]; then
        echo "ERROR: release $LATEST has no exact standalone archive asset" >&2
        return 1
    fi
    if [ -z "$SHA_URL" ]; then
        echo "ERROR: release $LATEST has no matching SHA-256 checksum asset" >&2
        return 1
    fi
    echo "STATUS: downloading tarball=$TARBALL_URL"
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    TARBALL="$TMP/multiace.tar.gz"
    fetch_url "$TARBALL_URL" > "$TARBALL" || {
        echo "ERROR: tarball download failed from $TARBALL_URL" >&2
        return 1
    }
    echo "STATUS: verifying sha256"
    if ! fetch_url "$SHA_URL" > "$TARBALL.sha256"; then
        echo "ERROR: checksum download failed from $SHA_URL" >&2
        return 1
    fi
    EXPECTED="$(awk '{print $1}' "$TARBALL.sha256" | head -1)"
    ACTUAL="$(sha256sum "$TARBALL" | awk '{print $1}')"
    if [ -z "$EXPECTED" ] || [ "$EXPECTED" != "$ACTUAL" ]; then
        echo "ERROR: sha256 mismatch - expected $EXPECTED got $ACTUAL" >&2
        return 1
    fi
    echo "STATUS: sha256_ok"
    echo "STATUS: extracting"
    mkdir "$TMP/extracted"
    tar xzf "$TARBALL" -C "$TMP/extracted"
    SRC="$(find "$TMP/extracted" -maxdepth 3 -name install_multiace.sh | head -1)"
    SRC="$(dirname "$SRC" 2>/dev/null)"
    [ "$SRC" = "." ] && SRC=""
    if [ -z "$SRC" ]; then
        echo "ERROR: tarball missing install_multiace.sh - wrong asset layout" >&2
        return 1
    fi
    if [ "$KEEP_WEB" -eq 1 ]; then
        INSTALL_WEB_FLAG=""
    elif [ -z "$INSTALL_WEB_FLAG" ] && [ -x /etc/init.d/S98multiace-web ]; then
        INSTALL_WEB_FLAG="--install-web"
    fi
    # A copy that stops half way (disk full) would leave modules of two
    # versions, and Klipper loads them at its next start.
    free="$(df -Pk "$EXTRAS_DIR" 2>/dev/null | awk 'NR == 2 { print int($4 / 1024) }')"
    case "$free" in
        ''|*[!0-9]*)
            refuse "the free space of the printer could not be read, nothing was changed"
            return 1 ;;
    esac
    if [ "$free" -lt "$NEED_MB" ]; then
        refuse "not enough free space: $free MB, needed: $NEED_MB MB, nothing was changed"
        return 1
    fi
    backup_files > "$TMP/backup.list"
    # one path per line, none contains a space
    if ! (umask 077; cd / && tar -czf "$TMP/before.tar.gz" $(cat "$TMP/backup.list")) \
       || ! tar -tzf "$TMP/before.tar.gz" >/dev/null 2>&1; then
        refuse "the backup of the installed version could not be written, nothing was changed"
        return 1
    fi
    echo "STATUS: applying install_multiace.sh $INSTALL_WEB_FLAG"
    if ! bash "$SRC/install_multiace.sh" $INSTALL_WEB_FLAG; then
        if tar -xzf "$TMP/before.tar.gz" -C /; then
            refuse "the update failed, the previous version is restored"
        else
            trap - EXIT
            refuse "the update failed and the previous version could not be restored completely. Do not print. Run the install line over SSH, or unpack $TMP/before.tar.gz at /"
        fi
        return 1
    fi
    if restart_klipper_service; then
        echo "STATUS: klipper_restarted"
        echo "INFO: Update installed. Klipper restarted with the new code."
        if restart_due; then
            echo "STATUS: please_reboot_printer"
            echo "INFO: The printer itself still has to be restarted to finish the installation. Do this when it is idle."
        fi
    else
        echo "STATUS: please_reboot_printer"
        echo "INFO: Update installed. Please restart the printer when it is idle for the new code to take effect."
    fi
    echo "STATUS: done from=$CUR to=$LATEST"
}
# The apply path replaces THIS file (install_multiace.sh ships a new copy)
# while it is still running. bash reads a script as it executes it, so
# anything left to read after that point comes from the NEW file at the
# old byte offset (HW 2026-10-10: "shift count out of range", "syntax
# error near ';;'" after a successful 1.25b -> 1.26b update). Everything is
# therefore parsed into one function before it runs, and the last line is
# a single brace group, so nothing is read from disk after the dispatch.
main() {
    case "${1:-check}" in
        check)
            shift; cmd_check "$@" ;;
        assets)
            shift; cmd_assets "$@" ;;
        apply)
            shift; cmd_apply "$@" ;;
        -h|--help|help)
            sed -n '/^# Usage:/,/^$/p' "$0" | sed 's/^#//; s/^ //'
            ;;
        *)
            echo "ERROR: unknown command: $1" >&2
            echo "Run with --help for usage." >&2
            return 2
            ;;
    esac
}
{ main "$@"; exit $?; }
