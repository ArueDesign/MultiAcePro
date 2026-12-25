#!/bin/sh
# Runs dist/screen.sh with dist/screen.tar.gz in BusyBox against pretend printers in a folder. In a container as root:
#   docker run --rm -v "$PWD":/w:ro <aarch64 debian with busybox and python3> sh /w/tests/screen-test.sh
[ -x /bb/busybox ] && cp /bb/busybox /usr/local/bin/busybox && export PATH=/usr/local/bin:$PATH
busybox | head -n 1
set -u; T=/tmp/t; BB=/tmp/bb; mkdir -p $BB; busybox --install -s $BB; export PATH=$BB:/usr/local/bin:/usr/bin:/bin; ln -sf "$(command -v /usr/bin/python3)" $BB/python3
bad=0; ok() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "BAD  $1: got [$2] want [$3]"; bad=1; fi; }
P=/w/dist/screen.tar.gz; S="busybox sh /tmp/screen.sh"
# the pretend original program and a list that knows it
printf '#!/bin/sh\n' > /tmp/gui; chmod +x /tmp/gui; H=$(sha256sum /tmp/gui | cut -d' ' -f1); sed "s/^TESTED=\"[0-9a-f]*/TESTED=\"$H/" /w/dist/screen.sh > /tmp/screen.sh
new() { # new <name>: a printer that never saw another screen
  export SCREEN_ROOT=$T/$1; R=$SCREEN_ROOT; mkdir -p $R/oem/printer_data/config/extended $R/etc/hooks/lmd.d $R/overlay/usr/bin $R/userdata $R/var/lib
  cp /tmp/gui $R/overlay/usr/bin/gui; : > $R/etc/hooks/lmd.d/30-helixscreen.sh; echo 480x320 > $R/fb-size
  printf 'ctrl_interface=x\nnetwork={\nssid="now"\n}\n' > $R/etc/wpa_supplicant.conf
  printf '[camera]\nusb: none\n\n[components]\n# Touchscreen GUI: snapmaker, helixscreen\n# gui: snapmaker\n\n[web]\nfrontend: fluidd\n' > $R/oem/printer_data/config/extended/extended2.cfg; chown 1000:1000 $R/oem/printer_data/config/extended/extended2.cfg; chmod 640 $R/oem/printer_data/config/extended/extended2.cfg; }
C=oem/printer_data/config/extended/extended2.cfg; W=oem/printer_data/gui/wpa_supplicant.conf; SE=oem/printer_data/config/extended/helixscreen
tree() { (cd $R && find . \( -type f -o -type l \) | sort | while read -r f; do echo "$f $(stat -c '%a %u' "$f") $([ -L "$f" ] && readlink "$f" || sha256sum < "$f")"; done); }

new fresh; tree > /tmp/a
ok "status, nothing there" "$($S status)" none
$S check >/dev/null; ok "check" $? 0; tree | cmp -s - /tmp/a; ok "check changes nothing" $? 0
$S install $P > /tmp/o; ok "install" $? 0; cat /tmp/o
ok "status after" "$($S status)" "installed 1.0.0"; ok "gui line" "$(grep -n '^gui:' $R/$C)" "7:gui: helixscreen"
ok "firmware reads it" "$(python3 /w/tests/extended-config.py get $R/$C components gui none)" helixscreen
ok "owner and mode kept" "$(stat -c '%u %a' $R/$C)" "1000 640"; ok "link" "$(readlink $R/oem/apps/helixscreen/latest)" mp-1.0.0
ok "no leftovers" "$(ls -A $R/oem/apps/helixscreen $R/oem/apps | grep -cE '\.new|safe|old|\.latest')" 0
tree | grep -v before-mp > /tmp/b; $S install $P >/dev/null; ok "install again" $? 0; tree | grep -v before-mp | cmp -s - /tmp/b; ok "same state after it" $? 0
# our screen ran: settings, cache and Wi-Fi file appeared
mkdir -p $R/$SE $R/userdata/helixscreen/cache $R/var/lib/helixscreen $R/oem/printer_data/gui; echo '{}' > $R/$SE/settings.json; echo x > $R/var/lib/helixscreen/settings.json.backup; echo c > $R/userdata/helixscreen/cache/c; cp $R/etc/wpa_supplicant.conf $R/$W
$S remove > /tmp/o; ok "remove" $? 0; cat /tmp/o
ok "status none again" "$($S status)" none; ok "gui is snapmaker" "$(python3 /w/tests/extended-config.py get $R/$C components gui none)" snapmaker
tree | grep -v $C > /tmp/c; grep -v $C /tmp/a | cmp -s - /tmp/c; ok "everything else as before" $? 0
$S remove | grep -q "not installed"; ok "remove twice" $? 0

