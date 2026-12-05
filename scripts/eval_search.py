#!/usr/bin/env python3
"""Measure hit@1, hit@5 and MRR of scripts/search.py: dev set (gold.csv), dev out-of-scope set (dev_none.csv), holdout (holdout.csv).

  uv run scripts/eval_search.py [--misses] [--stemmers]

Rows are cumulative: each row adds one change of docs/briefs/search-v2.md. A question with the answer `none` is a hit
(rank 1) when the first result has confidence `low` (or there is no result). Before the confidence change, such a question is a miss.
The builder wrote the dev set; tune on dev only.
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search  # noqa: E402

EVAL = Path(__file__).resolve().parent.parent / "data" / "eval"
SETS = {"dev": "gold.csv", "dev_none": "dev_none.csv", "holdout": "holdout.csv"}
STEMMERS = ("exact", "prefix4", "prefix5", "prefix6", "suffix")
# name, search flags, does the row use confidence
STEPS = (
    ("v1 (bm25, weights B)", dict(boost=False, group=False, synonyms=False), False),
    ("+ phrase boost", dict(boost=True, group=False, synonyms=False), False),
    ("+ grouping", dict(boost=True, group=True, synonyms=False), False),
    ("+ synonyms", dict(boost=True, group=True, synonyms=True), False),
    ("+ confidence", dict(boost=True, group=True, synonyms=True), True),
)


def load(name):
    with open(EVAL / SETS[name], newline="", encoding="utf-8") as f:
        return [(r["question"], r["kind"], None if r["gold_ids"] == "none" else {int(x) for x in r["gold_ids"].split("|")})
                for r in csv.DictReader(f)]


def score(conn, gold, flags, use_conf, stemmer="prefix5", weights=None, k=10):
    h1 = h5 = mrr = 0.0
    misses = []
    for q, kind, ids in gold:
        rows = search.find_services(q, limit=k, conn=conn, stemmer=stemmer, weights=weights, **flags)
        if ids is None:
            rank = 1 if use_conf and (not rows or rows[0].get("confidence") == "low") else None
        else:
            got = [{r["id"], *r.get("variant_ids", [])} for r in rows]
            rank = next((i + 1 for i, g in enumerate(got) if g & ids), None)
        h1 += rank == 1
        h5 += bool(rank and rank <= 5)
        mrr += 1 / rank if rank else 0
        if not rank or rank > 5:
            misses.append((q, kind, "none" if ids is None else sorted(ids), [r["id"] for r in rows[:5]], rank))
    n = len(gold)
    return h1 / n, h5 / n, mrr / n, misses


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--misses", action="store_true")
    ap.add_argument("--stemmers", action="store_true", help="compare stemmers after all changes")
    args = ap.parse_args()
    conn = search.open_db()
    sets = {n: load(n) for n in SETS}
    print("questions: " + ", ".join(f"{n} {len(g)}" for n, g in sets.items()))
    print("\n| step | dev h@1 | dev h@5 | dev MRR | dev_none | holdout h@1 | holdout h@5 | holdout MRR |\n|---|---|---|---|---|---|---|---|")
    for name, flags, use_conf in STEPS:
        d = score(conn, sets["dev"], flags, use_conf)
        n = score(conn, sets["dev_none"], flags, use_conf)
        h = score(conn, sets["holdout"], flags, use_conf)
        print(f"| {name} | {d[0]:.3f} | {d[1]:.3f} | {d[2]:.3f} | {n[1]:.2f} | {h[0]:.3f} | {h[1]:.3f} | {h[2]:.3f} |")
        if args.misses:
            for label, r in (("dev", d), ("dev_none", n), ("holdout", h)):
                for m in r[3]:
                    print(f"    miss {label}:", m)
    if args.stemmers:
        flags, use_conf = STEPS[-1][1], STEPS[-1][2]
        print("\n| stemmer | dev h@1 | dev h@5 | dev MRR | holdout h@1 | holdout h@5 | holdout MRR |\n|---|---|---|---|---|---|---|")
        for st in STEMMERS:
            d = score(conn, sets["dev"], flags, use_conf, st)
            h = score(conn, sets["holdout"], flags, use_conf, st)
            print(f"| {st} | {d[0]:.3f} | {d[1]:.3f} | {d[2]:.3f} | {h[0]:.3f} | {h[1]:.3f} | {h[2]:.3f} |")


if __name__ == "__main__":
    main()
