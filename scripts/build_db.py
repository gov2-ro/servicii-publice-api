#!/usr/bin/env python3
"""Build data/cnsp.sqlite from data/ (offline, deterministic).

  uv run scripts/build_db.py [--out PATH]

Writes a temporary file, then renames it. Never fetches.
"""
import argparse
import csv
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from search import fold  # noqa: E402
from search_roepas import strip_place  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BUILD_VERSION = 3
# The CNSP -> org.gov2.ro crosswalk lives in ciulei (contract: statuses `linked` and `linked_no_cif` count; never `unmatched`). Read it in place; do not copy it here.
ORG_CROSSWALK = Path(os.environ.get("CNSP_ORG_CROSSWALK", Path.home() / "devbox/gov2/ciulei/data/cnsp-org/crosswalk.csv"))

SCHEMA = """
CREATE TABLE services (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, url TEXT NOT NULL, name TEXT NOT NULL,
  short_description TEXT, institution_id INTEGER NOT NULL, institution_name TEXT,
  legal_basis TEXT, digitisation_level TEXT, last_updated TEXT, domain TEXT,
  beneficiaries TEXT, who_can_apply TEXT, fee_free INTEGER, fee TEXT,
  access_url TEXT, info_url TEXT, term_text TEXT, term_average_days INTEGER, term_max_days INTEGER,
  result TEXT, detail_available INTEGER NOT NULL, shared_slug_owner_id INTEGER, list_source TEXT);
CREATE TABLE service_categories (service_id INTEGER NOT NULL, category TEXT NOT NULL);
CREATE TABLE service_documents (service_id INTEGER NOT NULL, pos INTEGER NOT NULL, text TEXT NOT NULL);
CREATE TABLE service_steps (service_id INTEGER NOT NULL, pos INTEGER NOT NULL, text TEXT NOT NULL);
CREATE TABLE service_channels (service_id INTEGER NOT NULL, pos INTEGER NOT NULL, type TEXT, recommended INTEGER, url TEXT, address TEXT);
CREATE TABLE institutions (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, type TEXT, parent_id INTEGER, parent_name TEXT,
  services_count INTEGER, url TEXT, is_placeholder INTEGER NOT NULL DEFAULT 0);
CREATE TABLE domains (id INTEGER PRIMARY KEY, slug TEXT, name TEXT, services_count INTEGER, description TEXT);
CREATE TABLE events (kind TEXT NOT NULL, slug TEXT NOT NULL, name TEXT, "group" TEXT, services_count INTEGER);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE org_links (cnsp_id INTEGER PRIMARY KEY, status TEXT NOT NULL, org_id TEXT, org_name TEXT, cif TEXT, link_tier TEXT, org_url TEXT);
CREATE VIRTUAL TABLE services_fts USING fts5(
  name, categories, short_description, institution_name, domain, result,
  tokenize = "unicode61 remove_diacritics 2");
CREATE TABLE roepas_procedures (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT, institution_name TEXT, county TEXT, city TEXT,
  county_fold TEXT, city_fold TEXT, gkey TEXT, domain TEXT, category TEXT, availability TEXT, url TEXT NOT NULL,
  last_update TEXT, apply_url TEXT, cnsp_id INTEGER, cnsp_method TEXT, detail_available INTEGER NOT NULL, is_test INTEGER NOT NULL, detail TEXT);
CREATE VIRTUAL TABLE roepas_fts USING fts5(
  name, description, category, institution_name, domain,
  tokenize = "unicode61 remove_diacritics 2");
CREATE INDEX ix_roepas_county ON roepas_procedures(county_fold);
CREATE INDEX ix_roepas_city ON roepas_procedures(city_fold);
CREATE INDEX ix_services_institution ON services(institution_id);
CREATE INDEX ix_services_slug ON services(slug);
CREATE INDEX ix_services_domain ON services(domain);
CREATE INDEX ix_services_level ON services(digitisation_level);
CREATE INDEX ix_categories ON service_categories(service_id);
CREATE INDEX ix_documents ON service_documents(service_id);
CREATE INDEX ix_steps ON service_steps(service_id);
CREATE INDEX ix_channels ON service_channels(service_id);
CREATE INDEX ix_inst_parent ON institutions(parent_id);
"""

SCALARS = ["id", "slug", "url", "name", "short_description", "institution_id", "institution_name", "legal_basis",
           "digitisation_level", "last_updated", "domain", "beneficiaries", "who_can_apply", "fee_free", "fee",
           "access_url", "info_url", "term_text", "term_average_days", "term_max_days", "result",
           "detail_available", "shared_slug_owner_id", "list_source"]


def csv_rows(name):
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def to_int(v):
    return int(v) if v not in (None, "") else None


DETAIL_KEYS = ("documents", "forms", "issued_documents", "time_limits", "legal_acts", "appeal", "fees", "extra_info", "contact")


