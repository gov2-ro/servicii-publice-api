# Brief: ROePAS in the database and the MCP server

Owner of the brief: Opus, 2026-12-07. Builder: Sonnet. The owner asked for this work on 2026-12-07.
Goal: the MCP server answers questions about local services (city hall, county bodies) from ROePAS, and says which catalogue each answer comes from.

## 1. Facts

- `data/roepas/procedures.json` (in git): 6,079 procedures, 6,070 with detail. Fields: `id`, `name`, `description`, `institution_name`, `county`, `city`,
  `domain`, `category`, `availability`, `documents`, `forms`, `issued_documents`, `time_limits`, `legal_acts`, `appeal`, `fees`, `last_update`, `apply_url`,
  `contact`, `url`, `is_test`, `detail_available`. Also `institutions.csv` (2,875), `info_pages.csv` (99), `overlap.csv`. Brief of the ingest: `docs/briefs/roepas.md`.
- Most procedures are in Bucharest (1,294) and come from city halls (Constanța 188, Oltenița 71, Lugoj 57); MAI has 149, ANSVSA 98.
- The overlap with CNSP is a lower bound: 0 exact, 64 close. ROePAS adds suffixes such as "- Sector 1" and names other institutions
  (ROePAS "Pașaportul european pentru arme de foc … - Sector 1" under MAI is CNSP 322 under Poliția Română).
- The server (`scripts/mcp_server.py`, v1.2.0) has 5 tools over `data/cnsp.sqlite` (built by `scripts/build_db.py`). It runs public at
  `https://api-servicii.gov2.ro/mcp` since 2026-12-07. `deploy/deploy.sh` and `tests/test_mcp_http.py` check for exactly 5 tools.
- The search (`scripts/search.py`): FTS5 + bm25, a 5-letter prefix stemmer, `fold()`, synonyms, `confidence`. Another agent changes `scripts/search.py` now
  (brief `docs/briefs/search-confidence.md`). Import from it; do not edit it.

## 2. Decisions (Opus)

| Item | Decision | Why |
|---|---|---|
| Tools | `find_services` stays CNSP only. New: `find_local_services(query, county, city, limit)` and `get_procedure(id)`. | The CNSP evaluation stays valid. A separate tool with place filters is clearer for a client. |
| Data | New tables in the same `cnsp.sqlite`: `roepas_procedures` and an FTS5 table. Test rows (`is_test`) are left out. | One file to deploy. |
| Place | `county` and `city` are filters (folded match). Also detect a county or city name in the query; use it as a filter only when it is unique. | "autorizație de construire Constanța" is a common question. |
| Source | Each result has `source` ("ROePAS, Autoritatea pentru Digitalizarea României") and `url`. Keep the orientation note. | The user must know where the answer comes from. |
| Cross-link | `find_services` and `get_service` add `scope_note` text that names `find_local_services`. `get_procedure` gives `cnsp_id` when a match is sure. | A client finds the other catalogue. |
| Size | `get_procedure` returns documents, forms (name, URL), issued documents, time limits, fees, legal acts, apply URL, contact. Cut long text at 2,000 characters for each field. | Answers stay small. |

## 3. Work

1. **Overlap again.** Fold the names and remove place suffixes ("- Sector N", "- <county>", "- Primăria …"). Match by name without the institution, then by name ratio.
   Write `data/roepas/overlap.csv` again with a `method` column. Check 30 random matches by hand and give the precision. This sets `cnsp_id`.
2. **Evaluation.** Write `data/eval/roepas_gold.csv` (at least 25 local questions, some with a place) and `data/eval/roepas_holdout.csv` (at least 8).
   Write each question before you look at the results. Choose the gold IDs from the data. Several right IDs are allowed (the same procedure in many city halls).
   Extend `scripts/eval_search.py` with these sets. Do not tune on the holdout.
3. `scripts/build_db.py`: add the ROePAS tables. `scripts/search_roepas.py`: the search for the new tool (reuse `fold`, `stem`, `query_groups` from `scripts/search.py`).
   Measure at least the 5-letter prefix and one weight set; report h@1, h@5, MRR.
4. `scripts/mcp_server.py`: the 2 tools, the server instructions (sources: CNSP and ROePAS, data dates), the cross-link notes. Version 1.3.0.
   Update the tool count in `tests/test_mcp_http.py` and `deploy/deploy.sh` (5 to 7). Add tests for both tools and for a place filter.
5. Check the size of `cnsp.sqlite` and of the tarball (`bash deploy/pack.sh`). Report both.
6. Update `README.md` (MCP section, Related catalogues), `docs/backlog.md` and `docs/activity-log.md`.

## 4. Constraints

- You work in a separate git worktree. Do not edit `scripts/search.py`. Standard library and `selectolax` only.
- Do not deploy, do not connect to the VPS, do not push. Do not commit. Opus reviews, merges and commits.
- The CNSP evaluation must not change (run `scripts/eval_search.py` before and after; the CNSP numbers must be equal).

## 5. Done, stop

- Done when all tests pass, the ROePAS eval has a baseline, `pack.sh` makes a tarball, and the docs are updated.
- Stop and report if the DB grows over 100 MB, or if a step needs a change in `scripts/search.py`.
- Report (at most 25 lines): the overlap numbers and precision, the eval table, the DB and tarball sizes, example answers for 3 questions, and what you assumed.
