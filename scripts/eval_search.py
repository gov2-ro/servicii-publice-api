#!/usr/bin/env python3
"""Measure hit@1, hit@5 and MRR of scripts/search.py: dev set (gold.csv), dev out-of-scope set (dev_none.csv), holdout (holdout.csv).
Then the same for scripts/search_roepas.py (local services): roepas_gold.csv (dev) and roepas_holdout.csv (never tune on it).

  uv run scripts/eval_search.py [--misses] [--stemmers] [--roepas-grid]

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
import search_roepas  # noqa: E402

EVAL = Path(__file__).resolve().parent.parent / "data" / "eval"
ROEPAS_SETS = {"gold": "roepas_gold.csv", "holdout": "roepas_holdout.csv"}
SETS = {"dev": "gold.csv", "dev_none": "dev_none.csv", "holdout": "holdout.csv"}
STEMMERS = ("exact", "prefix4", "prefix5", "prefix6", "suffix")
# name, search flags, does the row use confidence, settings of search.py that are ON in the row (the others are set to OFF)
OFF = dict(NAME_BONUS=0.0, COL_BONUS=0.0, ALTERNATION=False, CONFIDENCE_NEEDS_NAME=False, CONFIDENCE_MIN_GAP=0.0, VARIANT_PENALTY=0.0)
DEFAULTS = {k: getattr(search, k) for k in OFF}
FULL = dict(boost=True, group=True, synonyms=True)
NAME, COL, FORM, CONF, VAR = {"NAME_BONUS"}, {"COL_BONUS"}, {"ALTERNATION"}, {"CONFIDENCE_NEEDS_NAME", "CONFIDENCE_MIN_GAP"}, {"VARIANT_PENALTY"}
STEPS = (
    ("v1 (bm25, weights B)", dict(boost=False, group=False, synonyms=False), False, set()),
    ("+ phrase boost", dict(boost=True, group=False, synonyms=False), False, set()),
    ("+ grouping", dict(boost=True, group=True, synonyms=False), False, set()),
    ("+ synonyms", FULL, False, set()),
    ("+ confidence (v2 rule)", FULL, True, set()),
    ("+ name bonus", FULL, True, NAME),
    ("+ column bonus", FULL, True, NAME | COL),
    ("+ word-form rule", FULL, True, NAME | COL | FORM),
    ("+ confidence v3 (name, one-word gap)", FULL, True, NAME | COL | FORM | CONF),
    ("+ variant-word penalty (search v4)", FULL, True, NAME | COL | FORM | CONF | VAR),
)


def apply(on):
    for k in OFF:
        setattr(search, k, DEFAULTS[k] if k in on else OFF[k])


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


def score_roepas(conn, gold, k=10, **kw):
    h1 = h5 = mrr = 0.0
    misses = []
    for q, kind, ids in gold:
        rows, _ = search_roepas.find_local_services(q, limit=k, conn=conn, **kw)
        got = [{r["id"], *r.get("variant_ids", [])} for r in rows]
        rank = next((i + 1 for i, g in enumerate(got) if g & ids), None)
        h1 += rank == 1
        h5 += bool(rank and rank <= 5)
        mrr += 1 / rank if rank else 0
        if not rank or rank > 5:
            misses.append((q, kind, sorted(ids)[:5], [r["id"] for r in rows[:5]], rank))
    n = len(gold)
    return h1 / n, h5 / n, mrr / n, misses


def roepas_report(conn, misses, grid):
    sets = {n: load_roepas(f) for n, f in ROEPAS_SETS.items()}
    print("\nROePAS questions: " + ", ".join(f"{n} {len(g)}" for n, g in sets.items()))
    configs = [("prefix5 weights A (default)", {}), ("no place detection", dict(detect=False)), ("no phrase boost", dict(boost=False)),
               ("no grouping", dict(group=False))]
    V4 = ("CONTEXT_DROP", "PAYMENT_LOW", "NAME_MIN_TERMS")
    if grid:
        configs += [(f"{st} weights {w}", dict(stemmer=st, weights=w)) for st in ("exact", "prefix4", "prefix5", "prefix6") for w in "AB"]
    print("\n| ROePAS config | gold h@1 | gold h@5 | gold MRR | holdout h@1 | holdout h@5 | holdout MRR |\n|---|---|---|---|---|---|---|")
    for name, kw in configs:
        d = score_roepas(conn, sets["gold"], **kw)
        h = score_roepas(conn, sets["holdout"], **kw)
        print(f"| {name} | {d[0]:.3f} | {d[1]:.3f} | {d[2]:.3f} | {h[0]:.3f} | {h[1]:.3f} | {h[2]:.3f} |")
        if misses:
            for label, r in (("gold", d), ("holdout", h)):
                for m in r[3]:
                    print(f"    miss {label}:", m)


def load_roepas(name):
    with open(EVAL / name, newline="", encoding="utf-8") as f:
        return [(r["question"], r["kind"], {int(x) for x in r["gold_ids"].split("|")}) for r in csv.DictReader(f)]


REAL_SETS = {"real_dev": "real_dev.csv", "real_holdout": "real_holdout.csv"}


def load_real(name):
    with open(EVAL / REAL_SETS[name], newline="", encoding="utf-8") as f:
        return [(r["question"], r["catalogue"], None if r["gold_ids"] == "none" else {int(x) for x in r["gold_ids"].split("|")})
                for r in csv.DictReader(f)]


def run_real(conn, q, cat, ids):
    """Run one real question on the tool(s) of its catalogue. Return (rank, confidence of rank 1, tool, top ids). For `both`, the better rank wins."""
    outs = []
    if cat in ("cnsp", "both"):
        outs.append(("cnsp", search.find_services(q, limit=10, conn=conn)))
    if cat in ("roepas", "both"):
        outs.append(("roepas", search_roepas.find_local_services(q, limit=10, conn=conn)[0]))
    best = None
    for tool, rows in outs:
        conf = rows[0]["confidence"] if rows else "low"
        if ids is None:
            rank = 1 if conf == "low" else None     # `none`: a hit only when the answer is `low`
        else:
            got = [{r["id"], *r.get("variant_ids", [])} for r in rows]
            rank = next((i + 1 for i, g in enumerate(got) if g & ids), None)
        key = (rank or 99, 0 if conf == "high" else 1)
        if best is None or key < best[0]:
            best = (key, rank, conf, tool, [r["id"] for r in rows[:3]])
    return best[1:]


def score_real(conn, gold):
    """h@1, h@5, MRR, confidence table, h@1 by catalogue, misses. A `none` question counts as wrong at rank 1 when the answer is `high`."""
    h1 = h5 = mrr = 0.0
    right = right_high = wrong = wrong_low = 0
    by_cat, misses = {}, []
    for q, cat, ids in gold:
        rank, conf, tool, top = run_real(conn, q, cat, ids)
        h1 += rank == 1
        h5 += bool(rank and rank <= 5)
        mrr += 1 / rank if rank else 0
        c = by_cat.setdefault(cat, [0, 0])
        c[0] += rank == 1
        c[1] += 1
        if rank == 1 and ids is not None:
            right += 1
            right_high += conf == "high"
        else:   # a `none` question has no right answer: the first row is always wrong, and a hit means `low`
            wrong += 1
            wrong_low += conf == "low"
            misses.append((q, cat, "none" if ids is None else sorted(ids)[:4], top, rank, conf))
    n = len(gold)
    return dict(h1=h1 / n, h5=h5 / n, mrr=mrr / n, right=right, right_high=right_high, wrong=wrong, wrong_low=wrong_low, by_cat=by_cat, misses=misses)


V3 = dict(VARIANT_PENALTY=0.0)   # search.py settings of search v3 (before the variant penalty)
V3_ROEPAS = dict(CONTEXT_DROP=False, PAYMENT_LOW=False, NAME_MIN_TERMS=1)   # search_roepas.py settings of search v3


def set_v3(on):
    """on=True: the settings of search v3 (the baseline of the real eval). on=False: search v4 (the defaults of the code)."""
    for mod, d in ((search, V3), (search_roepas, V3_ROEPAS)):
        for k, v in d.items():
            setattr(mod, k, v if on else DEFAULTS_V4[(mod.__name__, k)])


DEFAULTS_V4 = {(m.__name__, k): getattr(m, k) for m, d in ((search, V3), (search_roepas, V3_ROEPAS)) for k in d}


def real_report(conn, misses):
    sets = {n: load_real(n) for n in REAL_SETS}
    print("\nReal questions: " + ", ".join(f"{n} {len(g)}" for n, g in sets.items()))
    print("\n| set | h@1 | h@5 | MRR | right at rank 1 kept high | wrong at rank 1 made low | h@1 cnsp | h@1 roepas | h@1 both |\n|---|---|---|---|---|---|---|---|---|")
    for name, gold, v3 in [(n, g, v) for n, g in sets.items() for v in (True, False)]:
        set_v3(v3)
        r = score_real(conn, gold)
        name = f"{name} {'before (v3 settings)' if v3 else 'after (v4)'}"
        cat = {c: f"{v[0]}/{v[1]}" for c, v in r["by_cat"].items()}
        print(f"| {name} | {r['h1']:.3f} | {r['h5']:.3f} | {r['mrr']:.3f} | {r['right_high']}/{r['right']} | {r['wrong_low']}/{r['wrong']} "
              f"| {cat.get('cnsp', '-')} | {cat.get('roepas', '-')} | {cat.get('both', '-')} |")
        if misses:
            for m in r["misses"]:
                print("    miss", name, m)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--misses", action="store_true")
    ap.add_argument("--roepas-grid", action="store_true", help="ROePAS: also compare stemmers and weight sets")
    ap.add_argument("--stemmers", action="store_true", help="compare stemmers after all changes")
    args = ap.parse_args()
    conn = search.open_db()
    sets = {n: load(n) for n in SETS}
    print("questions: " + ", ".join(f"{n} {len(g)}" for n, g in sets.items()))
    print("\n| step | dev h@1 | dev h@5 | dev MRR | dev_none | holdout h@1 | holdout h@5 | holdout MRR |\n|---|---|---|---|---|---|---|---|")
    for name, flags, use_conf, on in STEPS:
        apply(on)
        d = score(conn, sets["dev"], flags, use_conf)
        n = score(conn, sets["dev_none"], flags, use_conf)
        h = score(conn, sets["holdout"], flags, use_conf)
        print(f"| {name} | {d[0]:.3f} | {d[1]:.3f} | {d[2]:.3f} | {n[1]:.2f} | {h[0]:.3f} | {h[1]:.3f} | {h[2]:.3f} |")
        if args.misses:
            for label, r in (("dev", d), ("dev_none", n), ("holdout", h)):
                for m in r[3]:
                    print(f"    miss {label}:", m)
    apply(STEPS[-1][3])
    if args.stemmers:
        flags, use_conf = STEPS[-1][1], STEPS[-1][2]
        print("\n| stemmer | dev h@1 | dev h@5 | dev MRR | holdout h@1 | holdout h@5 | holdout MRR |\n|---|---|---|---|---|---|---|")
        for st in STEMMERS:
            d = score(conn, sets["dev"], flags, use_conf, st)
            h = score(conn, sets["holdout"], flags, use_conf, st)
            print(f"| {st} | {d[0]:.3f} | {d[1]:.3f} | {d[2]:.3f} | {h[0]:.3f} | {h[1]:.3f} | {h[2]:.3f} |")
    roepas_report(conn, args.misses, args.roepas_grid)
    real_report(conn, args.misses)


if __name__ == "__main__":
    main()
