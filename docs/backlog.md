# Backlog

## Ingest serviciipublice.gov.ro (CNSP)
- [x] Find out how to get the data. Result: no public API; parse the server-rendered HTML. See `docs/briefs/scrape-cnsp.md`.
- [x] Scraper: fetch to `cache/`, parse to `data/` (brief: `docs/briefs/scrape-cnsp.md`, builder: Sonnet). Run 2026-12-05, see the activity log.
- [x] Find the 4 service IDs that the list never showed. Found on the institution pages (IDs 906, 908, 1727, 1994); now 3,354 of 3,354.
- [ ] Decide how to get detail data for the 268 services that share a URL with another service (see Verified limits).
- [ ] Fetch `/servicii?domainSlug=<slug>` pages if the `domain` column (96 % filled) must be complete.
- [ ] Change tracking between runs (new, changed and removed services). Also check that the CNSP IDs stay the same between runs (ciulei assumes it).
- [x] Export to SQLite for the explorer and the MCP server (brief: `docs/briefs/db-and-mcp.md`). `scripts/build_db.py` builds `data/cnsp.sqlite`, 2026-12-05.

## Link and extend
- [~] Crosswalk of `data/institutions.csv` to org.gov2.ro (ciulei request XW-11, 2026-12-05). org.gov2.ro links first (columns `cnsp_ids`, `link_cnsp`),
      then ciulei writes `data/cnsp-org/crosswalk.csv`. ciulei measured on org v0.87.0: 340 rows match one record, 35 several, 193 none.
- [x] Request sent to the org.gov2.ro session (institutii-publice-3a) by servpub1, 2026-12-05. Wait for its `cnsp_ids` / `link_cnsp` columns.
- [x] Flag the placeholder institutions (`is_placeholder` in `data/institutions.csv`: 2294, 2312, 2743, 2814), 2026-12-05.
- [x] Platform register and the `/platform` profile command (brief: `docs/briefs/platforms.md`). 93 hosts. `profile` tested on portal.rna.ro, cna.ro,
      edirect.e-guvernare.ro (all `active`), 2026-12-05. Periplus reads its own `periplus.toml` (contact: the URL https://gov2.ro, not a person).
- [ ] Find other platforms that are not in the CNSP list (see civtech.gov2.ro / awesome-civtech-ro). Use the `/platform` command.
- [x] MCP server: find a public service in natural language (Romanian) (brief: `docs/briefs/db-and-mcp.md`, stdio only). `scripts/mcp_server.py`, 2026-12-05.
- [ ] Owner: review `data/eval/gold.csv` (30 questions, written by the builder; the scores can be optimistic).
- [ ] Search v2: phrase boost, duplicate grouping, synonyms, confidence and scope note, held-out evaluation (brief: `docs/briefs/search-v2.md`). Review 2026-12-05: "carte de identitate" ranks boat documents first; no doubt signal for services that CNSP does not list.
- [ ] Search: shared-name services from many counties (for example 14 environment agencies) crowd the top results. Consider grouping or a county filter.
- [x] Licence of the CNSP data: CNSP states none. Law 179/2022 applies (art. 9(1): reuse is free; art. 11(1): reuse has no conditions). We name the source. Decided 2026-12-05.
- [ ] Public MCP endpoint (HTTP, VPS), as Baby INA (`awesome-civetch/ina/deploy`). Needs the owner's yes and the licence.

## Verified limits
- [-] JSON API of serviciipublice.gov.ro: none is public. `/api/public/*` serves only feedback, captcha and the assistant;
      `/api/health` returns 404. Checked 2026-12-05.
- [-] Larger list pages: `pageSize`, `limit`, `perPage` and `size` have no effect; the list is fixed at 20 rows. Checked 2026-12-05.
- [-] Argus as the engine for this job: too large for one known site with a fixed structure. A small script is enough. Decided 2026-12-05.
- [-] One detail page for each service: not possible for 268 services. Services with equal names get equal slugs (61 slugs, 332 list rows),
      and `/serviciu/<id>` returns 404. The page serves one service only (its ID is in the RSC payload as `serviceId`).
      The other services keep the list fields only (`detail_available=false` in `data/services.json`). Checked 2026-12-05.
- [-] Life and business events as a link to services: all 82 events show "0 de servicii". The `life_events` and `business_events` fields stay empty. Checked 2026-12-05.
- [-] "Vezi pașii în detaliu", "Vezi lista completă", "Vezi modalități de plată", "Vezi locații": no other URL. The full text is in the page; CSS cuts the height (`max-h-52`) and the button expands it. Checked 2026-12-05.
