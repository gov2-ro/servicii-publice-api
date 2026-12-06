"""Compare two scraper runs by ID: added, removed and changed services and institutions, and the ID stability.

Usage: uv run scripts/diff_runs.py [--old git:HEAD|DIR] [--new data]
Writes data/changes/<old_run_date>_<new_run_date>.json. Standard library only. Exit code is 0.
"""
import argparse
import csv
import io
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from search import fold  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def read_file(src, name):
    """Return the text of data/<name> from a directory or from `git:<ref>`."""
    if src.startswith("git:"):
        return subprocess.run(["git", "show", f"{src[4:]}:data/{name}"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout
    return (Path(src) / name).read_text(encoding="utf-8")


def load(src):
    services = {s["id"]: s for s in json.loads(read_file(src, "services.json"))}
    rows = csv.DictReader(io.StringIO(read_file(src, "institutions.csv")))
    institutions = {int(r["id"]): r for r in rows}
    return services, institutions, json.loads(read_file(src, "meta.json"))


def changed(old, new):
    """IDs in both sides with at least one different field: {id: [field names]}."""
    out = {}
    for i in old.keys() & new.keys():
        fields = sorted(k for k in old[i].keys() | new[i].keys() if old[i].get(k) != new[i].get(k))
        if fields:
            out[i] = fields
    return dict(sorted(out.items()))


def stability(old, new, ident):
    """ID stability: same ID with another identity, and removed+added IDs with the same identity."""
    other = sorted(i for i in old.keys() & new.keys() if ident(old[i]) != ident(new[i]))
    removed = {}
    for i in old.keys() - new.keys():
        removed.setdefault(ident(old[i]), []).append(i)
    renumbered = []
    for i in sorted(new.keys() - old.keys()):
        for o in sorted(removed.get(ident(new[i]), [])):
            renumbered.append({"old_id": o, "new_id": i})
    return {"same_id_other_identity": {"count": len(other), "ids": other},
            "renumbered": {"count": len(renumbered), "pairs": renumbered}}


def section(old, new, ident):
    added, removed = sorted(new.keys() - old.keys()), sorted(old.keys() - new.keys())
    ch = changed(old, new)
    return {"added": added, "removed": removed, "changed": {str(k): v for k, v in ch.items()},
            "counts": {"old": len(old), "new": len(new), "added": len(added), "removed": len(removed), "changed": len(ch)},
            "stability": stability(old, new, ident)}


def compare(old_src, new_src):
    so, io_, mo = load(old_src)
    sn, in_, mn = load(new_src)
    return {"old_run_date": mo.get("run_date"), "new_run_date": mn.get("run_date"),
            "services": section(so, sn, lambda s: (fold(s["name"]), s["institution_id"])),
            "institutions": section(io_, in_, lambda r: fold(r["name"]))}


def summary(res):
    lines = [f"Runs: {res['old_run_date']} -> {res['new_run_date']}"]
    for kind in ("services", "institutions"):
        s = res[kind]
        c, st = s["counts"], s["stability"]
        lines.append(f"{kind}: {c['old']} -> {c['new']}; added {c['added']}, removed {c['removed']}, changed {c['changed']}")
        lines.append(f"  same_id_other_identity {st['same_id_other_identity']['count']}, renumbered {st['renumbered']['count']}")
        if kind == "services":
            freq = {}
            for f in s["changed"].values():
                for k in f:
                    freq[k] = freq.get(k, 0) + 1
            top = sorted(freq.items(), key=lambda kv: -kv[1])[:6]
            lines.append("  fields changed: " + ", ".join(f"{k} {n}" for k, n in top))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--old", default="git:HEAD", help="directory or git:<ref> (default git:HEAD)")
    ap.add_argument("--new", default=str(ROOT / "data"), help="directory (default data/)")
    a = ap.parse_args()
    res = compare(a.old, a.new)
    out = ROOT / "data" / "changes" / f"{res['old_run_date']}_{res['new_run_date']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    print(summary(res))
    print(f"Written: {out}")


if __name__ == "__main__":
    main()
