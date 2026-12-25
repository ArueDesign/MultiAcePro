#!/bin/sh
# MultiAce Pro screen for the Snapmaker U1. Runs on the printer, as root.
# https://github.com/ArueDesign/MultiAcePro (GPL-3.0)
#
#   screen.sh check                     can it be installed here? 0 = yes, 5 = no, with the reason
#   screen.sh install FILE [--force] [--untested]
#   screen.sh remove
#   screen.sh status                    none | installed VERSION | installed VERSION (off) | other
#
# --force     replace the HelixScreen of someone else (it stays on the printer, "remove" brings it back)
# --untested  allow a version of Snapmaker's screen program that nobody tried with this screen
#
# Nothing here restarts the printer or looks at whether it prints: the caller
# does both. The screen changes at the next restart.
#
# Exit codes: 0 done, 1 failed (after "install" everything is as before, after
# "remove" the text says what is left: run it again), 2 wrong use, 5 this printer
# cannot take it, 6 someone else's HelixScreen is installed.

set -u

R="${SCREEN_ROOT:-}" # only the tests set this: a pretend printer in a folder
CFG="$R/oem/printer_data/config/extended/extended2.cfg"
SET="$R/oem/printer_data/config/extended/helixscreen"
WPA="$R/oem/printer_data/gui/wpa_supplicant.conf"
APPS="$R/oem/apps/helixscreen"
KEEP="$R/oem/apps/before-mp" # what was there before the first install
CACHE="$R/userdata/helixscreen"
STATE="$R/var/lib/helixscreen"
HOOK="$R/etc/hooks/lmd.d/30-helixscreen.sh"
NEED_MB=120 # the new copy beside the old one, and some room

# Snapmaker's own screen programs (sha256) whose pages were opened one by one
# with this screen. Each line: sum, then the firmware it came with.
# pack.sh copies the list into the package as known-programs.txt. With any other
# program the screen starts Snapmaker's in its own place.
TESTED="bd2d80e9084c6709161fd9ca4130f06c57e89b00ffa596bc6c5706c4f1aebda4 2.0.0-paxx12-24
fe4f383c6964e1bb6401685163607aa7ad48361bfaf42a7b31b4c7d95bc32159 2.1.2-paxx12-25"

say() { echo "$*"; }
no() { say "Cannot be installed here: $*"; exit 5; }
sum() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# The only place that deletes a folder. It takes the paths of this screen and
# nothing else, whatever a variable holds.
drop() {
    case "${1:-}" in
        *..*) return 1 ;;
        "$R"/oem/apps/helixscreen/mp-?* | "$R"/oem/apps/helixscreen/.new.?* | "$R"/oem/apps/helixscreen/.latest) ;;
        "$R"/oem/apps/before-mp | "$R"/oem/apps/before-mp/?* | "$R"/oem/apps/.mp-safe.?*) ;;
        "$SET" | "$SET.mp-new" | "$STATE" | "$STATE.mp-new" | "$CACHE" | "$CACHE.mp-new") ;;
        "$WPA" | "$WPA.mp-new") ;;
        *) return 1 ;;
    esac
    rm -rf -- "${1:?}"
}

# The untouched program: the firmware hook may have mounted a screen over /usr/bin/gui.
original() {
    for _f in "$R/overlay/usr/bin/gui" "$R/usr/bin/gui"; do
        [ -x "$_f" ] && { echo "$_f"; return 0; }
    done
    return 1
}

ours() { [ -e "$1/bin/stockshim.so" ] && [ -x "$1/bin/helix-screen" ]; }

# Someone else's, and it can start. A setting or a link that leads nowhere is not one.
theirs() { ! ours "$1" && [ -f "$1/bin/helix-screen" ] && [ -x "$1/bin/helix-screen" ]; }

version_of() { # of a folder of ours
    if [ -s "$1/VERSION" ]; then head -n 1 "$1/VERSION"; else basename "$(readlink -f "$1")"; fi
}

