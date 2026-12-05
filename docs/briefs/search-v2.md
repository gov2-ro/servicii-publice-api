# Brief: search v2 — phrase boost, duplicate grouping, synonyms, scope note

Owner of the brief: Opus, 2026-12-05. Builder: Sonnet.
Goal: fix the four weak points that the review of `docs/briefs/db-and-mcp.md` found. Change only `scripts/search.py`, `scripts/mcp_server.py`,
`scripts/eval_search.py`, `data/eval/`, `tests/` and the docs.

## 1. Findings of the review (Opus, 10 questions outside the gold set)

| Question | Problem |
|---|---|
| "carte de identitate" | The first 3 results are boat documents ("Carte de identitate a ambarcațiunii", Autoritatea Navală Română). The ID card (281) is 5th. |
| "autorizatie de construire" | 5 boat services first; `prefix5` "const" matches "construite", "constructie". The MAI / ANCOM / SRI avize (249, 1051, 1015) are lower. |
| "alocatie copil", "declaratie de avere", "autorizatie de construire" | The state child allowance, the wealth declaration and the building permit are not in CNSP (local or other bodies). The search still returns 5 weak results with no sign of doubt. |
| (gold set) "mașină", "pisică" | No match with "vehicul", "animale de companie". |
| (many) | Near-equal names fill the top results: county environment agencies, Autoritatea Navală Română variants. |

## 2. Changes

1. **Phrase and proximity boost.** When two or more query terms are next to each other in `name` (FTS5 `NEAR(... , 2)` on the `name` column, or a phrase query), add a bonus to the rank.
   Measure the bonus; do not guess it.
2. **Group near-duplicates.** Fold the name, remove the county / city words and the numbers, and group the results with the same folded name.
   Return one result per group, with `variants` (count) and `variant_ids` (at most 10). `get_service` stays per ID.
3. **Synonyms.** A short hand-written table in `scripts/search.py` (at most 40 rows), applied at query time: each synonym is an OR alternative.
   Examples: mașină/auto → autovehicul, vehicul; buletin → carte de identitate; pisică, câine → animale de companie; firmă → societate, comerciant;
   pensie → pensie (no change); ajutor de șomaj → indemnizație de șomaj. Each row must help at least one question in the evaluation, or it goes.
4. **Confidence and scope.** Add `confidence` (`high`, `low`) to each answer of `find_services`, from a measured rule (for example: the best result matches all
   significant query terms, or the bm25 score is above a threshold that you choose from the evaluation). When the confidence is low, the answer carries
   `scope_note`: CNSP lists services of the central administration; local services (building permit, local taxes, most civil-status papers) are at the city hall.
   Put the same scope sentence in the server instructions.

## 3. Evaluation

- Keep `data/eval/gold.csv` (the builder's 30 questions) as the **dev** set.
- Add `data/eval/holdout.csv` with the 10 review questions below. Find the correct IDs by reading the data. A question whose service is not in CNSP gets the
  expected answer `none` and counts as a hit when `confidence` is `low`.
  `certificat de nastere duplicat`, `permis de conducere pierdut`, `carte de identitate`, `cazier judiciar`, `alocatie copil`, `inregistrare firma`,
  `pasaport simplu electronic`, `somaj indemnizatie`, `autorizatie de construire`, `declaratie de avere`.
- Tune on dev only. Report hit@1, hit@5 and MRR on **dev and holdout**, before and after each change (one row for each change, cumulative).
- Keep `prefix5` unless the measurement shows that a different stemmer is better after the phrase boost.

## 4. Constraints, done, stop

- Standard library only; no new dependency, no embeddings, no LLM call. Do not commit.
- Done when: holdout hit@5 ≥ 0.8, dev hit@5 does not fall below 0.9, the tests pass (add tests for the grouping and the confidence), the MCP demo shows
  "carte de identitate" with 281 or 282 in the top 3, and the backlog and the activity log are updated with the table.
- Stop and report if a change helps dev but hurts holdout by more than 0.1 hit@5, or if the targets need embeddings.