new used # had HelixScreen settings, an old Wi-Fi file, no components section
printf '[web]\r\nfrontend: fluidd\r\n' > $R/$C; mkdir -p $R/$SE/themes $R/oem/printer_data/gui; echo '{"mine":1}' > $R/$SE/settings.json; echo old > $R/$W; tree > /tmp/a
$S install $P >/dev/null; ok "install, no [components]" "$(python3 /w/tests/extended-config.py get $R/$C components gui none)" helixscreen
ok "Wi-Fi in use taken over" "$(grep -c now $R/$W)" 1; echo '{"other":1}' > $R/$SE/settings.json; $S remove >/dev/null
ok "settings back" "$(cat $R/$SE/settings.json)" '{"mine":1}'; ok "Wi-Fi file back" "$(cat $R/$W)" old
$S install $P >/dev/null; echo newer > $R/$W; $S remove | grep -q "stay as they are"; ok "newer Wi-Fi stays" "$? $(cat $R/$W)" "0 newer"

new other # someone else's HelixScreen
mkdir -p $R/oem/apps/helixscreen/helixscreen-1.1.5/bin; echo x > $R/oem/apps/helixscreen/helixscreen-1.1.5/bin/helix-screen; chmod +x $R/oem/apps/helixscreen/helixscreen-1.1.5/bin/helix-screen; ln -s helixscreen-1.1.5 $R/oem/apps/helixscreen/latest; sed -i 's/^# gui: snapmaker/gui: helixscreen/' $R/$C; tree > /tmp/a
ok "status other" "$($S status)" other; $S install $P >/dev/null; ok "refused" $? 6; tree | cmp -s - /tmp/a; ok "untouched" $? 0
$S remove >/dev/null; tree | cmp -s - /tmp/a; ok "remove leaves it alone" $? 0
$S install $P --force >/dev/null; ok "forced" "$? $($S status)" "0 installed 1.0.0"; $S remove >/dev/null; ok "theirs is back" "$(readlink $R/oem/apps/helixscreen/latest)" helixscreen-1.1.5

new backup # a settings backup from the time with our screen is put back after a remove
$S install $P >/dev/null; cp -p $R/$C /tmp/withours; $S remove >/dev/null; cp -p /tmp/withours $R/$C
ok "setting without a program: none" "$($S status)" none; $S remove > /tmp/o; ok "remove sets it back" "$? $(python3 /w/tests/extended-config.py get $R/$C components gui none) $(wc -l < /tmp/o | tr -d ' ')" "0 snapmaker 1"; cat /tmp/o
cp -p /tmp/withours $R/$C; $S install $P >/dev/null; ok "install works then" "$? $($S status)" "0 installed 1.0.0"; $S remove >/dev/null
for l in helixscreen-1.1.5 mp-1.0.0; do cp -p /tmp/withours $R/$C; mkdir -p $R/oem/apps/helixscreen; ln -s $l $R/oem/apps/helixscreen/latest; ok "link to nowhere ($l): none" "$($S status)" none
$S install $P >/dev/null; ok "install over it" "$? $($S status)" "0 installed 1.0.0"; $S remove >/dev/null; ok "remove after it" "$? $($S status) $(grep -c '^gui: snapmaker' $R/$C)" "0 none 1"; rm -f $R/oem/apps/helixscreen/latest; done
mkdir -p $R/oem/apps/helixscreen/x/bin; ln -s x $R/oem/apps/helixscreen/latest; echo x > $R/oem/apps/helixscreen/x/bin/helix-screen; ok "a program that cannot run: none" "$($S status)" none; chmod +x $R/oem/apps/helixscreen/x/bin/helix-screen; ok "one that can: other" "$($S status)" other