gui_now() { # snapmaker unless the file says something else
    _g=$(awk '
        /^[ \t]*\[/ { on = ($0 ~ /^[ \t]*\[[ \t]*components[ \t]*\]/) }
        on && /^[ \t]*gui[ \t]*[:=]/ { sub(/^[^:=]*[:=][ \t]*/, ""); sub(/[ \t\r]*$/, ""); print; exit }' "$CFG" 2>/dev/null)
    echo "${_g:-snapmaker}"
}

# Changes or adds that one line. Everything else, owner and mode stay.
gui_set() {
    _t="$CFG.mp-new"
    cp -p "$CFG" "$_t" || return 1
    awk -v v="$1" '
        function add() { if (on && !done) { print "gui: " v; done = 1 } }
        /^[ \t]*\[/ { add(); on = ($0 ~ /^[ \t]*\[[ \t]*components[ \t]*\]/) }
        on && /^[ \t\r]*$/ { add() }
        on && /^[ \t]*gui[ \t]*[:=]/ { if (!done) print "gui: " v; done = 1; next }
        { print }
        END { add(); if (!done) print "\n[components]\ngui: " v }' "$CFG" > "$_t" &&
        [ -s "$_t" ] && mv -f "$_t" "$CFG" && [ "$(gui_now)" = "$1" ] && return 0
    rm -f "$_t"
    return 1
}

screen_size() {
    if [ -n "$R" ]; then cat "$R/fb-size" 2>/dev/null; return; fi
    python3 - <<'PY' 2>/dev/null
import array, fcntl
b = array.array("I", [0] * 40)
with open("/dev/fb0", "rb") as f:
    fcntl.ioctl(f, 0x4600, b)
print("%dx%d" % (b[0], b[1]))
PY
}

status() {
    if ours "$APPS/latest"; then
        if [ "$(gui_now)" = helixscreen ] &&
            { [ ! -f "$APPS/latest/known-programs.txt" ] || grep -q "^$(sum "$(original)") " "$APPS/latest/known-programs.txt"; }; then
            say "installed $(version_of "$APPS/latest")"
        else
            say "installed $(version_of "$APPS/latest") (off)"
        fi
    elif theirs "$APPS/latest"; then
        say other
    else
        say none
    fi
}

check() {
    [ -n "$R" ] || [ "$(id -u)" = 0 ] || no "this needs the user root."
    [ "$(uname -m)" = aarch64 ] || no "this is not a Snapmaker U1 (processor $(uname -m))."
    for _c in python3 awk tar sha256sum; do
        command -v "$_c" >/dev/null 2>&1 || no "the command $_c is missing."
    done
    [ -f "$CFG" ] && [ -f "$HOOK" ] ||
        no "it needs the extended firmware of paxx12 with the setting \"Touchscreen GUI\". This firmware does not have it."
    _s=$(screen_size)
    [ "$_s" = 480x320 ] || no "the screen is ${_s:-of unknown size}, this one is made for 480x320."
    _m=$(df -Pm "$R/oem" 2>/dev/null | awk 'NR == 2 { print $4 }')
    [ "${_m:-0}" -ge "$NEED_MB" ] || no "not enough space: ${_m:-0} MB free in /oem, $NEED_MB MB needed."
    _o=$(original) || no "Snapmaker's own screen program was not found. This screen opens its pages."
    _h=$(sum "$_o")
    if ! echo "$TESTED" | grep -q "^$_h "; then
        _v=$(echo "$TESTED" | cut -d' ' -f2- | tr '\n' ',' | sed 's/,$//; s/,/, /g')
        [ "$UNTESTED" = yes ] ||
            no "Snapmaker's screen program is a version nobody tried with this screen. Its Control, Files and Settings pages could open in the wrong place. Tried with firmware: $_v. The option --untested allows it anyway."
        say "Warning: Snapmaker's screen program is an untested version. Tried with firmware: $_v."
    fi
    return 0
}

# Saves $1 under the name $2, or notes that it was not there. Only the first time.
keep() {
    if [ -e "$KEEP/$2" ] || [ -e "$KEEP/$2.none" ]; then return 0; fi
    if [ -e "$1" ]; then
        drop "$KEEP/$2.tmp" && cp -rp "$1" "$KEEP/$2.tmp" && mv "$KEEP/$2.tmp" "$KEEP/$2"
    else
        : > "$KEEP/$2.none"
    fi
}

# Puts it back. Something nobody noted stays as it is.
give_back() {
    if [ -e "$KEEP/$2" ]; then
        mkdir -p "$(dirname "$1")" && drop "$1.mp-new" && cp -rp "$KEEP/$2" "$1.mp-new" &&
            drop "$1" && mv "$1.mp-new" "$1" && return 0
        drop "$1.mp-new"
        return 1
    elif [ -e "$KEEP/$2.none" ]; then
        drop "$1"
    fi
}

undo_install() { # called on every way out of an install that did not finish
    trap - EXIT INT TERM HUP
    drop "$WORK"
    if [ -f "$SAFE/cfg" ]; then cp -p "$SAFE/cfg" "$CFG.mp-new" && mv -f "$CFG.mp-new" "$CFG"; fi
    if [ -f "$SAFE/wpa" ]; then cp -p "$SAFE/wpa" "$WPA.mp-new" && mv -f "$WPA.mp-new" "$WPA"; fi
    if [ -n "$PLACED" ]; then
        drop "$PLACED"
        [ -d "$PLACED.old" ] && mv "$PLACED.old" "$PLACED"
    fi
    if [ -n "$LINKED" ]; then
        rm -f "$APPS/latest"
        [ -n "$LINK_WAS" ] && ln -s "$LINK_WAS" "$APPS/latest"
    fi
    [ -n "$NEW_KEEP" ] && drop "$KEEP"
    [ -n "$NEW_APPS" ] && rmdir "$APPS" 2>/dev/null
    drop "$SAFE"
    sync
    say "The screen was not installed. Everything is as before."
    exit 1
}

stop() { say "Failed: $*"; exit 1; }

wifi_in_use() { # the file the running wpa_supplicant was started with
    if [ -n "$R" ]; then
        [ -f "$R/etc/wpa_supplicant.conf" ] && echo "$R/etc/wpa_supplicant.conf"
        return
    fi
    for _p in $(pidof wpa_supplicant 2>/dev/null); do
        _c=$(tr '\0' '\n' < "/proc/$_p/cmdline" | awk 'p { print; exit } /^-c./ { print substr($0, 3); exit } $0 == "-c" { p = 1 }')
        if [ -f "$_c" ] && grep -q 'network=' "$_c"; then echo "$_c"; return; fi
    done
}

do_install() {
    [ -s "$FILE" ] || { say "File not found: ${FILE:-(none given)}"; exit 2; }
    check
    if [ "$(status)" = other ] && [ "$FORCE" != yes ]; then
        say "Another HelixScreen is installed on this printer. It was not touched. The option --force replaces it, \"remove\" brings it back."
        exit 6
    fi

    PLACED='' LINKED='' NEW_KEEP='' NEW_APPS=''
    WORK="$APPS/.new.$$" SAFE="$R/oem/apps/.mp-safe.$$"
    LINK_WAS=$(readlink "$APPS/latest" 2>/dev/null)
    trap undo_install EXIT
    trap 'exit 1' INT TERM HUP
    [ -d "$APPS" ] || NEW_APPS=yes
    [ -d "$KEEP" ] || NEW_KEEP=yes
    mkdir -p "$SAFE" "$APPS" "$KEEP" && chmod 700 "$SAFE" "$KEEP" || stop "no folder could be made in /oem/apps."
    cp -p "$CFG" "$SAFE/cfg" || stop "the settings file could not be copied."
    [ ! -f "$WPA" ] || cp -p "$WPA" "$SAFE/wpa" || stop "the Wi-Fi file could not be copied."

    # Unpack beside the running one and try it there.
    mkdir "$WORK" || stop "no folder could be made in /oem/apps."
    tar -tzf "$FILE" > "$SAFE/list" 2>/dev/null || stop "the archive is damaged."
    ! grep -qE '^/|(^|/)\.\.(/|$)' "$SAFE/list" || stop "the archive holds paths that do not belong there."
    tar -xzf "$FILE" -C "$WORK" 2>/dev/null || stop "the archive could not be unpacked."
    ours "$WORK" && [ -s "$WORK/VERSION" ] || stop "this is not a MultiAce Pro screen archive."
    _h=$(sum "$(original)") # allowed with --untested: the screen has to know it too
    grep -q "^$_h " "$WORK/known-programs.txt" 2>/dev/null || echo "$_h allowed by hand" >> "$WORK/known-programs.txt"
    _v=$(head -n 1 "$WORK/VERSION")
    case "$_v" in *[!0-9A-Za-z.-]* | .* | *..* | '') stop "the version in the archive is not readable." ;; esac
    [ -n "$R" ] || chown -R root:root "$WORK"
    _l=$("$WORK/bin/helix-screen" --version 2>&1) || stop "the program does not start here: $(echo "$_l" | head -n 2)"

    # What was there before, for "remove". Only the first install notes it.
    keep "$CFG" extended2.cfg && keep "$SET" helixscreen-settings && keep "$WPA" wpa-gui.conf &&
        keep "$STATE" helixscreen-state && keep "$CACHE" helixscreen-cache || stop "the state from before could not be saved."
    case "$LINK_WAS" in # a link of ours is not worth keeping, even a broken one
        '' | mp-*) ;;
        *) echo "$LINK_WAS" > "$KEEP/latest" || stop "the state from before could not be saved." ;;
    esac

    # The firmware starts Wi-Fi with this file as soon as another screen runs.
    # An old copy in it would lose the network: use the one in use right now.
    _w=$(wifi_in_use)
    if [ -n "$_w" ] && [ -f "$WPA" ] && ! cmp -s "$_w" "$WPA"; then
        cat "$_w" > "$WPA" || stop "the Wi-Fi file could not be written."
    fi
    if [ -n "$NEW_KEEP" ] && [ -f "$WPA" ]; then sum "$WPA" > "$KEEP/wpa-gui.sum"; fi

    # Put it in place.
    drop "$APPS/mp-$_v.old"
    [ ! -d "$APPS/mp-$_v" ] || mv "$APPS/mp-$_v" "$APPS/mp-$_v.old" || stop "the installed copy could not be moved."
    PLACED="$APPS/mp-$_v"
    mv "$WORK" "$PLACED" || stop "the new copy could not be moved."
    LINKED=yes
    drop "$APPS/.latest" && ln -s "mp-$_v" "$APPS/.latest" && rm -f "$APPS/latest" && mv "$APPS/.latest" "$APPS/latest" ||
        stop "the link to the new copy could not be made."
    ours "$APPS/latest" || stop "the new copy is not complete."
    gui_set helixscreen || stop "the setting for the screen could not be written."
    sync

    trap - EXIT INT TERM HUP
    drop "$SAFE"
    for _d in "$APPS"/mp-*; do # older copies of ours
        [ "$_d" = "$PLACED" ] || drop "$_d"
    done
    sync
    say "Installed: MultiAce Pro screen $_v. It appears at the next restart of the printer."
}

