# Brief: SQLite database and MCP server for CNSP services

Owner of the brief: Opus, 2026-12-05. Builder: Sonnet.
Goal: (1) one SQLite file built from `data/`, and (2) a read-only MCP server that finds a public service from a question in Romanian.

## 1. Context

- Input: `data/services.json` (3,354 services, full records), `data/institutions.csv` (568), `data/domains.csv`, `data/life_events.csv`, `data/business_events.csv`, `data/meta.json`. See `docs/briefs/scrape-cnsp.md` and the activity log for the fields.
- 271 services have `detail_available=false`: only list fields. Their `url` is a page that shows another service. Do not show that page's details as theirs.
- Prior art to copy (read it, do not import it): the Baby INA MCP server, `ina/server.py` of the awesome-civtech-ro repository and `tools.py`.
  It pins `mcp==2.3.0`, uses the low-level `mcp.server.Server` with `on_list_tools` / `on_call_tool`, and returns a JSON envelope as text plus `structured_content`.
  Its `fold()` (lower case, NFKD, no diacritics) and its stemmers (`prefix5`, `suffix`) are the pattern for the query side.
- Before you write code against the `mcp` SDK, check its API with Context7 for version 2.3.0. Say what you checked.

## 2. Database (`scripts/build_db.py` → `data/cnsp.sqlite`)

- Build from `data/` only. Never fetch. Write to a temporary file, then rename. The file is not in git: add `data/*.sqlite` to `.gitignore`.
- Tables (snake case, integer IDs from the source):
  - `services` — one row for each service, every scalar field of `services.json`.
  - `service_categories(service_id, category)`, `service_documents(service_id, pos, text)`, `service_steps(service_id, pos, text)`,
    `service_channels(service_id, pos, type, recommended, url, address)`.
  - `institutions(id, name, type, parent_id, parent_name, services_count, url)`.
  - `domains`, `events(kind, slug, name, "group")`, `meta(key, value)` (source, run date, counts, build version).
  - `services_fts` — FTS5, `tokenize = "unicode61 remove_diacritics 2"`. Columns: `name`, `categories`, `short_description`, `institution_name`, `domain`, `result`.
    Test that "ș", "ş", "ț", "ţ", "ă", "â", "î" all fold to the plain letter.
- Placeholder institutions: CNSP has test rows, all with 0 services: 2294 "Institutie centrala exemplu", 2312 "Institutie test",
  2743 "Institutie subordonata exemplu", 2814 "Institutie subord test". In `scripts/scrape.py parse`, add a column `is_placeholder` (true for these four,
  by a name rule on "test" / "exemplu" as whole words, checked against this list) to `data/institutions.csv`, and copy it into the table.
  Keep the rows: the IDs stay complete. The MCP tools hide placeholder rows. (ciulei asked for this flag for the org.gov2.ro crosswalk.)
- Indexes on the foreign keys. Run `PRAGMA integrity_check` and the row counts at the end; print them.

## 3. Search (`scripts/search.py`, a module that the server and the eval use)

- `find_services(query, institution_id=None, digitisation_level=None, domain=None, limit=10)`.
- Query side: fold the text, drop Romanian stop words (a short list in the module: de, la, pentru, cum, ce, un, o, si, sau, cu, in, din, pe, vreau, sa, ...),
  make each token a prefix term, join with OR, and rank with `bm25()` and column weights.
- Choose the stemmer and the weights by measurement, not by taste (section 5). Start with `name` 10, `categories` 4, `institution_name` 3, `short_description` 2, `domain` 2, `result` 1.

## 4. MCP server (`scripts/mcp_server.py`, stdio only)

Tools, all read-only (`readOnlyHint: true`), with input schemas and limits (query ≤ 300 chars, `limit` 1..25):

| Tool | Input | Output |
|---|---|---|
| `find_services` | `query`, optional `institution_id`, `digitisation_level`, `domain`, `limit` | ranked list: `id`, `name`, `institution`, `digitisation_level`, `domain`, `url`, `detail_available`, a short snippet |
| `get_service` | `id` or `slug` | the full record, the institution and its parent chain |
| `find_institutions` | `query`, `limit` | `id`, `name`, `parent_name`, `services_count` |
| `get_institution` | `id` | the record, the parent chain, the children, and its services (`id`, `name`, level), at most 200 |
| `list_facets` | none | digitisation levels and domains, with counts |

- Each answer carries `source`: "Catalogul Național al Serviciilor Publice (serviciipublice.gov.ro), ADR", the snapshot date from `meta`, and the note that the data is for orientation only (the site says the same). Each service carries its official `url`.
- The server instructions (Romanian and English, short) tell the client: rewrite the user's question as key words in Romanian; check `detail_available`; send the user to the official URL.
- Open the database read-only (`file:...?mode=ro`). No network. No call log (stdio, local use).
- README: one line to register it in Claude Code (`claude mcp add ...`), and one example question.

## 5. Evaluation (`scripts/eval_search.py`, `data/eval/gold.csv`)

- Write 30 questions in a citizen's own words. Do not copy the service names. Examples of the kind: "cum îmi fac pașaport", "vreau să înmatriculez o mașină second hand", "certificat de cazier pentru angajare", "autorizație de mediu pentru o fermă".
  Cover at least 10 different domains. Include 5 questions without diacritics and 3 with typos.
- For each question, list the IDs of the correct services (one or more). Find them by reading the data, not by running the search.
- Measure hit@1, hit@5 and MRR for each stemmer (`exact`, `prefix5`, `prefix6`, `suffix`) and two weight sets. Choose the best. Put the table in the activity log.
- Say clearly that the builder wrote the gold set, so the scores can be optimistic. The owner can review `gold.csv` later.

## 6. Constraints

- Python 3 with `uv`. Dependencies: `mcp==2.3.0` only. The rest is the standard library (`sqlite3` has FTS5 on macOS; check it).
- Tests: `tests/` with offline tests for the build (counts, folding) and for the search (3 known questions). No network in tests.
- Deterministic build: the same `data/` gives the same rows.
- Write only inside this repository. Do not commit. No paid LLM calls.
- Another agent may edit `docs/backlog.md` and `docs/activity-log.md` at the same time. Read each file again just before you edit it, and make small edits.

## 7. Done when

- `uv run scripts/build_db.py` builds `data/cnsp.sqlite` with the counts of `data/meta.json`.
- The MCP server starts with stdio, lists the 5 tools, and answers 3 example questions from a small client script or the MCP inspector. Show the output in the report.
- The evaluation table exists; hit@5 is at least 0.8 or the report explains why not and what would help (for example synonyms or embeddings).
- The backlog and the activity log are updated (Done / Hard / Decided, with the measured numbers).

## 8. Stop and ask

- If FTS5 is missing in the local Python `sqlite3`.
- If `mcp==2.3.0` does not install or its API differs from Baby INA's use.
- If hit@5 stays below 0.6 for all variants: report, do not add embeddings or an LLM.

## Out of scope (backlog)
HTTP transport, public deploy (needs the owner's yes and a licence check of the CNSP data), call logging, embeddings, the explorer UI.
