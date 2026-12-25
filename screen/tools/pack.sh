#!/bin/bash
# pack.sh <built HelixScreen folder> <stockshim.so> <out.tar.gz> [stage folder]
# Makes the package for the printer: only what the screen opens. The same input gives the same archive.
set -euo pipefail
HX=$(cd "$1" && pwd); SHIM=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); OUT=$(cd "$(dirname "$3")" && pwd)/$(basename "$3")
HERE=$(cd "$(dirname "$0")" && pwd); S=${4:-$(mktemp -d)/stage}; PY=${PYTHON:-python3}; V=$(cat "$HERE/VERSION")
[ ! -e "$S" ] || { echo "$S exists: name a new folder"; exit 1; }
mkdir -p "$S"/{bin,assets/fonts/cjk/{filename,hangul},assets/images/{multiace,toolheads},assets/config/{presets,print_start_profiles,themes/defaults},licenses/third_party}
cp "$HX/build/snapmaker-u1/bin/helix-screen" "$SHIM" "$S/bin/"
cd "$HX"
cp -R ui_xml "$S/"; [ ! -d "$S/ui_xml/translations" ] || find "$S/ui_xml/translations" -type f -delete   # the pages are in English
$PY scripts/minify_xml_tree.py "$S/ui_xml" >/dev/null
cp -R assets/zoneinfo "$S/assets/"; cp assets/filaments.json "$S/assets/"
cp assets/config/{default_layout.json,helix_macros.cfg,printer_database.json,printing_tips.json} "$S/assets/config/"
cp -R assets/config/layout_templates "$S/assets/config/"
cp assets/config/presets/snapmaker_u1.json "$S/assets/config/presets/"; cp assets/config/print_start_profiles/snapmaker_u1.json "$S/assets/config/print_start_profiles/"
cp assets/config/themes/defaults/{multiace,helixscreen}.json "$S/assets/config/themes/defaults/"
cp assets/images/multiace/*.mpi "$S/assets/images/multiace/"
# upstream pages that stay hidden still open these three; the printer picture is an empty 1x1 one
cp assets/images/benchy_thumbnail_white.png "$S/assets/images/"
mkdir -p "$S/assets/images/toolheads/snapmaker_u1" "$S/assets/images/printers"; cp assets/images/toolheads/snapmaker_u1/path*.png "$S/assets/images/toolheads/snapmaker_u1/"
echo iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQABpfZFQAAAAABJRU5ErkJggg== | base64 -d > "$S/assets/images/printers/generic-corexy.png"
# letters for Chinese, Japanese and Korean file names, in the sizes the pages use
for n in 12 14 16 18; do cp assets/fonts/cjk/noto_sans_cjk_$n.bin "$S/assets/fonts/cjk/"; cp assets/fonts/cjk/filename/noto_sans_cjk_filename_$n.bin "$S/assets/fonts/cjk/filename/"; cp assets/fonts/cjk/hangul/noto_sans_hangul_$n.bin "$S/assets/fonts/cjk/hangul/"; done
cp LICENSE LICENSE-EXCEPTIONS.md COPYRIGHT "$S/licenses/"; cp -R third_party_licenses/. "$S/licenses/third_party/"; cp assets/fonts/{OFL,Apache}-*.txt "$S/licenses/third_party/"
for d in glm helix-xml libhv libjpeg-turbo libnl libyuv lv_markdown lvgl minilzo mldsa-native monocypher quirc slhdsa-c spdlog wpa_supplicant; do
  f=$(find lib/$d -maxdepth 1 \( -iname 'licen[sc]e*' -o -iname 'copying*' \) -type f | sort | head -n 1); [ -n "$f" ]; cp "$f" "$S/licenses/third_party/$d.txt"
done
for f in lib/lvgl/src/libs/*/LICENSE*; do cp "$f" "$S/licenses/third_party/lvgl-$(basename "$(dirname "$f")").txt"; done
awk '/^\* Copyright/,/SOFTWARE OR THE USE/' lib/lua/lua.h > "$S/licenses/third_party/lua.txt"; [ -s "$S/licenses/third_party/lua.txt" ]
cp lib/spdlog/include/spdlog/fmt/bundled/fmt.license.rst "$S/licenses/third_party/fmt.txt"; for f in mdns/mdns.h stb/stb_image.h tinfl/tinfl_copy.h; do { head -n 12 "lib/$f"; echo ...; tail -n 45 "lib/$f"; } > "$S/licenses/third_party/$(dirname "$f").txt"; done
cp "$HERE/../licenses/"* "$S/licenses/third_party/"
cp "$HERE/../LICENSES.md" "$S/licenses/README.md"
echo "$V" > "$S/VERSION"
# screen.sh keeps the list of tested Snapmaker programs. In the repository it is multiace/screen/screen.sh.
I=; for f in "$HERE/../screen.sh" "$HERE/../../multiace/screen/screen.sh" "$HERE/../dist/screen.sh"; do [ ! -f "$f" ] || { I=$f; break; }; done
[ -n "$I" ] || { echo "screen.sh was not found"; exit 1; }
sed -n '/^TESTED="/,/"$/p' "$I" | sed 's/^TESTED="//; s/"$//' > "$S/known-programs.txt"; [ "$(grep -cE '^[0-9a-f]{64} ' "$S/known-programs.txt")" -ge 2 ]
find "$S" \( -name .DS_Store -o -name '*.swp' \) -delete; find "$S" -type d -empty -delete
find "$S" -type d -exec chmod 755 {} +; find "$S" -type f -exec chmod 644 {} +; chmod 755 "$S"/bin/*
$PY - "$S" "$OUT" <<'PY'
import gzip,io,os,sys,tarfile
s,o=sys.argv[1:]; t=int(os.environ.get('SOURCE_DATE_EPOCH','1798156800')); b=io.BytesIO()
with tarfile.open(fileobj=b,mode='w',format=tarfile.GNU_FORMAT) as a:
    for r,ds,fs in os.walk(s):
        ds.sort()
        for n in sorted(ds)+sorted(fs):
            p=os.path.join(r,n); i=a.gettarinfo(p,'./'+os.path.relpath(p,s)); i.uid=i.gid=0; i.uname=i.gname='root'; i.mtime=t; i.pax_headers={}
            a.addfile(i,open(p,'rb') if i.isfile() else None)
with open(o,'wb') as f,gzip.GzipFile('',mode='wb',compresslevel=9,fileobj=f,mtime=0) as g: g.write(b.getvalue())
PY
du -sk "$S" | cut -f1; ls -l "$OUT" | awk '{print $5}'
[ "$I" -ef "$(dirname "$OUT")/screen.sh" ] || cp "$I" "$(dirname "$OUT")/screen.sh"   # beside it: the tests take both from there
