# Brief: platforms, round 2 — new platforms and the unprofiled register

Owner of the brief: Opus, 2026-12-06. Builder: Sonnet.
Goal: add the public digital platforms that CNSP does not link to, and profile them. Then profile the hosts of the register that have no profile.
Tools: `scripts/platforms.py` and the `/platform` procedure in `.claude/skills/platform/SKILL.md`. Read both first.

## 1. Facts

- `data/platforms.csv` has 93 hosts (`source=cnsp`). 3 have a profile: portal.rna.ro, cna.ro, edirect.e-guvernare.ro.
- Periplus (`~/xdev/t/scraping/periplus`) reads its contact from its own `periplus.toml`. Never copy or print that contact.
- The civtech catalogue `~/devbox/gov2/awesome-civetch/data/` (`proiecte.csv`, `orgs.csv`) lists civic and public projects. Read it; do not change it.

## 2. Work

1. **New platforms.** Start with these three: ghiseul.ro, ANAF's online account SPV (find the real host of the login page, for example `pfinternet.anaf.ro` or `epatrim.anaf.ro`; do not log in), hub.mai.gov.ro.
   Then find more candidates: the public-administration platforms in the civtech catalogue, and national e-services that you know (for example: e-factura, ROeID, aici.gov.ro, the ANCPI ePay, the CNAS PIAS, the ONRC portal, data.gov.ro).
   A candidate must be run by a Romanian public body and serve citizens or firms. Skip NGO and private projects.
   Add at most 25 new hosts (`add`, `source=manual`). Use `--institution-id` only when the CNSP institution is clear. Give the source of each candidate in `notes`.
2. **Profile.** Profile each new host with `profile <host>`. Then profile the 90 unprofiled CNSP hosts (`profile --all-unprofiled`, the owner asked for it on 2026-12-06).
   One host at a time, polite mode, `--no-slow`. Run the long batch in the background and check it from time to time.
3. **Summary.** Add `docs/platforms-summary.md`: a table with one row for each class of `profile_status` (count, example hosts),
   the hosts that forbid robots or show a challenge, and the 10 most-linked CNSP hosts with their status. Keep it under 80 lines.
4. Update the "Platforms" section of `README.md` (counts only). Update `docs/backlog.md` (the line "Find other platforms") and add an entry to `docs/activity-log.md`
   with the counts, the time, the failures, and the candidates you skipped with the reason.

## 3. Constraints

- No `--impersonate`, no network bypass, no login, no form submit. Do not change the Periplus repository or its `periplus.toml`.
- Change only `data/platforms.csv`, `data/platforms/`, `docs/platforms-summary.md`, `README.md` and `docs/`. A bug in `scripts/platforms.py`: fix it only if the fix is under 10 lines, and report it.
- Another agent works in the same folder on `scripts/mcp_server.py` and `deploy/`. Do not touch those files. Edit `docs/backlog.md` and `docs/activity-log.md` with small edits; read again if an edit fails.
- Do not commit. Opus reviews and commits.

## 4. Done, stop

- Done when each new host and each CNSP host has a `profile_status` (or a recorded error), and the summary exists.
- Stop and report if Periplus fails on 5 hosts in a row with the same error, or if a host answers with HTTP 429.
- Report: the new hosts (host, name, source), the status counts, the failures, and what you assumed.
