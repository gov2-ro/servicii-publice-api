# CNSP MCP server: deploy files

These files install the MCP server of this project on the Hetzner VPS. The public address is `https://api-servicii.gov2.ro/mcp`.
Brief: `docs/briefs/mcp-endpoint.md`. The model is Baby INA (`awesome-civetch/ina/deploy`).
The owner runs every step on the VPS. The repository has no remote, so the files go to the VPS as a tarball.
The commands need root: put `sudo` before each one.

The service is separate. It has its own user, its own folders and its own settings. It shares no process and no file with another project.
The server reads one SQLite file, `cnsp.sqlite`. It calls no other service and makes no network request.

| File | Install as |
|---|---|
| `servicii-mcp.service` | `/etc/systemd/system/servicii-mcp.service` |
| `servicii.env.example` | `/etc/servicii-mcp/servicii.env` (owner root, group `servicii-mcp`, mode 0640) |
| `cloudflared-ingress.yml` | two lines for the existing `cloudflared` configuration; not a file to install |
| `deploy.sh` | none; run it from the unpacked tarball |
| `pack.sh` | none; it runs on the Mac and makes the tarball |

Layout on the VPS:

| Path | Content |
|---|---|
| `/opt/servicii-mcp/app/` | `mcp_server.py`, `search.py`, `search_roepas.py`. The service user only reads them. |
| `/opt/servicii-mcp/data/cnsp.sqlite` | The database. The service opens it read only. |
| `/opt/servicii-mcp/venv/` | The virtual environment with the pinned `mcp`. |
| `/etc/servicii-mcp/servicii.env` | The settings. |
| `/var/log/servicii-mcp/` | The call log `servicii-calls.jsonl`. |

## Steps

### 0. Make the tarball and get it to the VPS. The owner runs this.

On the Mac, in the project folder:

```sh
bash deploy/pack.sh                 # builds the database, writes dist/servicii-mcp-<run_date>-v<version>.tar.gz and prints its SHA-256
scp dist/servicii-mcp-<run_date>-v<version>.tar.gz <vps>:/tmp/
```

On the VPS:

```sh
cd /tmp && tar xzf servicii-mcp-<run_date>-v<version>.tar.gz && cd servicii-mcp-<run_date>-v<version>
ss -ltnp | grep 8772                # must print nothing: the port is free
```

### 1. DNS and tunnel route. The owner runs this.

1. Done on 2026-12-07 in the dashboard (CNAME to the `tempo-api` tunnel). For a new host name: `cloudflared tunnel route dns tempo-api <name>.gov2.ro`.
   The command must print "Added CNAME". Checked on 2026-12-07 in the Cloudflare dashboard: `api-ins` and `api-civtech` are "Tunnel" records of `tempo-api`,
   and Zero Trust is not set up, so the configuration file on the VPS holds the ingress list.
   If the dashboard manages the tunnel (no `ingress:` list in `/etc/cloudflared/config.yml`), add a public hostname there instead: subdomain `api-servicii`, domain `gov2.ro`, service `http://127.0.0.1:8772`. Then skip item 2.
2. Add the two lines of `cloudflared-ingress.yml` to the ingress list of `/etc/cloudflared/config.yml`. Put them before the last rule `http_status:404`.
3. Do not change any other host name or any other rule. Check the file: `cloudflared tunnel --config /etc/cloudflared/config.yml ingress validate`.
4. Restart only after the check says OK: `systemctl restart cloudflared`. The restart stops `api-ins` and `api-civtech` for some seconds.
   Then check that they still answer: `curl -sS -o /dev/null -w '%{http_code}\n' https://api-ins.gov2.ro/`.

The host name has one level under `gov2.ro`. The Cloudflare certificate covers `*.gov2.ro` only, not two levels.

### 2. User, folders and settings. The owner runs this, as root, in the unpacked folder.

```sh
useradd --system --home-dir /opt/servicii-mcp --shell /usr/sbin/nologin servicii-mcp
install -d -m 0755 /opt/servicii-mcp
install -d -m 0750 -o root -g servicii-mcp /etc/servicii-mcp
apt install -y python3-venv curl
install -m 0640 -o root -g servicii-mcp deploy/servicii.env.example /etc/servicii-mcp/servicii.env
```

Edit `/etc/servicii-mcp/servicii.env`. Check these settings: `CNSP_DB`, `SERVICII_ALLOWED_HOSTS`, `SERVICII_LOG_CALLS` and `SERVICII_LOG_DIR`.
systemd creates `/var/log/servicii-mcp` when the service starts.

### 3. Install the unit. The owner runs this, as root.

```sh
install -m 0644 deploy/servicii-mcp.service /etc/systemd/system/servicii-mcp.service
systemctl daemon-reload
```

Do not start the service before step 4.

### 4. Deploy and start. The owner runs this, as root, in the unpacked folder.

```sh
bash deploy/deploy.sh --dry-run     # print the steps; change nothing
bash deploy/deploy.sh
```

