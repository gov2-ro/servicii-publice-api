# Backlog

## Ingest serviciipublice.gov.ro (CNSP)
- [x] Find out how to get the data. Result: no public API; parse the server-rendered HTML. See `docs/briefs/scrape-cnsp.md`.
- [x] Scraper: fetch to `cache/`, parse to `data/` (brief: `docs/briefs/scrape-cnsp.md`, builder: Sonnet). Run 2026-12-05, see the activity log.
- [x] Find the 4 service IDs that the list never showed. Found on the institution pages (IDs 906, 908, 1727, 1994); now 3,354 of 3,354.
- [ ] Decide how to get detail data for the 268 services that share a URL with another service (see Verified limits).
- [ ] Fetch `/servicii?domainSlug=<slug>` pages if the `domain` column (96 % filled) must be complete.
- [x] Change tracking between runs (new, changed and removed services). Also check that the CNSP IDs stay the same between runs (ciulei assumes it). `scripts/diff_runs.py`, 2026-12-06: 0 renumbered, 0 same ID with another identity (3,354 services, 568 institutions).
- [ ] Scheduled runs: a weekly scrape + `diff_runs.py` on the Hetzner VPS (cron), so the ID check covers more than one day. Needs a brief; the VPS steps need the owner.
- [ ] Waits for owner: the worktree `.claude/worktrees/agent-a0723ee553824ded1` holds the 395 MB cache of the 2026-12-06 run (merged as 7c4da36).
      Since 2026-12-07 that cache is on the external disk (see the activity log). Delete it or keep it. The parsed data is in git, so nothing is lost.
- [x] Export to SQLite for the explorer and the MCP server (brief: `docs/briefs/db-and-mcp.md`). `scripts/build_db.py` builds `data/cnsp.sqlite`, 2026-12-05.

## Link and extend
- [x] Crosswalk of `data/institutions.csv` to org.gov2.ro (ciulei request XW-11, 2026-12-05). org.gov2.ro links first (columns `cnsp_ids`, `link_cnsp`),
      Done 2026-12-06: ciulei `data/cnsp-org/crosswalk.csv` (ciulei 3280429, org v0.93.0): linked 317, linked_no_cif 59, unmatched 188, placeholder 4.
      `build_db.py` reads it in place (`CNSP_ORG_CROSSWALK`) into `org_links`; `get_institution` shows `org_gov2` for `linked` and `linked_no_cif` rows.
- [x] `linked_no_cif` rows count as links (ciulei rule, ciulei 5de25de, 2026-12-06). Ministry 2271 is now linked (org alias). Now 434 of 564 real institutions link to org.gov2.ro (org v0.100.0).
      then ciulei writes `data/cnsp-org/crosswalk.csv`. ciulei measured on org v0.87.0: 340 rows match one record, 35 several, 193 none.
- [x] Request sent to the org.gov2.ro session (institutii-publice-3a) by servpub1, 2026-12-05. Wait for its `cnsp_ids` / `link_cnsp` columns.
      Accepted (owner approved): org brief `docs/briefs/anaf-relink-and-cnsp.md` (tag v0.92.0). Links to ANAF records only; unlinked rows go to their review queue. They report the version and counts after publish.
