# Brief: scrape the CNSP catalogue (serviciipublice.gov.ro)

Owner of the brief: Opus, 2026-12-05. Builder: Sonnet.
Goal: one complete, re-runnable snapshot of all services, institutions and taxonomies on
https://serviciipublice.gov.ro/ (CNSP — Catalogul Național al Serviciilor Publice, run by ADR).

## 1. What we know about the source (measured 2026-12-05)

- The site is a Next.js app (App Router). Pages are server-rendered. The data is in the HTML and in the
  RSC payload (`self.__next_f.push([1,"..."])` script chunks).
- The backend (NestJS + PostgreSQL) is not public. `/status` shows `GET /api/health` → 404.
  The JS bundles name only `/api/public/feedback`, `/api/public/captcha` and `/api/public/assistant/route`.
  `/api/public/services`, `/api/public/institutions` and similar paths return 404. **There is no data API. Parse HTML.**
- `robots.txt` and `sitemap.xml` return 404. No crawl rules are published.
- Counts on the site: **3,354 services**, **568 institutions**.

| Page | URL | Content |
|---|---|---|
| Service list | `/servicii?page=N`, N = 1..168 | 20 rows per page. Each `<tr>` has a React key that is the numeric service ID (example: `"3396"`). Columns: name + link, institution, digitisation level, domain. Page size parameters (`pageSize`, `limit`, `perPage`, `size`) have no effect. |
| Service detail | `/serviciu/<slug>` | See section 3. About 90 KB per page. |
| Institution list | `/institutii?page=N`, N = 1..19 | 30 rows per page. |
| Institution detail | `/institutii/<id>` | Name, type (example: "Instituție publică"), parent ("În subordinea: /institutii/<id>"), the full list of its services with no pagination (up to 2.2 MB). No CUI/CIF on the page. |
| Domains | `/domenii` and `/servicii?domainSlug=<slug>` | The RSC payload of `/servicii` holds the domain filter: `{"id","slug","name","description","servicesCount"}`. About 160 domains; 88 have 0 services. |
| Life events | `/evenimente-viata`, `/evenimente-viata/<slug>` | Example slugs: `nastere`, `deces`, `adoptie`, `alocatie-copil`. |
| Business events | `/evenimente-business`, `/evenimente-business/<slug>` | Not inspected yet. |

Ad-hoc probe files are in the Opus scratchpad, but they can be gone. Fetch again if needed.

## 2. Constraints

- Python 3, run with `uv` (`pyproject.toml`). Use the standard library for HTTP (`urllib`).
  You may add **one** parsing library (`selectolax` or `beautifulsoup4`) if `html.parser` is clumsy. Say which one and why.
- Be polite: **1 request per second at most**, one connection, a clear User-Agent
  (`gov2.ro CNSP mirror (+https://gov2.ro)`), retry with backoff on 429/5xx, stop after 5 errors in a row.
  Total is about 4,150 requests, so a full run takes about 70 minutes.
- Cache every raw response under `cache/` (already in `.gitignore`), one file per URL.
  A second run reads the cache and does not fetch again, unless the builder passes `--refresh`.
- The parse step reads only the cache. It never fetches. So the parser can change and re-run offline.
- Output is deterministic: sort the rows by ID, write no timestamps in CSV files.
  Put the run date and the counts in `data/meta.json` only.
- Add a `--debug` flag with verbose logging, and a `--limit N` flag for a short test run.
- Write all files inside this repository. Do not write into `~/devbox/gov2/institutii-publice` or `~/devbox/gov2/ciulei`.

## 3. Fields to extract

### Service (`data/services.json` full, `data/services.csv` flat)
- `id` (from the list row key), `slug`, `url`, `name` (full, from the detail `<h1>`), `short_description`
- `institution_id`, `institution_name`
- `digitisation_level` (examples: "Parțial online", "Parțial online cu taxă")
- `domain` (the breadcrumb / list column), `categories` (list)
- `beneficiaries`, `who_can_apply`, `fee` (text), `fee_free` (bool if clear)
- `legal_basis` (text), `info_url`, `access_url` ("Accesează serviciul")
- `required_documents` (list; empty when the page says "Informație indisponibilă momentan.")
- `steps` (list). Check if the "Vezi pașii în detaliu" content is in the page or on another URL.
- `term_average_days`, `term_max_days` (numbers if the text is "Termen mediu de soluționare: 3 zile. Termen maxim: 10 zile."), plus the raw text
- `channels` (list of `{type: online|ghiseu|…, url, address}`). Check if "Vezi locații" content is in the page.
- `result` ("Rezultat"), `last_updated` (ISO date, from "Ultima actualizare", Romanian month names)
- `life_events`, `business_events` (slugs, joined from section 3 taxonomies)

In the CSV, join list fields with ` | `. Keep the JSON as the complete record.

### Institution (`data/institutions.csv`)
`id`, `name`, `type`, `parent_id`, `services_count`, `url`.
This file is the input for a later crosswalk to org.gov2.ro (done in ciulei, not here).

### Taxonomies (`data/domains.csv`, `data/life_events.csv`, `data/business_events.csv`)
`id` (if present), `slug`, `name`, `services_count`, and for events the list of service slugs.

## 4. Steps

1. Write `scripts/scrape.py` with sub-commands `fetch` and `parse` (or two scripts; keep it small).
2. Run `fetch --limit 3` and `parse`, read the output by eye, then fix the parser.
3. Run the full fetch (about 70 minutes; run it in the background).
4. Run `parse`. Check: number of services = 3,354 (or the number on the site that day);
   number of institutions = 568; every service has an `institution_id` that is in `institutions.csv`.
5. Write a short field-coverage report: for each field, the share of services where it is not empty.
   Put it in the activity log entry.

## 5. Done when

- `data/` holds the files of section 3, and the checks of step 4 pass, or the report explains each difference.
- `README.md` has a 5-line "How to run" section.
- `docs/backlog.md` items are updated and `docs/activity-log.md` has an entry (Done / Hard / Decided, with the measured numbers: request count, run time, errors, coverage).

## 6. Stop and ask

- If the site blocks the crawler (403, captcha, Cloudflare challenge) — do not try to get around it.
- If the counts differ from the site by more than 1 %.
- If a step needs a change outside this repository, or a second dependency.

## Out of scope (later items in the backlog)
Change tracking between runs, SQLite, the crosswalk to org.gov2.ro, the MCP server, other platforms.
