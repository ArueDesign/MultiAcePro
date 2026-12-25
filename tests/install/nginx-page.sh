#!/bin/sh
# The addresses of the page, with a real nginx. In a throw-away container as root:
#   docker run --rm -v "$PWD":/src:ro IMAGE-WITH-NGINX-PYTHON3-CURL sh /src/tests/install/nginx-page.sh
set -u
bad=0; T=$(mktemp -d); mkdir -p /var/cache/nginx /var/log/nginx
cat > "$T/back.py" <<'PY'
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        n = int(self.headers.get("Content-Length") or 0); b = ("%s %s %s" % (self.command, self.path, self.rfile.read(n).decode())).strip().encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    do_POST = do_GET
http.server.ThreadingHTTPServer(("127.0.0.1", 7126), H).serve_forever()
PY
server() { # server NAME FILE-WITH-LOCATIONS PORT
    cat > "$T/$1.conf" <<CONF
pid $T/$1.pid; error_log $T/$1.log; worker_processes 1;
events { worker_connections 64; }
http { access_log off; server { listen 127.0.0.1:$3;
    location = /auth_check { internal; return 200; }
$(cat "$2")
} }
CONF
    nginx -t -c "$T/$1.conf" 2>"$T/$1.test" || { cat "$T/$1.test"; bad=1; }
    nginx -c "$T/$1.conf" 2>/dev/null
}
is() { [ "$2" = "$3" ] && echo "ok    $1" || { echo "FAIL  $1: '$2', expected '$3'"; bad=1; }; }
python3 "$T/back.py" & P=$!
sleep 1
server dropin /src/multiace/web/deploy/multiace-web.nginx.conf 8081
U=http://127.0.0.1:8081
get() { curl -s -m 5 "$@"; }
to() { curl -s -m 5 -o /dev/null -w '%{http_code} ' "$1"; curl -s -m 5 -D - -o /dev/null "$1" | tr -d '\r' | awk 'tolower($1) == "location:" { printf "%s", $2 }'; }
is "the page" "$(get $U/multiacepro/)" "GET /"
is "its files" "$(get $U/multiacepro/app.js?v=1)" "GET /app.js?v=1"
is "its answers" "$(get $U/multiacepro/api/state)" "GET /api/state"
is "without the last /" "$(get -L $U/multiacepro)" "GET /"
is "the old page leads to the new one" "$(to "$U/multiace/")" "302 /multiacepro/"
is "also without the last /" "$(to "$U/multiace")" "302 /multiacepro/"
is "the small view in Fluidd too" "$(to "$U/multiace/?panel=1")" "302 /multiacepro/?panel=1"
is "programs: reading" "$(get $U/multiace/api/state)" "GET /api/state"
is "programs: sending" "$(get -d x=1 $U/multiace/api/preflight/inbox)" "POST /api/preflight/inbox x=1"
# Firmware 1.4: the installer writes into the site of Fluidd, the uninstaller takes it out again.
printf 'server {\n    location / {\n        return 204;\n    }\n}\n' > "$T/site"; cp "$T/site" "$T/site.before"
awk "/<<'PYEOF'/{n++; f=(\$0 ~ /FLUIDD_SITE/); next} /^PYEOF/{f=0} f" /src/multiace/install_multiace.sh > "$T/in.py"
awk "/<<'PYEOF'/{f=(\$0 ~ /FLUIDD_SITE/); next} /^PYEOF/{f=0} f" /src/multiace/uninstall_multiace.sh > "$T/out.py"
python3 "$T/in.py" "$T/site" "" >/dev/null; is "1.4: both addresses" "$(grep -c 'location /multiace' "$T/site")" 2
cp "$T/site" "$T/once"; python3 "$T/in.py" "$T/site" "" >/dev/null; cmp -s "$T/site" "$T/once"; is "1.4: only once" $? 0
sed '1d;$d' "$T/site" > "$T/inner"; server site14 "$T/inner" 8082
is "1.4: the page" "$(get http://127.0.0.1:8082/multiacepro/api/state)" "GET /api/state"
python3 "$T/out.py" "$T/site" >/dev/null; cmp -s "$T/site" "$T/site.before"; is "1.4: removed again" $? 0
# The uninstaller of the original leaves /multiacepro/ behind: the installer then adds the missing /multiace/.
python3 "$T/in.py" "$T/once" "" >/dev/null
python3 - "$T/once" "$T/half" <<'PY'
import sys
s = open(sys.argv[1]).read(); i = s.index("    location /multiace/ {"); j = s.index("    }\n\n", i) + 7
open(sys.argv[2], "w").write(s[:i] + s[j:])
PY
export FLUIDD_SITE="$T/half" # the condition uses it
C=$(sed -n "s/^ *if \\(grep -q 'location .multiacepro.' .*\\); then$/\\1/p" /src/multiace/install_multiace.sh)
is "1.4: the test found the installer's condition" "$(echo "$C" | grep -c multiace/)" 1
eval "$C" || python3 "$T/in.py" "$T/half" "" >/dev/null
is "1.4: a missing address is added" "$(grep -c 'location /multiace' "$T/half")" 2
kill "$P" "$(cat "$T/dropin.pid")" "$(cat "$T/site14.pid")"; rm -rf "$T"; exit $bad
