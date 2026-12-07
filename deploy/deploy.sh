#!/usr/bin/env bash
# Install the CNSP MCP server on the VPS. Run it ON the VPS, as root, in the unpacked tarball. The owner runs it (README, step 4).
#
# Usage: bash deploy/deploy.sh [--dry-run] [--env-file FILE]
#
# Steps:
#   1. Check the SHA-256 list, the files, the settings and the pinned `mcp` version. Stop at the first problem.
#   2. Copy the server files and the database to /opt/servicii-mcp.
#   3. Create the virtual environment /opt/servicii-mcp/venv with the pinned `mcp` (once; the start of the service needs no network).
#   4. Restart the service servicii-mcp.
#   5. Run the smoke check on the loopback port.
# --dry-run prints each step and changes nothing. The checks of step 1 still run.
set -euo pipefail

DRY=0
ENV_FILE=/etc/servicii-mcp/servicii.env
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --env-file) ENV_FILE="${2:?--env-file needs a file}"; shift ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$(cd "$HERE/.." && pwd)"
BASE=/opt/servicii-mcp
APP="$BASE/app"
DATA="$BASE/data"
VENV="$BASE/venv"
UNIT=servicii-mcp
USER_NAME=servicii-mcp
APP_FILES=(mcp_server.py search.py search_roepas.py)

say() { printf '%s\n' "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }
run() { if [ "$DRY" = 1 ]; then say "[dry-run] $*"; else "$@"; fi; }

# --- 1. Checks (read only)
[ -f "$SRC/SHA256SUMS" ] || die "missing $SRC/SHA256SUMS (run deploy.sh in the unpacked tarball)"
if command -v sha256sum >/dev/null 2>&1; then (cd "$SRC" && sha256sum --quiet -c SHA256SUMS) || die "SHA-256 check failed"
else (cd "$SRC" && shasum -a 256 -c SHA256SUMS >/dev/null) || die "SHA-256 check failed"; fi
for f in "${APP_FILES[@]}"; do [ -f "$SRC/app/$f" ] || die "missing $SRC/app/$f"; done
[ -f "$SRC/data/cnsp.sqlite" ] || die "missing $SRC/data/cnsp.sqlite"
[ -f "$HERE/servicii-mcp.service" ] || die "missing $HERE/servicii-mcp.service"
[ -f "$ENV_FILE" ] || die "missing the settings file $ENV_FILE (copy deploy/servicii.env.example there and edit it)"

# The value of one setting in the settings file: the last line that sets it, with no quotes.
setting() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1 | tr -d "\"'" | sed 's/[[:space:]]*$//'; }
for name in CNSP_DB SERVICII_ALLOWED_HOSTS SERVICII_LOG_DIR; do
    [ -n "$(setting "$name")" ] || die "the setting $name is missing or empty in $ENV_FILE"
done
[ "$(setting CNSP_DB)" = "$DATA/cnsp.sqlite" ] || die "CNSP_DB must be $DATA/cnsp.sqlite in $ENV_FILE"

# One source of truth for the `mcp` version: the PEP 723 header of mcp_server.py.
MCP="$(sed -n 's/^# dependencies = \[.*"\(mcp==[0-9][0-9A-Za-z.]*\)".*$/\1/p' "$SRC/app/mcp_server.py" | head -n 1)"
[ -n "$MCP" ] || die "no pinned mcp version in the header of $SRC/app/mcp_server.py"

PORT="$(sed -n 's/^ExecStart=.*--http 127\.0\.0\.1:\([0-9][0-9]*\).*$/\1/p' "$HERE/servicii-mcp.service" | head -n 1)"
[ -n "$PORT" ] || die "no port on the line ExecStart of servicii-mcp.service"
HOST="$(setting SERVICII_ALLOWED_HOSTS | cut -d, -f1 | tr -d ' ')"

say "=== Deploy servicii-mcp ($([ "$DRY" = 1 ] && echo dry run || echo apply)) ==="
say "Source: $SRC   Target: $BASE   Settings: $ENV_FILE"
say "Pinned: $MCP   Port: 127.0.0.1:$PORT   Host header for the smoke check: $HOST"
if [ "$DRY" = 0 ]; then
    [ "$(id -u)" = 0 ] || die "run as root"
    id "$USER_NAME" >/dev/null 2>&1 || die "the user $USER_NAME does not exist (README, step 2)"
    [ -f "/etc/systemd/system/$UNIT.service" ] || die "the unit is not installed (README, step 3)"
    cmp -s "$HERE/servicii-mcp.service" "/etc/systemd/system/$UNIT.service" || die "the installed unit differs from deploy/servicii-mcp.service"