- [x] Flag the placeholder institutions (`is_placeholder` in `data/institutions.csv`: 2294, 2312, 2743, 2814), 2026-12-05.
- [x] Platform register and the `/platform` profile command (brief: `docs/briefs/platforms.md`). 93 hosts. `profile` tested on portal.rna.ro, cna.ro,
      edirect.e-guvernare.ro (all `active`), 2026-12-05. Periplus reads its own `periplus.toml` (contact: the URL https://gov2.ro, not a person).
- [x] Find other platforms that are not in the CNSP list. Round 2, 2026-12-06: 17 manual hosts added (4 guessed hosts with no DNS removed); all 110 hosts profiled (brief: `docs/briefs/platforms-round2.md`, summary: `docs/platforms-summary.md`).
- [x] Ingest ROePAS (roepas.ro), the ADR catalogue with local services. Brief: `docs/briefs/roepas.md`. Run 2026-12-07, see the activity log: 6,079 procedures, 2,875 institutions, 99 information pages in `data/roepas/`.
      Overlap with CNSP: 0 exact, 64 close, 6,015 none. ROePAS is nearly all new content (local services).
- [x] ROePAS in the DB and the MCP server: new tools `find_local_services` and `get_procedure`; `find_services` stays CNSP only. Brief: `docs/briefs/roepas-search.md`. Live as v1.3.0 on 2026-12-07.
- [x] ROePAS search: a request for a document ranked the extension ("Prelungire") above the issue. Fixed by the variant-word penalty (search v4, 2026-12-07): 11294022 is now rank 1 for "certificat de urbanism Sector 3".
- [x] Search v4 on real client questions (round 2 of servpub-mcp1: 2 of 6 right, `high` on 3 wrong answers). Brief: `docs/briefs/search-real-questions.md`. Live as v1.3.1 on 2026-12-08.
      Built 2026-12-07 (server 1.3.1): real eval `real_dev.csv` (48) and `real_holdout.csv` (14); variant-word penalty; context-word drop (ROePAS); payment_note; local confidence. See the activity log.
      Reviewed, committed (f06713a) and deployed by the owner on 2026-12-08.
- [ ] Search: "autorizație taxi Constanța" still gives the dispatcher licence (11089280) at rank 1, and `high`; the general issue 11355548 is rank 3. "dispecerat" and "vizare" are not in the variant list of the brief. Measure them on a larger real set before adding.
- [ ] Search: five CNSP questions of real dev have a wrong rank 1 with `high` ("înmatriculare second hand" 268 before 259; registru comerțului; naștere; adeverință pensionar). A name rule of 2 words (min(2, N)) catches 2 of them but loses 4 right `high` on the older dev set; kept 1 word. Needs more real questions.
- [ ] Search: make the real eval bigger (48 dev, 14 holdout now; one builder wrote all of them). Ask the owner or the client session for real questions from the call log.
- [ ] Payment: `data/platforms.csv` is not in the deploy tarball, so `search.PAYMENT_PLATFORM` holds a copy of the ghiseul.ro row (a test checks it). Ship the file or add a `platforms` table to the DB if more platforms need notes.
- [ ] ROePAS search: write a harder gold set (one right ID each, questions from real users) and a better `confidence` rule for local queries ("taxa pe clădiri" gets `high` and wrong results).
- [ ] ROePAS search: "schimbare nume divorț" (no place) gave 11397620, a benefits form of AJPIS Vaslui, at rank 1 with `high` (servpub-mcp1 round 2, server 1.3.0).
      The right answer is a new identity card at the SPCLEP, with the divorce decision. No procedure for a new card after a name change came up. Check on v1.3.1; add the question to the real eval.
- [ ] Two catalogues: a question that needs both (divorce: court, then SPCLEP) has no link between them. `cnsp_id` was null on all ROePAS results of round 2 except 13835551. See the overlap item below.
- [ ] ROePAS data age: `last_update` of 11294022 (urbanism, Sector 3) is 2022-04-11, and its `apply_url` is null. Measure how many procedures are older than 2 years, and show the date in the answer.
- [x] ROePAS: grouped results carry `places` (distinct cities, else counties, of the group), 2026-12-08. Server 1.3.3.
- [ ] ROePAS: 9 procedures in the search index return HTTP 404 on their page (stale index rows). They keep the list fields only (`detail_available=false`). Check them again at the next run.
- [ ] ROePAS: fetch the 99 information pages and the 2,875 institution pages if the text or the contact data is needed (not fetched; the list fields only).
- [x] ROePAS: `procedures.json` (34 MB) and `procedures.csv` (12 MB) stay in git. Decided by Opus, 2026-12-07: gzip makes them 4.1 MB and 2.0 MB, and git stores later runs as deltas.
      Look again if `.git` grows past 200 MB.
- [ ] ROePAS: the overlap numbers are a lower bound. Example: ROePAS "Pașaportul european pentru arme de foc ... - Sector 1" (MAI) is the CNSP service of Poliția Română,
      but the suffix and the institution name stop the match. The integration brief must measure the overlap with a name match that ignores the institution and strips "- Sector N" / county suffixes.
- [ ] Platforms: find the real hosts of the ONRC portal, CNAS PIAS, aici.gov.ro and the ANCPI geoportal, and add them.
- [ ] Platforms: run the 11 `no-dns` and 9 `offline` hosts again from another network, and check `pfinternet.anaf.ro` (404 on root) for the real SPV login path.
- [ ] Platforms: find more candidates (the civtech catalogue lists almost only NGO projects; public-body ones came from our own list).
- [x] MCP server: find a public service in natural language (Romanian) (brief: `docs/briefs/db-and-mcp.md`, stdio only). `scripts/mcp_server.py`, 2026-12-05.
- [ ] Owner: review `data/eval/gold.csv` (30 questions, written by the builder; the scores can be optimistic).
- [x] Search v2: phrase boost, duplicate grouping, synonyms, confidence and scope note, held-out evaluation (brief: `docs/briefs/search-v2.md`). Built 2026-12-05; dev hit@5 0.967, holdout hit@5 0.700 (target 0.8 not met, see the activity log).
- [x] Search: shared-name services from many counties crowd the top results. Grouping by folded name (`variants`, `variant_ids`) done in search v2.
- [x] Licence of the CNSP data: CNSP states none. Law 179/2022 applies (art. 9(1): reuse is free; art. 11(1): reuse has no conditions). We name the source. Decided 2026-12-05.
- [ ] Search: two holdout questions still miss at hit@5 ("alocatie copil": "copil"/"copii" share no 5-letter prefix; "certificat de nastere duplicat": the gold service 277 does not say "duplicat"). Decide: add a synonym row "copil" -> "copii" (measured: holdout hit@5 0.8, dev unchanged), or a better stemmer.
- [ ] Search: "autorizatie de construire" gets `high` confidence: boat services say "autorizatie de constructie" (same 5-letter prefix). A confidence check with 8-letter prefixes catches it but flags 6 more dev questions as `low` (measured, see the activity log).
- [ ] Owner: review `data/eval/holdout.csv` (10 questions; the builder chose the answers by reading the data; "alocatie copil" is 2498, not `none` as the brief said).
- [x] Public MCP endpoint, build part (brief: `docs/briefs/mcp-endpoint.md`): `--http` mode, `deploy/`, `tests/test_mcp_http.py`, 2026-12-06.
- [x] Public MCP endpoint `https://api-servicii.gov2.ro/mcp` live on the VPS, 2026-12-07 (data of 2026-12-06). The owner ran the root steps; session vps-mcp0 prepared them.
- [x] Client: Claude Code user config `servicii-publice` (HTTP, all projects), 2026-12-07. claude.ai connector: the owner adds it (Settings, Connectors).
- [x] DEP05 on the VPS (stop and start check) passed, 2026-12-07. All 5 acceptance checks pass.
- [x] Call log mode 0640 on the VPS: the owner ran `chmod` on 2026-12-07. The unit sets 0640 for new files from the next deploy.
- [ ] Waits for owner: push the local commits after f7da5fe to origin (activity log, parser fee split, ROePAS `places`); deploy server 1.3.3 (tarball `servicii-mcp-2026-12-06-v1.3.3`, masked e-mails + `places`). 1.3.3 replaces 1.3.2.
- [ ] MCP endpoint: prove the per-client rate limit behind Cloudflare (client key from X-Forwarded-For). From one machine, a missing header gives the same result (limit at call 60). Test from 2 networks.
- [ ] Data gaps seen by a client (servpub-mcp1, 2026-12-07). All come from the CNSP pages, not from our parser (checked in `cache/`):
      2026-12-08: `scrape.py parse` now splits joined values (`split_joined`: "RON" + digit, a year + a capital letter). 20 services have joined fees.
      The data in git gets the fix at the next fetch: the 2026-12-06 cache was deleted, and a parse of the 2026-12-05 cache would move the data back one day.
      `access_url` is empty on 515 of 608 "Complet online" and 336 of 858 "Parțial online" services (310, 259, 264 among them). Possible fill: ROePAS `apply_url` through the overlap, with the source named.
      Fees are joined in the source ("49.00 RON20.00 RON", 259); split them at "RON" followed by a digit in `parse`. 264 says "gratuit" but asks for proof of payment: keep as published, add a note.
      Time limits: 2,314 of 3,354 services have one; 259 and 264 have none.
- [x] Search quality: "cum îmi fac pașaport" now gives 291 at rank 3 (was: not in the top 6) with `low` confidence (one-word query, 288 and 291 are close). 2050 is gone from the top 6. 2026-12-07, brief `docs/briefs/search-confidence.md`, see the activity log.
- [ ] Search: rank 1 for "cum îmi fac pașaport" is 288 "E-Istoric pașapoarte" (short name). Open idea: map the verb "fac/obțin" to "eliberare/obținere" in the name. Not measured.
- [ ] Search: a wrong first result that holds the question words (for example "Servicii de pre-concediere" for "am fost concediat") stays `high`. The rules that catch it also drop 40 % of the correct answers (see the activity log).

## Verified limits
- [-] ROePAS search returns all rows in one call: `rows=10000` works (2,000 and 5,000 work too). The total changes between calls (9,050, 8,959): two index states answer in turn. We merge 3 calls by ID (9,053 rows). Checked 2026-12-07.
- [-] ROePAS procedure data as JSON: `/pduroApi/public/procedures/<uuid>` is public, but the numeric ID of the search has no link to the UUID. The UUID is only on the page. A JSON call would double the requests (12,000), so we parse the HTML page. Checked 2026-12-07.
- [-] ROePAS sitemap (`/apisys/sitemap.xml`): 6,371 procedure and 101 information page URLs, no institutions, and the host in the links is an internal IP. The search list is the better source. Checked 2026-12-07.
- [-] JSON API of serviciipublice.gov.ro: none is public. `/api/public/*` serves only feedback, captcha and the assistant;
      `/api/health` returns 404. Checked 2026-12-05.
- [-] Larger list pages: `pageSize`, `limit`, `perPage` and `size` have no effect; the list is fixed at 20 rows. Checked 2026-12-05.
- [-] Argus as the engine for this job: too large for one known site with a fixed structure. A small script is enough. Decided 2026-12-05.
- [-] One detail page for each service: not possible for 268 services. Services with equal names get equal slugs (61 slugs, 332 list rows),
      and `/serviciu/<id>` returns 404. The page serves one service only (its ID is in the RSC payload as `serviceId`).
      The other services keep the list fields only (`detail_available=false` in `data/services.json`). Checked 2026-12-05.
- [-] Life and business events as a link to services: all 82 events show "0 de servicii". The `life_events` and `business_events` fields stay empty. Checked 2026-12-05.
- [-] "Vezi pașii în detaliu", "Vezi lista completă", "Vezi modalități de plată", "Vezi locații": no other URL. The full text is in the page; CSS cuts the height (`max-h-52`) and the button expands it. Checked 2026-12-05.
