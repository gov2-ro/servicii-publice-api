#!/usr/bin/env bash
# Build the tarball for the VPS. Run it ON the Mac, in any folder. The builder or the owner runs it.
#
# Usage: bash deploy/pack.sh [--no-build]
#   --no-build  use the existing data/cnsp.sqlite and do not run scripts/build_db.py
#
# Output: dist/servicii-mcp-<run_date>.tar.gz. It holds the server files, cnsp.sqlite, deploy/ and a SHA-256 list (SHA256SUMS).
set -euo pipefail

BUILD=1
[ "${1:-}" = "--no-build" ] && BUILD=0
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ "$BUILD" = 1 ]; then uv run scripts/build_db.py; fi
[ -f data/cnsp.sqlite ] || { echo "ERROR: data/cnsp.sqlite is missing" >&2; exit 1; }
RUN_DATE="$(sqlite3 data/cnsp.sqlite "SELECT value FROM meta WHERE key='run_date'")"
[ -n "$RUN_DATE" ] || { echo "ERROR: meta.run_date is empty" >&2; exit 1; }

VERSION="$(sed -n 's/^SERVER_VERSION = "\(.*\)"$/\1/p' scripts/mcp_server.py)"
NAME="servicii-mcp-$RUN_DATE-v$VERSION"  # a new server version on the same data gets a new folder: the old one stays for rollback
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/$NAME/app" "$STAGE/$NAME/data" "$STAGE/$NAME/deploy" dist
cp scripts/mcp_server.py scripts/search.py scripts/search_roepas.py "$STAGE/$NAME/app/"
cp data/cnsp.sqlite "$STAGE/$NAME/data/"
cp deploy/README.md deploy/deploy.sh deploy/pack.sh deploy/servicii-mcp.service deploy/servicii.env.example deploy/cloudflared-ingress.yml "$STAGE/$NAME/deploy/"
(cd "$STAGE/$NAME" && find app data deploy -type f | LC_ALL=C sort | xargs shasum -a 256 > SHA256SUMS)
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata -C "$STAGE" -czf "dist/$NAME.tar.gz" "$NAME"  # no macOS attributes: GNU tar warns on them
echo "Wrote dist/$NAME.tar.gz ($(du -h "dist/$NAME.tar.gz" | cut -f1))"
shasum -a 256 "dist/$NAME.tar.gz"
