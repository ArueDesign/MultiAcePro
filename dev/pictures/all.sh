#!/bin/bash
# Makes every picture of README.md and docs/ again and puts it into docs/img.
# Needs Node with Playwright, Chrome, ffmpeg and the WebP tools (cwebp, img2webp).
set -euo pipefail
cd "$(dirname "$0")/../.."
work="$(mktemp -d)"; port="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
python3 dev/mock.py "$port" >"$work/mock.log" 2>&1 & mock=$!
trap 'kill "$mock" 2>/dev/null; wait "$mock" 2>/dev/null || true; rm -rf "$work"' EXIT
sleep 2
export MOCK_URL="http://127.0.0.1:$port/"
node dev/pictures/page.mjs "$work"
node dev/pictures/make.mjs "$work"
node dev/pictures/round.mjs "$work" 26 dashboard dashboard-dark new-tag set-up-spool tag-formats format-test ace-firmware
for n in dashboard dashboard-dark new-tag set-up-spool tag-formats format-test ace-firmware connection tags phone; do
    cwebp -quiet -q 84 "$work/$n.png" -o "docs/img/$n.webp"
done
cp "$work/social.png" docs/img/social-preview.png
node dev/pictures/film.mjs "$work/film"
mkdir "$work/cut"
node dev/pictures/round.mjs "$work" 14 mask:640x782
ffmpeg -loglevel error -i "$work/film/f%04d.png" -loop 1 -i "$work/mask.png" -filter_complex \
    "[0]crop=696:850:248:84,scale=640:782[a];[1]alphaextract[m];[a][m]alphamerge=shortest=1" "$work/cut/%04d.png"
img2webp -loop 0 -lossy -q 62 -m 6 -d 83 "$work"/cut/*.png -o docs/img/four-units.webp >/dev/null
ls -la docs/img
