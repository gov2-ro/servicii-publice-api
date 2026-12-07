# Brief: public MCP endpoint on the Hetzner VPS

Owner of the brief: Opus, 2026-12-06. Builder: Sonnet. The owner approved the endpoint on 2026-12-06.
Goal: serve the 5 tools of `scripts/mcp_server.py` over HTTP at `https://api-servicii.gov2.ro/mcp`, in the same way as Baby INA.
The builder prepares and tests the files on the Mac. The owner runs every step on the VPS. The builder does not connect to the VPS.

## 1. The model to copy

Baby INA, `ina/` of the awesome-civtech-ro repository (read only):
- `server.py`: `build_http_app`, `serve_http`, the settings from the environment, the call log. It pins the same `mcp==2.3.0` as this project.
- `deploy/`: `README.md` (owner steps, rollback, acceptance checks), `deploy.sh`, `baby-ina.service`, `ina.env.example`, `cloudflared-ingress.yml`.
Copy the shape and the guards. Do not copy the index refresh: our data is one SQLite file.

## 2. Decisions (Opus)

| Item | Value | Why |
|---|---|---|
| Host name | `api-servicii.gov2.ro` | One level under `gov2.ro`: the Cloudflare certificate covers `*.gov2.ro` only, not two levels. |
| Port | `127.0.0.1:8772` | Baby INA uses 8771. The owner checks that 8772 is free (`ss -ltnp`). |
| Transport | Stateless Streamable HTTP, JSON responses, path `/mcp` | As Baby INA. |
| Guards | Host check (421), Origin check, body limit, rate limits (global and per client), no access log | As Baby INA. |
| Call log | JSONL: time, tool, arguments, result count, confidence. No client address. Rotates itself. | Measures real questions for the evaluation. |
| Data | `cnsp.sqlite`, read only, path from `CNSP_DB` | Built on the Mac by `scripts/build_db.py`. |
| Transfer | A tarball, not git | The repository has no remote. A push needs the owner's yes. |
| Names | user `servicii-mcp`, `/opt/servicii-mcp`, `/etc/servicii-mcp/servicii.env`, unit `servicii-mcp.service` | Separate from every other service. |

## 3. Build

1. `scripts/mcp_server.py`: add `--http HOST:PORT` beside the stdio mode. Settings from the environment (prefix `SERVICII_`), checked at start.
   `CNSP_DB` sets the database path (`scripts/search.py` default stays `data/cnsp.sqlite`). The stdio mode does not change.
   Add to the server instructions: the source (CNSP, Autoritatea pentru Digitalizarea României), the data date (`meta.run_date`), and one sentence
   that the server records each call without the client address. Keep the scope note.
2. `deploy/`: `README.md`, `deploy.sh` (with `--dry-run`), `servicii-mcp.service`, `servicii.env.example`, `cloudflared-ingress.yml`, and `pack.sh`.
   - `pack.sh` runs on the Mac. It builds the DB, then writes `dist/servicii-mcp-<run_date>.tar.gz` with the server files, `cnsp.sqlite`, `deploy/` and a SHA-256 list.
   - `deploy.sh` runs on the VPS, as root, in the unpacked folder. It checks the SHA-256 list and the `mcp` pin, copies the files, creates the venv once,
     restarts the unit, and runs the smoke check on the loopback port (GET `/mcp` 405, a wrong Host 421, `tools/list` 5 tools, one `find_services` call).
   - The unit: `MemoryMax=256M`, the hardening lines of Baby INA, `FORWARDED_ALLOW_IPS=127.0.0.1`.
   - The README: owner steps 0 to 6 (as Baby INA), update steps (a new run of the data means a new tarball), rollback, acceptance checks.
3. `tests/test_mcp_http.py`: start the HTTP app in process (or on a free local port). Test 405, 421, the body limit (413), `tools/list` (5 tools),
   a `find_services` call ("carte de identitate" gives 281 or 282 in the top 3), and one call log line with no client address.
4. Add `dist/` to `.gitignore`. Add a short "Public endpoint" section to `README.md`. Update `docs/backlog.md` and add an entry to `docs/activity-log.md`.

## 4. Constraints

- No new dependency: `mcp` brings `uvicorn` and `starlette`. Do not change `scripts/search.py` except the `CNSP_DB` default.
- Another agent works in the same folder on `data/platforms*` and `docs/`. Edit `docs/backlog.md` and `docs/activity-log.md` with small edits; read again if an edit fails.
- Do not connect to the VPS, do not change DNS or Cloudflare, do not push. Do not commit. Opus reviews and commits.

## 5. Done, stop

- Done when the tests pass (all, old and new), `pack.sh` makes a tarball, `deploy.sh --dry-run` runs on the Mac in the unpacked folder
  (with `--env-file` set to the example file), and the README lists every owner step.
- Stop and ask if the HTTP layer of Baby INA does not work with this server without a change to the `mcp` pin.
- Report: the tarball size, the test results, the owner steps in short, and what you assumed.
