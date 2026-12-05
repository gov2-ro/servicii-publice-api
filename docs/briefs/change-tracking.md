# Brief: change tracking between runs, and the CNSP ID stability check

Owner of the brief: Opus, 2026-12-06. Builder: Sonnet, in a git worktree.
Goal: compare two runs of the scraper by ID. Show the new, removed and changed services and institutions.
Measure whether the CNSP IDs stay the same between runs. ciulei (`data/cnsp-org/crosswalk.csv`) and org.gov2.ro key on these IDs.

## 1. Facts

- The scraper output in `data/` is deterministic (sorted, no time stamps except `meta.json`). The last run is in git (`HEAD`, run date 2026-12-05).
  Git holds the old snapshot. Do not copy snapshots into the repository.
- `cache/` is gitignored. A worktree starts with an empty `cache/`, so `scripts/scrape.py fetch` fetches everything again.
  The cache of the main folder stays unchanged. This is intentional.
- A full fetch is about 3,961 requests at 1 request each second (about 70 minutes, 350 MB). The owner approved one full run for this work (2026-12-06).

## 2. Build

1. `scripts/diff_runs.py`:
   - `--old` is a directory or `git:<ref>` (read the files with `git show <ref>:data/<file>`). Default: `git:HEAD`.
   - `--new` is a directory. Default: `data/`.
   - It reads `services.json`, `institutions.csv` and `meta.json` of each side.
   - For services and for institutions: `added` (IDs), `removed` (IDs), `changed` (ID and the names of the changed fields). Compare all fields, lists included.
   - **ID stability.** The identity of a service is (folded name, institution_id). The identity of an institution is its folded name. Use `fold()` of `scripts/search.py`.
     - `same_id_other_identity`: the ID exists on both sides, but the identity differs.
     - `renumbered`: a removed ID and an added ID have the same identity.
     - Report the counts and the IDs, for services and for institutions.
   - It writes `data/changes/<old_run_date>_<new_run_date>.json` (sorted keys, indent 1) and prints a summary of at most 15 lines.
   - It exits 0. A change is not an error.
2. `tests/test_diff_runs.py`: small fixtures in a temporary folder. Test added, removed, changed, renumbered and same_id_other_identity.
3. Run the scraper in the worktree: `uv run scripts/scrape.py fetch`, then `parse`. Run the fetch in the background and check it from time to time.
   Then `uv run scripts/build_db.py`, the tests, and `uv run scripts/eval_search.py`.
4. Run `uv run scripts/diff_runs.py` (old `git:HEAD`, new `data/`). Keep the output file.
5. Add the diff command to "How to run" in `README.md`. Update `docs/backlog.md` (the change tracking line) and add an entry to `docs/activity-log.md`.
   Record the fetch numbers (requests, time, failures, retries), the diff counts, the stability counts, and the eval numbers if they moved.

## 3. Constraints

- Standard library only. Change only `scripts/diff_runs.py`, `tests/test_diff_runs.py`, `data/` (the new run and `data/changes/`), `README.md` and `docs/`.
  Do not change `scripts/scrape.py`. If the scraper fails on changed pages, stop and report.
- Do not write into `~/devbox/gov2/ciulei` or `~/devbox/gov2/institutii-publice`. Do not message other sessions. Opus tells ciulei.
- Commit in the worktree branch, with one commit for the code and one commit for the new data. Opus reviews and merges.

## 4. Done, stop

- Done when the tests pass, the new run parses with 0 failed URLs (or the failures are listed), and the diff file exists with the stability counts.
- Stop and report if more than 5 % of the requests fail, if the site blocks the client (HTTP 403 or 429 in a row), or if the counts fall by more than 10 %.
- Report: the diff summary, the stability counts with up to 10 example IDs, and what you assumed.