`deploy.sh` stops at the first problem. It checks `SHA256SUMS` and refuses to run when `CNSP_DB`, `SERVICII_ALLOWED_HOSTS` or `SERVICII_LOG_DIR` is missing.
It reads the `mcp` version from the header of `app/mcp_server.py`. It copies the files, creates the virtual environment once, installs the pinned `mcp`,
restarts the service and runs the smoke check on `127.0.0.1`. The start of the service needs no network access for packages.
The smoke check tests GET `/mcp` (405), a wrong `Host` (421), `tools/list` (seven tools) one `find_services` call and one `find_local_services` call.

### 5. Smoke check from outside. The owner runs this.

Run it from any machine, after step 1 and step 4:

```sh
U=https://api-servicii.gov2.ro/mcp
H='Content-Type: application/json'; A='Accept: application/json, text/event-stream'
curl -s -H "$H" -H "$A" -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}' $U
curl -s -H "$H" -H "$A" -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' $U
curl -s -H "$H" -H "$A" -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"find_services","arguments":{"query":"carte de identitate","limit":3}}}' $U
curl -s -o /dev/null -w '%{http_code}\n' $U                                                   # 405
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: other.example' http://127.0.0.1:8772/mcp   # on the VPS: 421
```

### 6. Add the server to clients. The owner runs this.

Add `https://api-servicii.gov2.ro/mcp` to one desktop client and to one web client. Ask three questions, for example "cum îmi fac pașaport".

## Update

A new run of the data means a new tarball:

1. On the Mac: run the scraper, `uv run scripts/build_db.py` is part of `pack.sh`. Then `bash deploy/pack.sh` and `scp` the tarball.
2. On the VPS: unpack it in a new folder, run `bash deploy/deploy.sh`. It replaces the database in one step and restarts the service.

A change of the server code needs the same two steps. A new `mcp` version needs a new run of `deploy.sh`.
A change of `servicii-mcp.service` also needs: `install -m 0644 deploy/servicii-mcp.service /etc/systemd/system/` and `systemctl daemon-reload`, before `deploy.sh`.
The tarball name holds the data date and the server version (`servicii-mcp-<run_date>-v<version>`). Keep the previous folder for a rollback.

## Problems seen

| Sign | Cause | Action |
|---|---|---|
| `SHA-256 check failed` | The tarball changed or the copy is not complete. | Copy it again; compare the SHA-256 that `pack.sh` printed. |
| `smoke: GET /mcp gave 000` | The service did not start. | Read `sudo journalctl -u servicii-mcp -n 40 --no-pager`. |
| `servicii-mcp: SERVICII_ALLOWED_HOSTS is required` in the journal | The settings file has no host name. | Edit `/etc/servicii-mcp/servicii.env`. |
| `unable to open database file` in the journal | `CNSP_DB` points to a missing file. | Run `deploy.sh` again; check the path. |

## Logs

- The process log goes to the journal: `journalctl -u servicii-mcp`. Uvicorn writes no access log, so no client address is logged.
- The call log `/var/log/servicii-mcp/servicii-calls.jsonl` has one line for each accepted call: time, tool, arguments, count of results, confidence.
  It holds no client address. It rotates itself: it moves to `servicii-calls.jsonl.1` at `SERVICII_LOG_MAX_BYTES`. One older file stays. No logrotate rule is needed.

## Client address and rate limit

The per-client limit uses a salted hash of the address of the connection. The hash lives in memory only.
`servicii-mcp.service` sets `FORWARDED_ALLOW_IPS=127.0.0.1`, so uvicorn takes the client address from `X-Forwarded-For` (set by `cloudflared`).
Assumption: `cloudflared` sends this header, as it does for Baby INA. The owner checks it (acceptance `DEP04-limits`).
If the header is missing, the per-client limit sees one client, and only the global limit protects the service.

## Rollback. The owner runs this.

1. `systemctl stop servicii-mcp` and `systemctl disable servicii-mcp`. The service stops. No other service on the VPS changes.
2. Remove the two ingress lines of `api-servicii.gov2.ro` from `/etc/cloudflared/config.yml`. Restart `cloudflared`. The host name then gets 404.
3. Optional: remove the DNS route, `/opt/servicii-mcp`, `/etc/servicii-mcp`, `/var/log/servicii-mcp` and the user `servicii-mcp`.
4. To go back to an older database only: unpack the older tarball and run its `deploy.sh`.

## Acceptance checks

| Id | Evidence command |
|---|---|
| `DEP01-up` | The `initialize` and `tools/list` commands of step 5. The second answer lists seven tools. |
| `DEP02-search` | The `find_services` command of step 5. The ids 281 or 282 are in the first three results. |
| `DEP03-limits` | `curl -s -o /dev/null -w '%{http_code}\n' -H "$H" -H "$A" --data-binary @<(head -c 70000 /dev/zero) $U` gives 413. A burst of 70 `tools/call` requests from one machine gives `Too many requests` after the 60th. |
| `DEP04-log` | `tail -n 5 /var/log/servicii-mcp/servicii-calls.jsonl`, and `grep -cE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' /var/log/servicii-mcp/servicii-calls.jsonl` gives 0. |
| `DEP05-rollback` | `systemctl stop servicii-mcp`, then `systemctl is-active servicii-mcp` and `systemctl --failed`. Compare `systemctl list-units --state=running` before and after: the other services are unchanged. |
