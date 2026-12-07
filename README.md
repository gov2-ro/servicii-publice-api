# serviciipublice.gov2.ro

Director de servicii și platforme oferite de administrația publică. [serviciipublice.gov.ro](https://serviciipublice.gov.ro/) and beyond.

Starts with data from [serviciipublice.gov.ro](https://serviciipublice.gov.ro/), adds to it, enhances list of [org.gov2.ro](https://org.gov2.ro/).

Look for inspiration at [civtech.gov2.ro](https://civtech.gov2.ro/) / [gov2-ro/awesome-civtech-ro](https://github.com/gov2-ro/awesome-civtech-ro/). Local folder: `~/devbox/gov2/awesome-civetch/`


## Roadmap
- [ ] see how one could ingest data from _serviciipublice.gov.ro_.
    - [ ] scraping recipe - check midas like projects, rtdb, fomo gobbler etc. See also `~/xdev/t/scraping/argus` [pax/argus](https://github.com/pax/argus)
    - [x] does it have apis? No public API; scrape the server-rendered HTML. Brief: `docs/briefs/scrape-cnsp.md`
    - [ ] build list
- [ ] check other existing platforms not in the list
- [x] create MCP, find serviciu public in natural language (Romanian). See "MCP server".

## How to run
1. Install [uv](https://docs.astral.sh/uv/). Run `uv sync` once.
2. `uv run scripts/scrape.py fetch` downloads the site to `cache/` (1 request each second, about 70 minutes).
3. `uv run scripts/scrape.py parse` reads only `cache/` and writes `data/` (JSON, CSV, `meta.json`).
4. Add `--limit 3` to `fetch` for a short test, `--refresh` to download again, `--debug` for verbose logs.
5. `uv run scripts/diff_runs.py` compares the new `data/` with the last commit (`--old git:HEAD`, or a directory). It lists added, removed and changed services and institutions by ID. It checks that the IDs stay stable. It writes `data/changes/<old>_<new>.json`.
6. Brief and design: `docs/briefs/scrape-cnsp.md`. Open items: `docs/backlog.md`.

## Database and MCP server
- `uv run scripts/build_db.py` builds `data/cnsp.sqlite` from `data/` (offline, not in git). `uv run python -m unittest discover -s tests` runs the offline tests.
- Register the server in Claude Code: `claude mcp add cnsp-services -- uv run ~/xdev/g2/serviciipublice.gov2.ro/scripts/mcp_server.py` (stdio, read-only).
- Example question: "cum îmi fac pașaport" (tool `find_services`). `uv run scripts/mcp_client_demo.py` runs 3 questions against the server.
- `uv run scripts/eval_search.py` measures the search on `data/eval/` (dev `gold.csv`, `dev_none.csv`, `holdout.csv`; ROePAS: `roepas_gold.csv`, `roepas_holdout.csv`; real questions of citizens: `real_dev.csv`, `real_holdout.csv`; add `--roepas-grid` to compare stemmers and weights). Briefs: `docs/briefs/db-and-mcp.md`, `docs/briefs/search-v2.md`, `docs/briefs/search-real-questions.md`.
- Local services (city hall, county bodies) come from ROePAS: `find_local_services(query, county, city, limit)` and `get_procedure(id)` (documents, forms, time limits, fees, contact).
  A county or city in the question works as a filter when it is unique. Each answer names its `source` (ROePAS) and its data date. `find_services` stays CNSP only and points to `find_local_services`.
  `cnsp_id` links a procedure to the CNSP service with the same name (472 procedures). `scripts/search_roepas.py` is the search; the tables `roepas_procedures` and `roepas_fts` are in the same `cnsp.sqlite`. Brief: `docs/briefs/roepas-search.md`.
- `find_services` returns `confidence` (`high`/`low`; `high` only when the first result has a query word in its name and, for a one-word query, leads clearly), `scope_note` (when `low`) and `variants` / `variant_ids` (services with equal names are grouped).
- Both search tools rank a name with "prelungire", "duplicat", "modificare", "reînnoire", "transfer", "anulare" or "radiere" lower, unless the question asks for that act.
  A question that asks how to pay a tax ("cum plătesc taxa", "plata impozit online") gets a `payment_note`: the national platform ghiseul.ro and its status in `data/platforms.csv`; no other channel.
  `find_local_services` gives `low` for such a question, and a `place_note` when the question has no place and the results come from many places.

## Public endpoint
- `uv run scripts/mcp_server.py --http 127.0.0.1:8772` serves the same 7 tools over Streamable HTTP at `/mcp` (settings: `SERVICII_*`, database: `CNSP_DB`). Stdio mode does not change.
- The VPS files are in `deploy/` (owner steps in `deploy/README.md`). `bash deploy/pack.sh` builds `dist/servicii-mcp-<run_date>-v<version>.tar.gz`. Address: `https://api-servicii.gov2.ro/mcp`. Brief: `docs/briefs/mcp-endpoint.md`.
- The server logs each call (tool, arguments, count, confidence) and no client address.

## Platforms
- `data/platforms.csv` lists the public platforms (hosts). `uv run scripts/platforms.py seed` fills it from the CNSP links; the owner adds others with `add`.
- `check <url>` says if a host is known (no network). `add <url>` adds a `manual` row. `profile <host>` runs Periplus and writes `data/platforms/<host>.json`.
- In a Claude Code session, `/platform <url>` runs check, add and profile, and gives a summary.
- Periplus reads its contact from its own `periplus.toml`. Brief: `docs/briefs/platforms.md`.
- Now 111 hosts (93 `cnsp`, 18 `manual`), all profiled: 79 active, 11 no-dns, 9 blocked, 9 offline, 2 moved, 1 unknown. See `docs/platforms-summary.md`.

## Related catalogues and projects
- [ROePAS](https://roepas.ro/ro/) (roepas.ro), the "Punct unic de acces la servicii publice" of ADR and the national point of the EU Single Digital Gateway.
  It lists about 6,000 procedures, local ones too (city halls, county bodies), with documents, forms, time limits and online application. CNSP lists only the central administration.
  Ingest brief: `docs/briefs/roepas.md`.
  `uv run scripts/roepas.py fetch` downloads the search list and one page for each procedure to `cache/roepas/` (gzip, 661 MB, 1 request each second, about 110 minutes).
  `uv run scripts/roepas.py parse` reads only the cache and writes `data/roepas/` (`procedures.json` and `.csv`, `institutions.csv`, `info_pages.csv`, `labels.json`, `overlap.csv`, `meta.json`).
  `uv run scripts/roepas.py overlap` writes `overlap.csv` again from `procedures.json` (offline): the name without the place suffix, matched to CNSP names (columns `method`, `ambiguous`).
  Options: `--limit N`, `--refresh`, `--debug`. ROePAS stays a separate source; it is not merged into CNSP, but the MCP server searches it (see "Database and MCP server"). Counts and overlap: `data/roepas/meta.json`.
- [Tipizatul.eu](https://www.tipizatul.eu/), a civic project (MIT, [GitHub](https://github.com/iamandiradu/tipizatul.eu)): it makes the official forms of public institutions
  fillable in the browser, with no account. It links to ROePAS and lists about 3,575 procedures.

## Data source and reuse

Source: [Catalogul Național al Serviciilor Publice](https://serviciipublice.gov.ro/) (CNSP), Autoritatea pentru Digitalizarea României. The site states no licence.
Reuse of public-sector documents is free and without conditions under Law 179/2022 (art. 9 and 11). We name the source. The data is for orientation only; check the official page.

## Listă Instituții publice

local repo: ~/devbox/gov2/institutii-publice
remote: https://github.com/gov2-ro/institutii-publice
public: https://org.gov2.ro/