for f in helixscreen-settings helixscreen-state helixscreen-cache wpa-gui.conf; do new "full-$f" # no room to put one of them back
mkdir -p $R/$SE $R/var/lib/helixscreen $R/userdata/helixscreen $R/oem/printer_data/gui; for d in $R/$SE $R/var/lib/helixscreen $R/userdata/helixscreen; do echo mine > $d/s; done; echo old > $R/$W; tree | grep -v $C > /tmp/a
$S install $P >/dev/null; for d in $R/$SE $R/var/lib/helixscreen $R/userdata/helixscreen; do echo later > $d/s; done
# cp writes a part and fails, as on a full disk
sed "s#^set -u#set -u; cp() { case \"\$2\" in */before-mp/$f) mkdir -p \"\$3\" 2>/dev/null; return 1 ;; esac; command cp \"\$@\"; }#" /tmp/screen.sh > /tmp/s4.sh; K=$R/oem/apps/before-mp; (cd $K && find . -type f | sort | xargs sha256sum) > /tmp/k
busybox sh /tmp/s4.sh remove > /tmp/o; ok "$f does not fit: exit" $? 1; grep -q "/oem/apps/before-mp" /tmp/o; ok "names the folder" $? 0; (cd $K && find . -type f | sort | xargs sha256sum) | cmp -s - /tmp/k; ok "the saved copy is whole" $? 0
ok "Snapmaker's screen is on" "$(python3 /w/tests/extended-config.py get $R/$C components gui none) $(find $R -name '*.mp-new' | wc -l | tr -d ' ')" "snapmaker 0"
$S remove >/dev/null; ok "second remove" $? 0; tree | grep -v $C | cmp -s - /tmp/a; ok "all back as before" $? 0; done; cat /tmp/o

new broken; tree > /tmp/a; same() { ok "$1: exit" $2 1; tree | cmp -s - /tmp/a; ok "$1: as before" $? 0; }
head -c 5000000 $P > /tmp/cut.tgz; $S install /tmp/cut.tgz >/dev/null; same "cut archive" $?
echo hello > /tmp/no.tgz; $S install /tmp/no.tgz >/dev/null; same "no archive" $?
mkdir -p /tmp/z/bin; printf '#!/bin/sh\necho lib missing\nexit 127\n' > /tmp/z/bin/helix-screen; chmod +x /tmp/z/bin/helix-screen; : > /tmp/z/bin/stockshim.so; echo 9.9 > /tmp/z/VERSION; tar -czf /tmp/z.tgz -C /tmp/z .; $S install /tmp/z.tgz > /tmp/o; same "program does not start" $?; cat /tmp/o
sed 's/^gui_set() {/gui_set() { return 1;/' /tmp/screen.sh > /tmp/s2.sh; busybox sh /tmp/s2.sh install $P >/dev/null; same "last step fails" $?
$S install /tmp/none.tgz >/dev/null; ok "no file" $? 2
$S install $P >/dev/null; tree > /tmp/a; busybox sh /tmp/s2.sh install $P >/dev/null; same "last step fails, already installed" $?
$S install $P > /dev/null & p=$!; sleep 0.4; kill -TERM $p; wait $p; r=$?; tree | cmp -s - /tmp/a; ok "stopped half way (exit $r): as before" $? 0

new refuse; echo 800x480 > $R/fb-size; $S check > /tmp/o; ok "other screen size" $? 5; cat /tmp/o; echo 480x320 > $R/fb-size
echo "# x" >> $R/overlay/usr/bin/gui; $S check > /tmp/o; ok "unknown original program" $? 5; cat /tmp/o; $S install $P >/dev/null; ok "install refuses too" $? 5; $S install $P --untested >/dev/null; ok "allowed with --untested" $? 0
ok "status: on, allowed by hand" "$($S status)" "installed 1.0.0"
echo "# y" >> $R/overlay/usr/bin/gui; ok "status after a firmware update: off" "$($S status)" "installed 1.0.0 (off)"
new quiet; $S check <&- > /tmp/o; ok "stdin closed" $? 0; $S install $P <&- > /tmp/o 2>/tmp/e; ok "install, stdin closed" $? 0; ok "one line, no errors" "$(wc -l < /tmp/o | tr -d ' ') $(wc -c < /tmp/e | tr -d ' ')" "1 0"; $S remove <&- > /tmp/o 2>/tmp/e; ok "remove, stdin closed" "$? $(wc -c < /tmp/e | tr -d ' ')" "0 0"
rm $R/etc/hooks/lmd.d/30-helixscreen.sh; $S check > /tmp/o; ok "other firmware" $? 5; cat /tmp/o
sed 's/^NEED_MB=120/NEED_MB=99999999/' /tmp/screen.sh > /tmp/s3.sh; new full; busybox sh /tmp/s3.sh check > /tmp/o; ok "no space" $? 5; cat /tmp/o
new real; sed -i "s#x#x#" /dev/null; cp /w/dist/screen.sh /tmp/r.sh; busybox sh /tmp/r.sh check >/dev/null; ok "real list refuses the pretend program" $? 5
busybox sh /tmp/r.sh > /tmp/o; ok "help" $? 2; cat /tmp/o
[ $bad = 0 ] && echo "ALL GOOD" || echo "SOMETHING IS BAD"
