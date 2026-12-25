#!/bin/sh
# Runs the installer tests, each case in its own container without network.
#   tests/install/run.sh [CASE...]
# Needs a running docker. MULTIACE_TEST_IMAGE names an image to use instead
# of building the Dockerfile (python3 3.11, bash, curl, wget, start-stop-daemon).
# MULTIACE_TEST_JOBS: cases at a time (12); more can run into their time limits.
# MULTIACE_TEST_LIMIT: seconds after which a case counts as failed (600).
set -u
HERE="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO="$(CDPATH='' cd -- "$HERE/../.." && pwd)"
docker info >/dev/null 2>&1 || { echo "docker is not running: installer tests cannot run" >&2; exit 1; }

IMAGE="${MULTIACE_TEST_IMAGE:-}"
if [ -z "$IMAGE" ]; then
    IMAGE="multiace-pro-install-test"
    docker build -q -t "$IMAGE" "$HERE" >/dev/null || exit 1
fi
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT

LIMIT=""
command -v timeout >/dev/null 2>&1 && LIMIT="timeout -k 10 ${MULTIACE_TEST_LIMIT:-600}"

# Two shells: the image's own tools, and busybox where the image has it.
CASES="${*:-$(python3 -I "$HERE/cases.py" --list)}"
n=0
for c in $CASES; do
    (
        $LIMIT docker run --rm --init --network none --entrypoint python3 --user 0 --workdir / \
            -e "MULTIACE_TEST_BUSYBOX=${MULTIACE_TEST_BUSYBOX:-}" \
            -v "$REPO:/src:ro" ${MULTIACE_TEST_DOCKER_ARGS:-} \
            "$IMAGE" -I -u /src/tests/install/cases.py "$c" >"$OUT/$c.log" 2>&1
        rc=$?
        [ $rc -lt 124 ] || echo "the case did not end in time (code $rc)" >>"$OUT/$c.log"
        echo $rc >"$OUT/$c.rc"
    ) &
    n=$((n + 1))
    [ $((n % ${MULTIACE_TEST_JOBS:-12})) -ne 0 ] || wait
done
wait
bad=0
for c in $CASES; do
    if [ "$(cat "$OUT/$c.rc")" = 0 ]; then
        echo "ok    $c"
    else
        echo "FAIL  $c"; sed 's/^/      /' "$OUT/$c.log"; bad=1
    fi
done
exit $bad