fi

# --- 2. Copy the files (the service user only reads them). The database is replaced in one step (no half-written file).
say "Copying the server files and the database..."
run install -d -m 0755 "$APP" "$DATA"
for f in "${APP_FILES[@]}"; do run install -m 0644 "$SRC/app/$f" "$APP/$f"; done
run install -m 0644 "$SRC/data/cnsp.sqlite" "$DATA/cnsp.sqlite.new"
run mv -f "$DATA/cnsp.sqlite.new" "$DATA/cnsp.sqlite"

# --- 3. The virtual environment with the pinned mcp
say "Creating the virtual environment..."
if [ "$DRY" = 1 ] || [ ! -x "$VENV/bin/python" ]; then run python3 -m venv "$VENV"; fi
INSTALLED=none
if [ "$DRY" = 0 ]; then
    INSTALLED="$("$VENV/bin/python" -c 'import importlib.metadata as m; print("mcp==" + m.version("mcp"))' 2>/dev/null || echo none)"
fi
if [ "$INSTALLED" != "$MCP" ]; then run "$VENV/bin/python" -m pip install --no-cache-dir -q "$MCP"; else say "$MCP is installed."; fi

# --- 4. Restart
say "Restarting the service..."
run systemctl daemon-reload
run systemctl enable "$UNIT"
run systemctl restart "$UNIT"

# --- 5. Smoke check on the loopback port
smoke() {
    local url="http://127.0.0.1:$PORT/mcp" body status
    local h1='Content-Type: application/json' h2='Accept: application/json, text/event-stream'
    for _ in $(seq 1 30); do
        curl -s -o /dev/null --max-time 2 -H "Host: $HOST" "$url" && break
        sleep 1
    done
    status="$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $HOST" "$url")"
    [ "$status" = 405 ] || { echo "smoke: GET /mcp gave $status, not 405" >&2; return 1; }
    status="$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: other.example' "$url")"
    [ "$status" = 421 ] || { echo "smoke: a wrong Host gave $status, not 421" >&2; return 1; }
    body="$(curl -s --max-time 10 -H "Host: $HOST" -H "$h1" -H "$h2" -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' "$url")"
    printf '%s' "$body" | "$VENV/bin/python" -c 'import json,sys; t=json.load(sys.stdin)["result"]["tools"]; sys.exit(0 if len(t)==7 else 1)' \
        || { echo "smoke: tools/list does not give seven tools" >&2; return 1; }
    body="$(curl -s --max-time 10 -H "Host: $HOST" -H "$h1" -H "$h2" \
        -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"find_services","arguments":{"query":"carte de identitate","limit":3}}}' "$url")"
    printf '%s' "$body" | "$VENV/bin/python" -c 'import json,sys; r=json.load(sys.stdin)["result"]["structuredContent"]; sys.exit(0 if r["status"]=="ok" and r["data"]["count"]>=1 else 1)' \
        || { echo "smoke: find_services gave no result" >&2; return 1; }
    body="$(curl -s --max-time 10 -H "Host: $HOST" -H "$h1" -H "$h2" \
        -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"find_local_services","arguments":{"query":"certificat de urbanism","limit":3}}}' "$url")"
    printf '%s' "$body" | "$VENV/bin/python" -c 'import json,sys; r=json.load(sys.stdin)["result"]["structuredContent"]; sys.exit(0 if r["status"]=="ok" and r["data"]["count"]>=1 else 1)' \
        || { echo "smoke: find_local_services gave no result" >&2; return 1; }
    say "smoke: GET 405, wrong Host 421, seven tools listed, find_services and find_local_services answer."
}
say "Smoke check on 127.0.0.1:$PORT..."
if [ "$DRY" = 1 ]; then
    say "[dry-run] GET /mcp must give 405; a wrong Host must give 421; tools/list must list seven tools; find_services and find_local_services must give a result"
else
    smoke || die "the smoke check failed. Read: journalctl -u $UNIT -n 50"
fi
say "=== Done ==="
