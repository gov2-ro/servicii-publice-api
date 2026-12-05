# Brief: register of public platforms, with a profile command

Owner of the brief: Opus, 2026-12-05. Builder: Sonnet.
Goal: keep one list of the public digital platforms (portals, e-services), seeded from the CNSP data.
Add one command so that the owner can add a platform that they find, see if we know it already, and profile it.

## 1. Context

- CNSP services link to about 95 distinct hosts (in `access_url`, `info_url` and `channels[].url` of `data/services.json`).
  Top: portal.rna.ro (446 services), cna.ro (28), raportare.anpm.ro (21), cnc.gov.ro (8), edirect.e-guvernare.ro (5).
  Some values are dirty: a trailing `;` or `)`, several URLs in one field.
- Many known platforms are not in CNSP (examples to check: ghiseul.ro, anaf.ro / SPV, hub.mai.gov.ro, e-guvernare.ro). Do not invent them; the owner adds them with the command.
- The profiler exists: **Periplus**, `~/xdev/t/scraping/periplus` (read its `README.md` and `docs/HANDOFF.md`).
  CLI: `periplus profile INPUT --db PATH [--contact ...] [--no-slow]`, then `periplus export --format json|csv`.
  Its `periplus.toml` in its own folder holds the owner's contact address. **Do not copy that address into this repository**; run Periplus so that it reads its own settings, or pass the value at run time from that file.
- Do not change the Periplus repository. If Periplus cannot do a step, stop and report.

## 2. Data (`data/platforms.csv`)

Columns: `host` (key, lower case, no `www.`), `url`, `name`, `institution_id` (CNSP id if known), `source` (`cnsp` or `manual`),
`cnsp_services` (number of CNSP services that link to the host), `profile_status` (Periplus status class, empty if not profiled), `notes`.
Sorted by `host`. No timestamps in the CSV.

- A `cnsp` row comes from the data; a run of `seed` recomputes it. A `manual` row comes from the owner; `seed` never deletes or changes its `name`, `institution_id` or `notes`.
- `institution_id` for a `cnsp` row: the institution that owns most of the services that link to the host. Leave it empty when it is not clear (no institution has more than half).
- A host that CNSP only links for information (a news site, a university site) is still a row. Do not judge "platform or not" in code; the owner can add a note.

## 3. Command (`scripts/platforms.py`)

- `seed` — read `data/services.json`, clean and split the URLs, compute the rows, merge them into `data/platforms.csv`. Print the counts (new, changed, unchanged).
- `check <url or host>` — normalise the host. Say whether it is known: in `platforms.csv` (print the row), or a CNSP link (print the number and 3 example services), or a sub-domain or parent domain of a known host. No network.
- `add <url> [--name ...] [--institution-id N] [--note ...]` — run `check` first. If the host is new, add a `manual` row. If it is known, print the row and change nothing.
- `profile [host ...] [--all-unprofiled]` — write a Periplus input file for the hosts, run Periplus with `--db cache/periplus.sqlite` and `--no-slow`, export JSON to `data/platforms/<host>.json`, and write the status class back to `profile_status`.
  Use the polite default fetch mode only. Never `--impersonate`.
- Add a Claude Code project skill `.claude/skills/platform/SKILL.md`, so that the owner can type `/platform <url>` in a session here.
  The skill runs `check`, then `add` if the host is new, then `profile` for that host, and gives a 5-line summary (known or new, status, robots rules, technology, the CNSP services that link to it).

## 4. Constraints

- Python 3 with `uv`, standard library only. Periplus runs as its own `uv` project.
- Write only inside this repository (`cache/periplus.sqlite` is gitignored with `cache/`). Do not commit. No paid LLM calls.
- Another agent may edit `docs/backlog.md` and `docs/activity-log.md` at the same time. Read each file again just before you edit it, and make small edits.
- Test `profile` on 3 hosts only (portal.rna.ro, cna.ro, edirect.e-guvernare.ro). Do not profile all hosts in this brief.

## 5. Done when

- `seed` gives `data/platforms.csv`; report the number of hosts and the 10 dirty values that the cleaning fixed.
- `check`, `add` and `profile` work on the 3 test hosts; show the output in the report.
- The skill exists and its steps work when you run them by hand.
- README: 4 lines "Platforms". The backlog and the activity log are updated.

## 6. Stop and ask

- If Periplus fails on the 3 test hosts, or it needs a setting that is not in its `periplus.toml`.
- If a step needs a change in the Periplus repository.
