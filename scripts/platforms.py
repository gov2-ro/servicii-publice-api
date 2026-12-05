#!/usr/bin/env python3
"""Register of public platforms (hosts): seed from CNSP, check, add, profile with Periplus.

Brief: docs/briefs/platforms.md. Standard library only.

    uv run scripts/platforms.py seed
    uv run scripts/platforms.py check <url or host>
    uv run scripts/platforms.py add <url> [--name N] [--institution-id N] [--note T]
    uv run scripts/platforms.py profile [host ...] [--all-unprofiled]

Periplus reads its contact setting from its own `periplus.toml`. This script never reads or
passes the contact. It runs Periplus with its own folder as working directory.
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SERVICES = ROOT / "data" / "services.json"
INSTITUTIONS = ROOT / "data" / "institutions.csv"
PLATFORMS = ROOT / "data" / "platforms.csv"
EXPORT_DIR = ROOT / "data" / "platforms"
CACHE = ROOT / "cache"
PERIPLUS_DIR = Path(os.environ.get("PERIPLUS_DIR", "~/xdev/t/scraping/periplus")).expanduser()
COLUMNS = ["host", "url", "name", "institution_id", "source", "cnsp_services", "profile_status", "notes"]
URL_RE = re.compile(r"https?://[^\s;<>\"'()]+", re.I)
DEBUG = False


def log(msg):
    if DEBUG:
        print(f"[debug] {msg}", file=sys.stderr)


# ---------- URL cleaning ----------

def clean_urls(raw):
    """Return the list of clean URLs in a raw field value."""
    urls = []
    for m in URL_RE.findall(raw or ""):
        u = m.rstrip(".;,)")
        if host_of(u):
            urls.append(u)
    return urls


def host_of(url_or_host):
    """Lower-case host, no `www.`, no port, no user info. Empty string if not a host."""
    s = (url_or_host or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "https://" + s
    try:
        host = urlsplit(s).hostname or ""
    except ValueError:
        return ""
    host = host.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if re.fullmatch(r"[a-z0-9_]([a-z0-9_.\-]*[a-z0-9_])?", host) and "." in host else ""


def cnsp_links(services):
    """Yield (service, raw value, clean URL) for each link of each service."""
    for s in services:
        raws = [s.get("access_url"), s.get("info_url")] + [c.get("url") for c in s.get("channels") or []]
        for raw in raws:
            for u in clean_urls(raw):
                yield s, raw, u


def load_services():
    return json.loads(SERVICES.read_text(encoding="utf-8"))


# ---------- CSV ----------

def read_platforms():
    if not PLATFORMS.exists():
        return {}
    with PLATFORMS.open(encoding="utf-8", newline="") as f:
        return {r["host"]: r for r in csv.DictReader(f)}


def write_platforms(rows):
    PLATFORMS.parent.mkdir(parents=True, exist_ok=True)
    with PLATFORMS.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, lineterminator="\n")
        w.writeheader()
        for h in sorted(rows):
            w.writerow({c: rows[h].get(c, "") for c in COLUMNS})


# ---------- seed ----------

def compute_cnsp_rows(services):
    """Rows for each CNSP host, plus the list of dirty raw values that cleaning changed."""
    by_host = defaultdict(lambda: {"services": set(), "inst": Counter(), "urls": Counter(), "ids": {}})
    dirty = []
    for s, raw, u in cnsp_links(services):
        h = host_of(u)
        d = by_host[h]
        if s["id"] not in d["services"]:
            d["services"].add(s["id"])
            d["inst"][s["institution_id"]] += 1
        d["urls"][urlsplit(u).scheme.lower()] += 1
        if raw.strip() != u and raw not in dirty:
            dirty.append(raw)
    rows = {}
    for h, d in by_host.items():
        n = len(d["services"])
        inst, cnt = d["inst"].most_common(1)[0]
        scheme = d["urls"].most_common(1)[0][0]
        rows[h] = {
            "host": h, "url": f"{scheme}://{h}/", "name": "",
            "institution_id": str(inst) if cnt * 2 > n else "",
            "source": "cnsp", "cnsp_services": str(n), "profile_status": "", "notes": "",
        }
    return rows, dirty


def cmd_seed(args):
    new_rows, dirty = compute_cnsp_rows(load_services())
    old = read_platforms()
    out, new, changed, same, removed = {}, 0, 0, 0, 0
    for h, r in new_rows.items():
        o = old.get(h)
        if o is None:
            out[h] = r
            new += 1
            continue
        if o["source"] == "manual":
            m = dict(o)
            m["cnsp_services"] = r["cnsp_services"]
            out[h] = m
        else:
            m = dict(r)
            m["profile_status"] = o["profile_status"]
            m["notes"] = o["notes"]
            m["name"] = o["name"]
            out[h] = m
        if {c: out[h].get(c, "") for c in COLUMNS} == {c: o.get(c, "") for c in COLUMNS}:
            same += 1
        else:
            changed += 1
    for h, o in old.items():
        if h in out:
            continue
        if o["source"] == "manual":
            out[h] = dict(o, cnsp_services="0")
            if o["cnsp_services"] != "0":
                changed += 1
            else:
                same += 1
        else:
            removed += 1
    write_platforms(out)
    print(f"hosts: {len(out)} (new {new}, changed {changed}, unchanged {same}, removed {removed})")
    print(f"dirty raw values fixed by cleaning: {len(dirty)}")
    for raw in dirty[:10]:
        print(f"  {raw!r} -> {clean_urls(raw)}")


# ---------- check / add ----------

def check(target, quiet=False):
    """Return (host, row or None). Print what is known."""
    host = host_of(target)
    if not host:
        sys.exit(f"error: cannot read a host from {target!r}")
    platforms = read_platforms()
    row = platforms.get(host)
    links = defaultdict(list)
    for s, _, u in cnsp_links(load_services()):
        links[host_of(u)].append(s)
    own = {s["id"]: s for s in links.get(host, [])}
    related = sorted(h for h in set(platforms) | set(links)
                     if h != host and (host.endswith("." + h) or h.endswith("." + host)))
    if not quiet:
        print(f"host: {host}")
        if row:
            print("known: yes, in platforms.csv")
            print("  " + json.dumps(row, ensure_ascii=False))
        else:
            print("known: no, not in platforms.csv")
        if own:
            print(f"CNSP link: {len(own)} services. Examples:")
            for s in list(own.values())[:3]:
                print(f"  {s['id']} {s['name']} ({s['institution_name']})")
        else:
            print("CNSP link: none")
        if related:
            print("related hosts (sub-domain or parent domain): " + ", ".join(related[:10]))
    return host, row


def cmd_check(args):
    check(args.target)


def cmd_add(args):
    host, row = check(args.url)
    if row:
        print("host is known: no change.")
        return
    urls = clean_urls(args.url) or [args.url if "://" in args.url else "https://" + args.url]
    new = {
        "host": host, "url": urls[0], "name": args.name or "",
        "institution_id": str(args.institution_id) if args.institution_id else "",
        "source": "manual", "cnsp_services": "0", "profile_status": "", "notes": args.note or "",
    }
    rows = read_platforms()
    rows[host] = new
    write_platforms(rows)
    print(f"added manual row: {host}")


# ---------- profile ----------

def run_periplus(args):
    cmd = ["uv", "run", "--project", str(PERIPLUS_DIR), "periplus", *args]
    log("run: " + " ".join(cmd))
    return subprocess.run(cmd, cwd=PERIPLUS_DIR, capture_output=True, text=True)


def status_of(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    for t in data.get("targets", []):
        st = t.get("signals", {}).get("status", {})
        if st.get("state") == "found":
            return st["value"]
    return "unknown"


def cmd_profile(args):
    rows = read_platforms()
    hosts = [host_of(h) for h in args.hosts]
    if args.all_unprofiled:
        hosts += [h for h, r in rows.items() if not r["profile_status"]]
    hosts = sorted(set(hosts))
    if not hosts:
        sys.exit("error: no host to profile. Give a host or --all-unprofiled.")
    missing = [h for h in hosts if h not in rows]
    if missing:
        sys.exit(f"error: not in platforms.csv: {', '.join(missing)}. Run add first.")
    CACHE.mkdir(exist_ok=True)
    inp = CACHE / "periplus-input.csv"
    with inp.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["entity_id", "url", "name"])
        for h in hosts:
            w.writerow([h, rows[h]["url"], rows[h]["name"] or h])
    db = CACHE / "periplus.sqlite"
    out = CACHE / "periplus-export"
    shutil.rmtree(out, ignore_errors=True)
    r = run_periplus(["profile", str(inp), "--db", str(db), "--no-slow"])
    sys.stdout.write(r.stdout[-2000:])
    if r.returncode:
        sys.stderr.write(r.stderr[-2000:])
        sys.exit(f"error: periplus profile failed (exit {r.returncode}).")
    r = run_periplus(["export", "--format", "json", "--out", str(out), "--db", str(db),
                      "--only", ",".join(hosts)])
    if r.returncode:
        sys.stderr.write(r.stderr[-2000:])
        sys.exit(f"error: periplus export failed (exit {r.returncode}).")
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    for h in hosts:
        src = out / f"{h}.json"
        if not src.exists():
            print(f"{h}: no export file")
            continue
        shutil.copyfile(src, EXPORT_DIR / f"{h}.json")
        rows[h]["profile_status"] = status_of(src)
        print(f"{h}: {rows[h]['profile_status']} -> data/platforms/{h}.json")
    write_platforms(rows)


def main():
    global DEBUG
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--debug", action="store_true", help="verbose logs")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed", help="build or refresh platforms.csv from CNSP").set_defaults(fn=cmd_seed)
    c = sub.add_parser("check", help="is the URL or host known? (no network)")
    c.add_argument("target")
    c.set_defaults(fn=cmd_check)
    a = sub.add_parser("add", help="add a manual row if the host is new")
    a.add_argument("url")
    a.add_argument("--name")
    a.add_argument("--institution-id", type=int)
    a.add_argument("--note")
    a.set_defaults(fn=cmd_add)
    pr = sub.add_parser("profile", help="profile hosts with Periplus")
    pr.add_argument("hosts", nargs="*")
    pr.add_argument("--all-unprofiled", action="store_true")
    pr.set_defaults(fn=cmd_profile)
    args = p.parse_args()
    DEBUG = args.debug
    args.fn(args)


if __name__ == "__main__":
    main()
