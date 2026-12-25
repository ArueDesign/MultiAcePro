#!/bin/bash
# build.sh [folder] : builds dist/screen.tar.gz from the public HelixScreen source and this folder.
# Needs git, Docker, python3 and about 12 GB of space. J=2 runs fewer jobs at once, MEM=8g limits the memory.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); W=${1:-$HERE/build}; HX=$W/helixscreen; mkdir -p "$W/ccache" "$HERE/dist"
BASE=$(awk '$1 == "helixscreen" {print $2}' "$HERE/BASE"); IMG=helixscreen/toolchain-snapmaker-u1; export SOURCE_DATE_EPOCH=1798156800
if [ ! -e "$HX/.mp-ready" ]; then
  [ -d "$HX/.git" ] || git clone --filter=blob:none --no-checkout https://github.com/prestonbrown/helixscreen "$HX"
  git -C "$HX" checkout -q "$BASE"; git -C "$HX" submodule update --init --jobs 4
  # exactly the submodules of the original build
  awk '$1 ~ /^lib\// {print $1, $2}' "$HERE/BASE" | while read -r p h; do [ "$(git -C "$HX/$p" rev-parse HEAD)" = "$h" ] || { echo "$p is not at $h"; exit 1; }; done
  git -C "$HX" apply --whitespace=nowarn "$HERE/changes.patch"; cp -R "$HERE/files/." "$HX/"
  touch "$HX/.mp-ready"
fi
docker image inspect "$IMG" >/dev/null 2>&1 || docker build --platform linux/arm64 -t "$IMG" -f "$HX/docker/Dockerfile.snapmaker-u1" "$HX/docker"
run() { docker run --rm --init ${MEM:+--memory $MEM} --user "$(id -u):$(id -g)" -e SKIP_COMPILE_COMMANDS=1 -e SOURCE_DATE_EPOCH -e HELIX_GIT_HASH="${BASE:0:9}" -e CCACHE_DIR=/ccache -v "$HX":/src -v "$W/ccache":/ccache -v "$HERE":/mp:ro -v "$W":/out -w /src "$IMG" "$@"; }
run make PLATFORM_TARGET=snapmaker-u1 SKIP_OPTIONAL_DEPS=1 ENABLE_REMOTE_CONTROL=no ENABLE_DIAGNOSTIC_UPLOADS=no ENABLE_MOCKS=no -j"${J:-8}" > "$W/build.log" 2>&1 || { tail -n 20 "$W/build.log"; exit 1; }
run aarch64-linux-gnu-gcc -shared -fPIC -O2 -s -Wall -o /out/stockshim.so /mp/stockshim.c -ldl
S=$(mktemp -d)/stage; "$HERE/tools/pack.sh" "$HX" "$W/stockshim.so" "$HERE/dist/screen.tar.gz" "$S"
