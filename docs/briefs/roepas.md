# Brief: ingest ROePAS (roepas.ro), the second catalogue of ADR

Owner of the brief: Opus, 2026-12-07. Builder: Sonnet. The owner approved the full fetch (about 6,200 requests) on 2026-12-07.
Goal: get the ROePAS procedures, institutions and information pages into `data/roepas/`, and measure the overlap with CNSP.
ROePAS lists local services (city halls, county bodies). CNSP does not. Our search answers those questions only with a scope note today.

## 1. Facts (Opus survey in Chrome, 2026-12-07)

- ROePAS is the "Punct unic de acces la servicii publice" of ADR, the national point of the EU Single Digital Gateway (Regulation (EU) 2018/1724). It runs on Liferay, with Keycloak login.
- `robots.txt` forbids only `/auth/`. Sitemap: `https://roepas.ro/apisys/sitemap.xml`.
- A public JSON search: `GET /search/search?q=*:*&lang=ro&rows=N&start=K&wt=json&defType=edismax&q.alt=*:*`.
  The answer has `results`, `total`, `facets`, `qtime`, `meta`. `meta.facetLabels` names the IDs (domains 99, categories 394, types 3, counties 86, cities 3,550).
- On 2026-12-07: `total` 9,050. Types: 1 procedura 6,076; 2 institutie 2,875; 3 pagina informativa 99.
  Availability: online 4,199; partial online 119; offline 1,758. 42 counties, at least 100 cities. One earlier call gave 8,959; the cause is not known.
- A result row has: `id`, `name`, `description`, `categoryId/Label`, `domainId/Label`, `typeId/Label`, `availabilityTypeId/Label`, `countyId/Label`,
  `cityId/Label`, `institutionName`, `proceduresCount`, `onlineProceduresCount`, `annexes`, `targetAudience`, `areas`.
- Detail pages: `/ro/e/servicii/549159/{id}` (procedure), `/ro/e/institutie/549157/{id}` (institution), `/ro/e/templatepaginainformativav4/549159/{id}` (information page).
  A procedure page has: the required documents (with the flags "obligatoriu", "cu semnătură digitală"), the official forms ("Formular tipizat", download link),
  the documents issued, the time limits, the legal acts, the appeal route, the last update, the institution contact, and "Lansează solicitare" (online application).
- Test data is present: domain "test", category "categorie test". Flag it as CNSP flags its placeholders.
- tipizatul.eu (civic, MIT, github.com/iamandiradu/tipizatul.eu) makes ROePAS forms fillable in the browser: 3,575 procedures, 154 with fillable forms.

## 2. Build

1. Survey first (at most 30 requests): the largest `rows` value that the search accepts; whether the detail page loads its data from a JSON call
   (read the network requests); the sitemap. Prefer JSON over HTML. Write the result in the activity log before the full fetch.
2. `scripts/roepas.py fetch|parse`, with the same pattern as `scripts/scrape.py`: cache in `cache/roepas/`, 1 request each second, retries, `--limit`, `--debug`.
   List with the search endpoint (all pages). Then fetch one detail for each procedure. Do not download the form PDFs; keep their URLs.
3. Output (deterministic, sorted): `data/roepas/procedures.json` and `.csv`, `institutions.csv`, `info_pages.csv`, `labels.json` (facet labels), `meta.json`.
   Fields of a procedure: the list fields, plus documents (text, required, signed), forms (name, URL), issued documents, time limits, legal acts, last update, `apply_url`.
4. Overlap with CNSP: match procedures to CNSP services by folded name and institution name. Report exact, close and no match. Do not merge the catalogues.
5. Update `README.md` (a short section), `docs/backlog.md` and `docs/activity-log.md`.

## 3. Constraints and stop

- Standard library and `selectolax` only. Do not change `scripts/scrape.py`, the DB or the MCP server. Search integration comes in a later brief, after the overlap numbers.
- Stop and report if the survey shows that detail data needs login, or on HTTP 403 or 429, or if more than 5 % of the requests fail.
- Do not commit. Opus reviews and commits.
