# Brief: search quality — word forms, rank 1 and the confidence rule

Owner of the brief: Opus, 2026-12-07. Builder: Sonnet. The owner asked for this work on 2026-12-07.
Goal: the right service at rank 1 more often, and `confidence` `high` only when the first result answers the question.

## 1. Facts (Opus, measured on 2026-12-07, data of 2026-12-06)

- `find_services("cum îmi fac pașaport")` gives: 2050 (opinion for cult leaders with a diplomatic passport) `high`, 575 "Documente de călătorie" `high`,
  322 (European firearms pass) `high`, 1905, 288, 3104. Service 291 "Eliberarea pasapoartelor simple electronice/ simple temporare" is not in the top 6.
- Cause 1, word forms: the stemmer is a 5-letter prefix (`pasap`). "pașaport" gives `pasap`; "pașapoartelor" gives `pasap` too, but the bm25 rank
  prefers short names and many hits. Check this; do not assume it. Other Romanian alternations: o/oa (pașaport/pașapoarte), e/ea (certificat/certificate is fine,
  but "cerere/cereri"), consonant changes (t/ț, d/z, s/ș: "student/studenți", "brad/brazi"). The table `SYNONYMS` in `scripts/search.py` handles 2 such cases by hand.
- Cause 2, confidence: `confidence()` gives `high` when the result holds min(2, N) of the N query words. A one-word question ("pașaport") makes every hit `high`.
- The evaluation (`scripts/eval_search.py`, `data/eval/`): dev `gold.csv` 30 questions, `dev_none.csv` 6, `holdout.csv` 10. Baseline: dev h@5 0.967, holdout h@5 0.800.
  The passport question counts as a hit because 575 is in the top 5. The sets are too small to show rank-1 problems.

## 2. Work

1. **Measure first.** Add to `gold.csv` at least 20 new dev questions of common citizen tasks (passport, ID card, driving licence, car registration, criminal record,
   pension, unemployment benefit, birth certificate, company registration, ANAF certificate, and others). Write each question before you look at the results.
   Choose the gold IDs from the data, not from the search answer. Add at least 6 questions to `dev_none.csv` (local services, private matters).
   Do not change `holdout.csv` and do not tune on it. Report holdout numbers only at the start and the end.
2. Record the baseline with the new sets (h@1, h@5, MRR, dev_none).
3. **Word forms.** Try at most 3 approaches; keep the best on dev h@1 and MRR. Examples: a short list of Romanian alternation rules applied to both the index terms and
   the query; a second FTS column with folded stems; a name-match bonus for a stem hit in the name. The simplest one that works wins. Prefer rules over hand synonyms.
4. **Rank 1.** A long name that mentions the term in passing (2050) must not beat a short name that is about the term (291, 575).
   Look at the bm25 weights, the phrase bonus and a "head noun" or "first words of the name" bonus. Measure each change.
5. **Confidence.** Change the rule so that dev answers at rank 1 stay `high`, and `dev_none` answers are `low`.
   A one-word query must not make everything `high`. Possible signals: the query word in the first words of the name; the score gap between rank 1 and rank 2.
   Give the rule in one docstring with the numbers that chose it.
6. Update `README.md` only if the behaviour that a user sees changes. Add an entry to `docs/activity-log.md` with a table: step, dev h@1, h@5, MRR, dev_none, holdout.
   Update `docs/backlog.md` (the line about "cum îmi fac pașaport").

## 3. Constraints

- Change only `scripts/search.py`, `scripts/eval_search.py`, `data/eval/`, `tests/`, `README.md` and `docs/`.
  Do not change `scripts/mcp_server.py`, `scripts/build_db.py` or the DB schema. A ROePAS agent works on those files in another worktree.
  If the best word-form approach needs a schema change, stop and report the numbers. Do not build it.
- Standard library only. No new dependency, no model calls.
- The tools keep their names, arguments and fields. `confidence` stays `high` or `low`.
- All tests pass (`uv run python -m unittest discover -s tests`). Do not commit. Opus reviews and commits.

## 4. Done, stop

- Done when dev h@1 is higher than the baseline, dev h@5 and holdout h@5 do not drop, and dev_none is at least as good as the baseline.
- Stop and report if no approach improves dev h@1 after 3 tries.
- Report (at most 25 lines): the table, the chosen rule for each step and why, the passport query before and after, and what you assumed.
