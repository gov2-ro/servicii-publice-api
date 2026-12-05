#!/usr/bin/env python3
"""Measure hit@1, hit@5 and MRR of scripts/search.py on data/eval/gold.csv, for each stemmer and weight set.

  uv run scripts/eval_search.py [--misses]

The builder wrote the gold set, so the scores can be optimistic.
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search  # noqa: E402

GOLD = Path(__file__).resolve().parent.parent / "data" / "eval" / "gold.csv"
STEMMERS = ("exact", "prefix5", "prefix6", "suffix")


def load_gold():
    with open(GOLD, newline="", encoding="utf-8") as f:
        return [(r["question"], r["kind"], {int(x) for x in r["gold_ids"].split("|")}) for r in csv.DictReader(f)]


def score(conn, gold, stemmer, weights, k=10):
    h1 = h5 = mrr = 0.0
    misses = []
    for q, kind, ids in gold:
        got = [r["id"] for r in search.find_services(q, limit=k, conn=conn, stemmer=stemmer, weights=weights)]
        rank = next((i + 1 for i, x in enumerate(got) if x in ids), None)
        if rank == 1:
            h1 += 1
        if rank and rank <= 5:
            h5 += 1
        if rank:
            mrr += 1 / rank
        if not rank or rank > 5:
            misses.append((q, kind, sorted(ids), got[:5], rank))
    n = len(gold)
    return h1 / n, h5 / n, mrr / n, misses


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--misses", action="store_true")
    args = ap.parse_args()
    conn = search.open_db()
    gold = load_gold()
    print(f"questions: {len(gold)}\n\n| stemmer | weights | hit@1 | hit@5 | MRR |\n|---|---|---|---|---|")
    best = None
    for st in STEMMERS:
        for w in search.WEIGHT_SETS:
            h1, h5, mrr, misses = score(conn, gold, st, w)
            print(f"| {st} | {w} | {h1:.3f} | {h5:.3f} | {mrr:.3f} |")
            if best is None or (h5, mrr) > best[0]:
                best = ((h5, mrr), st, w, misses)
            if args.misses:
                for m in misses:
                    print("    miss:", st, w, m)
    print(f"\nbest by (hit@5, MRR): {best[1]} / {best[2]}")
    for m in best[3]:
        print("  miss:", m)


if __name__ == "__main__":
    main()