def add_roepas(db):
    """ROePAS procedures (data/roepas/, in git). Test rows stay in the table (is_test = 1) but never appear in a search.
    cnsp_id: the CNSP service with the same name without the place suffix, only when that name is unique in CNSP (data/roepas/overlap.csv)."""
    procs = json.loads((DATA / "roepas" / "procedures.json").read_text(encoding="utf-8"))
    procs.sort(key=lambda p: p["id"])
    with open(DATA / "roepas" / "overlap.csv", newline="", encoding="utf-8") as f:
        ov = {int(r["roepas_id"]): r for r in csv.DictReader(f)}
    for p in procs:
        o = ov.get(p["id"], {})
        sure = o.get("level") in ("exact", "close") and to_int(o.get("ambiguous")) == 1
        detail = json.dumps({k: p[k] for k in DETAIL_KEYS if p.get(k)}, ensure_ascii=False, separators=(",", ":")) if p["detail_available"] else None
        db.execute("INSERT INTO roepas_procedures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (p["id"], p["name"], p["description"], p["institution_name"], p["county"], p["city"], fold(p["county"]), fold(p["city"]),
                    strip_place(p), p["domain"], p["category"], p["availability"], p["url"], p.get("last_update") or None, p.get("apply_url") or None,
                    to_int(o["cnsp_id"]) if sure else None, o.get("method") if sure else None, int(p["detail_available"]), int(p["is_test"]), detail))
        db.execute("INSERT INTO roepas_fts (rowid, name, description, category, institution_name, domain) VALUES (?,?,?,?,?,?)",
                   (p["id"], p["name"], p["description"] or "", p["category"] or "", p["institution_name"] or "", p["domain"] or ""))
    return json.loads((DATA / "roepas" / "meta.json").read_text(encoding="utf-8"))


def build(out: Path):
    services = json.loads((DATA / "services.json").read_text(encoding="utf-8"))
    meta = json.loads((DATA / "meta.json").read_text(encoding="utf-8"))
    services.sort(key=lambda s: s["id"])
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    marks = ",".join("?" * len(SCALARS))
    for s in services:
        vals = []
        for k in SCALARS:
            v = s.get(k)
            vals.append(int(v) if isinstance(v, bool) else v)
        db.execute(f"INSERT INTO services ({','.join(SCALARS)}) VALUES ({marks})", vals)
        sid = s["id"]
        cats = s.get("categories") or []
        db.executemany("INSERT INTO service_categories VALUES (?,?)", [(sid, c) for c in cats])
        db.executemany("INSERT INTO service_documents VALUES (?,?,?)", [(sid, i, t) for i, t in enumerate(s.get("required_documents") or [])])
        db.executemany("INSERT INTO service_steps VALUES (?,?,?)", [(sid, i, t) for i, t in enumerate(s.get("steps") or [])])
        db.executemany("INSERT INTO service_channels VALUES (?,?,?,?,?,?)",
                       [(sid, i, c.get("type"), int(bool(c.get("recommended"))), c.get("url"), c.get("address"))
                        for i, c in enumerate(s.get("channels") or [])])
        db.execute("INSERT INTO services_fts (rowid, name, categories, short_description, institution_name, domain, result) VALUES (?,?,?,?,?,?,?)",
                   (sid, s["name"], " ".join(cats), s.get("short_description") or "", s.get("institution_name") or "",
                    s.get("domain") or "", s.get("result") or ""))
    for r in csv_rows("institutions.csv"):
        db.execute("INSERT INTO institutions VALUES (?,?,?,?,?,?,?,?)",
                   (int(r["id"]), r["name"], r["type"], to_int(r["parent_id"]), r["parent_name"], to_int(r["services_count"]),
                    r["url"], 1 if r["is_placeholder"] == "True" else 0))
    for r in csv_rows("domains.csv"):
        db.execute("INSERT INTO domains VALUES (?,?,?,?,?)", (int(r["id"]), r["slug"], r["name"], to_int(r["services_count"]), r["description"]))
    for kind, fn in (("life", "life_events.csv"), ("business", "business_events.csv")):
        for r in csv_rows(fn):
            db.execute('INSERT INTO events VALUES (?,?,?,?,?)', (kind, r["slug"], r["name"], r["group"], to_int(r["services_count"])))
    links = 0
    if ORG_CROSSWALK.is_file():
        with ORG_CROSSWALK.open(encoding="utf-8", newline="") as f:
            rows = [(int(r["cnsp_id"]), r["status"], r["org_id"] or None, r["org_name"] or None, r["cif"] or None, r["link_tier"] or None,
                     r["org_url"] or None) for r in csv.DictReader(f)]
        db.executemany("INSERT INTO org_links VALUES (?,?,?,?,?,?,?)", rows)
        links = sum(1 for r in rows if r[1] in ("linked", "linked_no_cif"))
    else:
        print(f"warning: no org crosswalk at {ORG_CROSSWALK}; org_links stays empty", file=sys.stderr)
    rmeta = add_roepas(db)
    info = {"source": meta["source"], "run_date": meta["run_date"], "build_version": str(BUILD_VERSION), "org_links_linked": str(links),
            "roepas_source": rmeta["source"], "roepas_run_date": rmeta["run_date"], "roepas_procedures": str(rmeta["procedures"])}
    info.update({f"count_{k}": str(v) for k, v in meta["counts"].items()})
    db.executemany("INSERT INTO meta VALUES (?,?)", sorted(info.items()))
    db.commit()
    check = db.execute("PRAGMA integrity_check").fetchone()[0]
    counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
              for t in ("services", "service_categories", "service_documents", "service_steps", "service_channels",
                        "institutions", "domains", "events", "meta", "services_fts", "roepas_procedures", "roepas_fts")}
    db.execute("VACUUM")
    db.close()
    os.replace(tmp, out)
    return check, counts, meta["counts"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DATA / "cnsp.sqlite")
    args = ap.parse_args()
    check, counts, src = build(args.out)
    print("integrity_check:", check)
    for t, n in counts.items():
        print(f"  {t}: {n}")
    ok = check == "ok" and counts["services"] == src["services"] and counts["institutions"] == src["institutions"] \
        and counts["domains"] == src["domains"] \
        and counts["roepas_procedures"] == counts["roepas_fts"] == json.loads((DATA / "roepas" / "meta.json").read_text())["procedures"]
    print("counts match meta.json:", ok)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
