# Brief: search v4 — real client questions, local ranking and local confidence

Owner of the brief: Opus, 2026-12-07. Builder: Sonnet.
Goal: the questions that a real client asks get the right first result, from either catalogue, and `high` only when it is right.

## 1. Facts (client test of the public server v1.3.0, session servpub-mcp1, 2026-12-07)

| # | Question | Client calls | Result | Problem |
|---|---|---|---|---|
| 1 | Cum îmi fac pașaport? | find_services("eliberare pașaport") | 291, high | right; rank 2 is 3104 (horse passport) |
| 2 | Certificat de urbanism în Sectorul 3, ce acte? | find_local_services("certificat de urbanism", city="Sector 3") | 11356205 "Prelungire CU", high | the issue, 11294022, is rank 2 |
| 3 | Cum plătesc taxele locale în Lugoj? | find_local_services("plata taxe locale impozite", city="Lugoj") | 11083730 "certificat de atestare fiscală", high | wrong; ROePAS has no payment procedure; ghiseul.ro is the national payment platform |
| 4 | Autorizație de taxi în Constanța, ce documente? | find_local_services("autorizație taxi", county="Constanța") | 11088653 "Prelungirea autorizației taxi", high | the general issue 11355548 is rank 2 (its name is "… motivul ........") |
| 5 | Cât costă înmatricularea unei mașini second hand? | find_services("transcriere drept proprietate vehicul") | 264, high | right service; the CNSP page says "gratuit" and asks for proof of payment |
| 6 | Vreau să-mi schimb numele după divorț | find_local_services("schimbare nume divorț") | 11397620 (AJPIS Vaslui benefits form), high | wrong; ROePAS has 11104617 and 11293313 (name change at SPCLEP) and "Eliberare carte de identitate"; CNSP has 281/282 (ID card) |

Round 1 (same day): "înmatriculare autoturism second hand" (fixed in search v3), "ce acte îmi trebuie pentru cazierul judiciar" (right, 310).
The ROePAS eval (`data/eval/roepas_gold.csv`, `roepas_holdout.csv`) was written by the builder from name patterns. It shows 0.97 h@1 and has only 1 wrong case, so it cannot measure confidence.

## 2. Work

1. **A real-question eval.** New `data/eval/real_dev.csv` and `real_holdout.csv`, columns `question,catalogue,gold_ids` (`catalogue` = `cnsp`, `roepas` or `both`).
   Put the 8 client questions in dev. Add at least 30 more to dev and 12 to holdout, written as a citizen asks ("cum plătesc", "cât costă", "ce acte", "unde depun", "am pierdut").
   Write each question before you look at results. About half need a place. Choose gold IDs from the data; for `roepas`, list the right procedure in the asked place.
   Score each question on the tool that its catalogue names (for `both`, the better of the two). Report h@1, h@5, MRR and the confidence table
   (right at rank 1 kept `high`; wrong at rank 1 made `low`) for both tools.
2. **Variant words.** A result whose name has "prelungire", "duplicat", "modificare", "reînnoire", "transfer", "anulare" or "radiere", when the query has none of them,
   gets a small penalty in both searches. Measure it. Use one list in `scripts/search.py`.
3. **Q6.** Find out why 11397620 beats 11104617 for "schimbare nume divorț". Fix the cause if it is general (for example: a word that is rare in the index wins on bm25 alone).
4. **Local confidence.** Use the new eval to tune the confidence rule for `find_local_services`. Consider: the name holds at least min(2, N) query words; a query with no place
   returns results from many counties (then `low`, and a `place_note` that asks for a city). Keep the CNSP rule unless the real eval shows a gain.
5. **Payment intent.** When a query asks how to pay ("plătesc", "plata", "achit", "online") and a tax word, add a `payment_note` to both tools:
   the national payment platform ghiseul.ro, with its row from `data/platforms.csv` (host, status). Do not invent other channels.
6. Update `README.md` (only user-visible behaviour), `docs/backlog.md` (the "Prelungire" line and new lines) and `docs/activity-log.md` (the tables).

## 3. Constraints

- Change only `scripts/search.py`, `scripts/search_roepas.py`, `scripts/mcp_server.py` (notes only, no new tools, no renamed fields), `scripts/eval_search.py`, `data/eval/`, `tests/`, `README.md`, `docs/`.
  Bump the server version to 1.3.1. Do not change the DB schema, `scripts/build_db.py`, the scraper or `deploy/`.
- The existing evals (CNSP dev, dev_none, holdout; ROePAS gold, holdout) must not drop. Report them before and after.
- Do not tune on the holdout sets. Standard library only. All tests pass. Do not commit, deploy or push. Do not message other sessions.

## 4. Done, stop

- Done when the real dev set has a baseline and a final row, h@1 on real dev rises, and the confidence table on real dev improves (more wrong rank-1 answers `low`, at most 2 fewer right ones `high`).
- Stop and report if a fix needs a schema change.
- Report (at most 25 lines): the tables, each rule you chose and why, the 6 client questions before and after, and what you assumed.