do_remove() {
    _fail="Failed: the setting for the screen could not be written. Nothing was changed."
    if ! ours "$APPS/latest" && [ ! -d "$KEEP" ] && ! ls -d "$APPS"/mp-* >/dev/null 2>&1; then
        # A settings backup can bring the line back after a remove.
        if [ "$(gui_now)" = helixscreen ] && [ "$(status)" != other ]; then
            gui_set snapmaker || { say "$_fail"; exit 1; }
            sync
            say "The MultiAce Pro screen is not installed. The setting for the screen is back on Snapmaker's."
        else
            say "The MultiAce Pro screen is not installed. Nothing was changed."
        fi
        return 0
    fi
    if [ "$(status)" != other ]; then
        gui_set snapmaker || { say "$_fail"; exit 1; }
    fi

    # The program goes first: that makes room for what is put back.
    case "$(readlink "$APPS/latest" 2>/dev/null)" in mp-*) rm -f "$APPS/latest" ;; esac
    for _d in "$APPS"/mp-* "$APPS"/.new.* "$APPS/.latest"; do
        drop "$_d"
    done

    _left=''
    # A network chosen since the install is worth more than the old file.
    if [ -f "$WPA" ] && [ "$(sum "$WPA")" = "$(cat "$KEEP/wpa-gui.sum" 2>/dev/null)" ]; then
        give_back "$WPA" wpa-gui.conf || _left=yes
    elif [ -e "$KEEP/wpa-gui.conf.none" ] && cmp -s "$WPA" "$R/etc/wpa_supplicant.conf"; then
        drop "$WPA" || _left=yes
    elif [ -f "$WPA" ] && ! cmp -s "$WPA" "$KEEP/wpa-gui.conf"; then
        say "The Wi-Fi settings changed since the install and stay as they are now."
    fi
    give_back "$SET" helixscreen-settings || _left=yes
    give_back "$STATE" helixscreen-state || _left=yes
    give_back "$CACHE" helixscreen-cache || _left=yes
    if [ -s "$KEEP/latest" ] && [ ! -e "$APPS/latest" ] && [ ! -L "$APPS/latest" ]; then
        mkdir -p "$APPS" && ln -s "$(cat "$KEEP/latest")" "$APPS/latest" || _left=yes
    fi
    sync
    if [ -n "$_left" ]; then # the only copy of it: never delete it then
        say "Failed: the settings from before the install could not all be put back (is the storage full?). They are safe in ${KEEP#"$R"}. Make room and run \"remove\" again."
        exit 1
    fi
    drop "$KEEP"
    rmdir "$APPS" 2>/dev/null
    sync
    say "Removed. Snapmaker's screen is back at the next restart of the printer."
}

FORCE=no UNTESTED=no FILE='' DO="${1:-}"
[ $# -eq 0 ] || shift
for _a in "$@"; do
    case "$_a" in
        --force) FORCE=yes ;;
        --untested) UNTESTED=yes ;;
        -*) say "Unknown option: $_a"; exit 2 ;;
        *) FILE="$_a" ;;
    esac
done
case "$DO" in
    check) check && say "This printer can take the MultiAce Pro screen." ;;
    install) do_install ;;
    remove) do_remove ;;
    status) status ;;
    *) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
