#!/usr/bin/env python3
"""Mirror of the ROePAS catalogue (roepas.ro), the second ADR catalogue (includes local services).

  uv run scripts/roepas.py fetch [--limit N] [--refresh] [--debug]   # network -> cache/roepas/
  uv run scripts/roepas.py parse [--debug]                           # cache/roepas/ -> data/roepas/ (offline)
  uv run scripts/roepas.py overlap                                   # procedures.json -> overlap.csv, meta.json (offline, no cache)

Sources: the public JSON search (/search/search) gives all rows in one call. Each procedure has one
server-rendered detail page (the data JSON of the page needs its own UUID, so we parse the HTML).
Pages are stored gzipped (about 500 KB raw each). We do not download form PDFs and we do not use /auth/.
"""
import argparse
import csv
import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser as HTML

sys.path.insert(0, str(Path(__file__).resolve().parent))
from search import fold  # noqa: E402
from search_roepas import strip_inst, strip_place  # noqa: E402,F401  (strip_inst: used by tests)

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache" / "roepas"
OUT = ROOT / "data" / "roepas"
BASE = "https://roepas.ro"
UA = "serviciipublice.gov2.ro research (+https://gov2.ro)"
MIN_GAP = 1.0  # seconds between requests
BACKOFF = (5, 15, 45)
MAX_CONSECUTIVE_ERRORS = 5
MAX_FAIL_RATE = 0.05  # stop when more than 5 % of the requests fail (checked after 100 requests)
LIST_TRIES = 3  # the search index differs between calls (8,959 vs 9,050 rows): we merge the tries
SEARCH = "/search/search?q=*:*&lang=ro&rows=10000&start=0&wt=json&defType=edismax&q.alt=*:*"
DETAIL_PATH = {"1": "/ro/e/servicii/549159/{}", "2": "/ro/e/institutie/549157/{}",
               "3": "/ro/e/templatepaginainformativav4/549159/{}"}
MONTHS = {m: i + 1 for i, m in enumerate(
    "ianuarie februarie martie aprilie mai iunie iulie august septembrie octombrie noiembrie decembrie".split())}
PLACEHOLDER_RE = re.compile(r"\b(test|exemplu)\b", re.I)

DEBUG = False


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def dbg(*a):
    if DEBUG:
        log("[debug]", *a)


# ---------------------------------------------------------------- fetch

class Blocked(Exception):
    pass


class Fetcher:
    def __init__(self, refresh=False):
        self.refresh = refresh
        self.last = 0.0
        self.requests = 0
        self.errors = 0
        self.retries = 0
        self.consecutive = 0
        self.cache_hits = 0
        self.start = time.time()

    def get(self, path, cache_file):
        """Return the cached text; fetch when missing (or --refresh). None on a failed URL."""
        if cache_file.exists() and not self.refresh:
            self.cache_hits += 1
            return gzip.decompress(cache_file.read_bytes()).decode("utf-8")
        for attempt in range(len(BACKOFF) + 1):
            wait = MIN_GAP - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.requests += 1
            req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    final = r.geturl()
                    body = r.read()
                if "/auth/" in final or "openid-connect" in final:
                    raise Blocked(f"login redirect on {path} -> {final}")
                self.consecutive = 0
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = cache_file.with_suffix(".tmp")
                tmp.write_bytes(gzip.compress(body, 6))
                tmp.replace(cache_file)
                dbg(f"GET {path} -> {len(body)} bytes")
                return body.decode("utf-8")
            except urllib.error.HTTPError as e:
                dbg(f"GET {path} -> HTTP {e.code}")
                if e.code in (401, 403, 429):
                    raise Blocked(f"HTTP {e.code} on {path}")
                retry = e.code >= 500
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                dbg(f"GET {path} -> {e!r}")
                retry = True
            if retry and attempt < len(BACKOFF):
                self.retries += 1
                log(f"retry {path} in {BACKOFF[attempt]}s")
                time.sleep(BACKOFF[attempt])
                continue
            break
        self.errors += 1
        self.consecutive += 1
        log(f"ERROR {path} ({self.consecutive} in a row)")
        if self.consecutive >= MAX_CONSECUTIVE_ERRORS:
            raise Blocked(f"{MAX_CONSECUTIVE_ERRORS} errors in a row; last on {path}")
        if self.requests >= 100 and self.errors / self.requests > MAX_FAIL_RATE:
            raise Blocked(f"failure rate {self.errors}/{self.requests} is over {MAX_FAIL_RATE:.0%}")
        return None

    def stats(self):
        return {"requests": self.requests, "errors": self.errors, "retries": self.retries,
                "cache_hits": self.cache_hits, "seconds": round(time.time() - self.start)}


def list_cache():
    return CACHE / "list.json.gz"


def detail_cache(row_id):
    return CACHE / "proc" / f"{row_id}.html.gz"


def fetch_list(f):
    """Call the search LIST_TRIES times and merge the rows by ID. Return the rows (dicts)."""
    cf = list_cache()
    if cf.exists() and not f.refresh:
        return json.loads(gzip.decompress(cf.read_bytes()))
    rows, totals, meta = {}, [], None
    for i in range(LIST_TRIES):
        tmp = CACHE / f"list-try{i}.json.gz"
        body = f.get(SEARCH + ("&_t=%d" % i if i else ""), tmp)
        if body is None:
            continue
        d = json.loads(body)
        totals.append((d["total"], len(d["results"])))
        for r in d["results"]:
            rows[r["id"]] = r
        meta = d.get("meta") or meta
    if not rows:
        raise Blocked("the search list failed")
    log(f"list tries (total, rows): {totals}; merged {len(rows)} rows")
    out = {"rows": sorted(rows.values(), key=lambda r: int(r["id"])), "tries": totals, "meta": meta}
    cf.parent.mkdir(parents=True, exist_ok=True)
    cf.write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False).encode(), 6))
    return out


def load_list():
    cf = list_cache()
    if not cf.exists():
        sys.exit("no list in the cache: run `fetch` first")
    return json.loads(gzip.decompress(cf.read_bytes()))


def cmd_fetch(a):
    f = Fetcher(refresh=a.refresh)
    try:
        data = fetch_list(f)
        procs = [r for r in data["rows"] if r["typeId"] == "1"]
        if a.limit:
            procs = procs[: a.limit]
        log(f"{len(procs)} procedures to fetch")
        for n, r in enumerate(procs, 1):
            f.get(DETAIL_PATH["1"].format(r["id"]), detail_cache(r["id"]))
            if n % 200 == 0:
                log(f"{n}/{len(procs)} {f.stats()}")
    except Blocked as e:
        log(f"STOP: {e}")
        log(f.stats())
        sys.exit(2)
    st = f.stats()
    log(f"done {st}")
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / "_fetch_stats.json").write_text(json.dumps(st, indent=1))


# ---------------------------------------------------------------- parse

def txt(n):
    return re.sub(r"\s+", " ", n.text(separator=" ")).strip() if n else ""


def lines(node):
    """Visible text lines of a node."""
    for n in node.css("script,style,svg"):
        n.decompose()
    return [re.sub(r"\s+", " ", s.replace("​", "")).strip() for s in node.text(separator="\n").split("\n")
            if s.strip().replace("​", "")]


def iso_date(s):
    m = re.match(r"(\d{1,2}) (\w+) (\d{4})", s or "")
    if not m or m.group(2).lower() not in MONTHS:
        return ""
    return f"{int(m.group(3)):04d}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"


def doc_items(acc):
    out = []
    for it in acc.css(".doc-item-wrapper"):
        a = it.css_first("a.doc-download-link")
        href = (a.attributes.get("href") or "").strip() if a else ""
        if href in ("#",) or href.endswith("/null"):
            href = ""

        def flag(sel):
            n = it.css_first(sel)
            return bool(n) and txt(n) == "true"
        out.append({
            "name": txt(it.css_first(".doc-title-text")),
            "type": txt(it.css_first(".doc-title-type")),
            "required": flag(".doc-obligatoriu"),
            "signed": flag(".doc-semnatura"),
            "oots": flag(".doc-OOTS"),
            "description": txt(it.css_first(".doc-title-descr")),
            "url": href,
        })
    return out


def parse_terms(ls):
    """Lines 'Label:' then value and unit. Return {label: 'value unit'}."""
    out, cur = {}, None
    for s in ls:
        if s.endswith(":"):
            cur = s[:-1]
            out[cur] = []
        elif cur:
            out[cur].append(s)
    res = {}
    for k, v in out.items():
        res[k] = " ".join(v) if v and re.match(r"\d", v[0]) else ""
    return res


def parse_legal(ls):
    """Lines: '<kind> numarul', number, 'din anul', year, title (title may be missing)."""
    acts, cur = [], None
    for s in ls:
        if re.search(r"num[aă]rul$", s):
            cur = {"kind": re.sub(r"\s*num[aă]rul$", "", s), "number": "", "year": "", "title": ""}
            acts.append(cur)
        elif cur is None or s == "din anul":
            continue
        elif not cur["number"]:
            cur["number"] = s
        elif not cur["year"] and re.fullmatch(r"\d{4}", s):
            cur["year"] = s
        elif not cur["title"]:
            cur["title"] = s
    return acts


def parse_detail(html):
    t = HTML(html)
    secs = {}
    for a in t.css(".fragment_accordion"):
        title = txt(a.css_first(".accordion-title"))
        if title in ("Documente necesare", "Documente emise"):
            secs[title] = doc_items(a)
        else:
            c = a.css_first(".accordion-content")
            secs[title] = lines(c) if c else []
    o = {}
    docs = secs.get("Documente necesare", [])
    o["documents"] = docs
    o["forms"] = [{"name": d["name"], "url": d["url"]} for d in docs if d["type"] == "Formular tipizat" and d["url"]]
    o["issued_documents"] = [{"name": d["name"], "type": d["type"], "required": d["required"], "signed": d["signed"]}
                             for d in secs.get("Documente emise", [])]
    terms = parse_terms(secs.get("Termene", []))
    o["time_limits"] = {k: v for k, v in terms.items() if v}
    o["legal_acts"] = parse_legal(secs.get("Acte normative", []))
    o["appeal"] = " ".join(secs.get("Căi de atac", []))
    taxes = [s for s in secs.get("Taxe", []) if s not in ("Denumire", "Modalitate plată", "Valoare", "Valută", "None",
                                                       "Nu s-au găsit rezultate")]
    o["fees"] = taxes
    o["extra_info"] = " ".join(s for s in secs.get("Informații suplimentare", []) if s != "Alte informații:")
    upd = ""
    body = [re.sub(r"\s+", " ", s).strip() for s in t.body.text(separator="\n").split("\n") if s.strip()]
    for i, s in enumerate(body):
        if s.startswith("Ultima actualizare"):
            upd = next((x for x in body[i + 1: i + 10] if iso_date(x)), "")
            break
    o["last_update"] = iso_date(upd)
    apply = t.css_first('a[href*="create-request"]')
    o["apply_url"] = (apply.attributes.get("href") or "").strip() if apply else ""
    u = re.search(r"procedures/([0-9a-f-]{36})/", html)
    pid = re.search(r"procedureId=([0-9a-f-]{36})", o["apply_url"]) or u
    o["pduro_id"] = pid.group(1) if pid else ""
    # institution contact: the lines after "Instituția responsabilă pentru document:"
    contact = {"address": "", "phone": "", "email": ""}
    for i, s in enumerate(body):
        if s.startswith("Instituția responsabilă"):
            blk = body[i + 1: i + 25]
            for j, x in enumerate(blk):
                if x == "Telefon:" and j + 1 < len(blk):
                    contact["phone"] = blk[j + 1]
                    if j >= 1 and not contact["address"]:
                        contact["address"] = blk[j - 1]
                if x == "Email:" and j + 1 < len(blk):
                    contact["email"] = blk[j + 1]
            break
    o["contact"] = contact
    return o


def clean(r):
    """Search row -> flat list fields."""
    return {
        "id": int(r["id"]),
        "name": r.get("name", ""),
        "description": r.get("description", ""),
        "institution_name": r.get("institutionName", ""),
        "county": r.get("countyLabel", ""),
        "city": r.get("cityLabel", ""),
        "domain": r.get("domainLabel", ""),
        "category": r.get("categoryLabel", ""),
        "availability": r.get("availabilityTypeLabel", ""),
        "target_audience": r.get("targetAudience", []),
        "areas": r.get("areas", []),
        "procedures_count": r.get("proceduresCount", 0),
        "online_procedures_count": r.get("onlineProceduresCount", 0),
        "annexes": r.get("annexes", []),
    }


def is_test(c):
    return (c["domain"].lower() == "test" or c["category"].lower() == "categorie test"
            or bool(PLACEHOLDER_RE.search(c["name"])))


# Owner decision, 2026-12-08: the public repository does not keep e-mail addresses that look personal.
# Rule: a free-mail domain and a local part of the form name.surname (or name_surname, name-surname). Institution domains stay.
PERSONAL_EMAIL = re.compile(r"\b[a-z]{2,}[._-][a-z]{2,}[0-9]*@(?:gmail|yahoo|hotmail|outlook|ymail|icloud)\.[a-z.]{2,6}\b", re.I)
EMAIL_MASK = "[adresă personală ascunsă; vezi pagina ROePAS]"


def mask_emails(v):
    """Replace each personal-looking e-mail address in every string of a record (dicts and lists too)."""
    if isinstance(v, str):
        return PERSONAL_EMAIL.sub(EMAIL_MASK, v)
    if isinstance(v, list):
        return [mask_emails(x) for x in v]
    if isinstance(v, dict):
        return {k: mask_emails(x) for k, x in v.items()}
    return v


def write_csv(path, rows, cols):
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (" | ".join(map(str, v)) if isinstance(v, list) else v) for k, v in r.items()})


RATIO_MIN = 0.92


def overlap(procs):
    """Match each procedure to a CNSP service by the name without place suffix; the institution is not needed.

    Methods: `name+inst` (equal name, same institution), `name` (equal name, other institution), `ratio` (SequenceMatcher >= RATIO_MIN
    against all CNSP names). `ambiguous` is the count of CNSP services with that equal name."""
    cn = json.loads((ROOT / "data" / "services.json").read_text())
    by_name = {}
    for s in cn:
        by_name.setdefault(fold(s["name"]), []).append(s)
    cnames = sorted(by_name)
    cache, res = {}, []
    for p in procs:
        n, i = strip_place(p), fold(p["institution_name"])
        same = by_name.get(n, [])
        hit = ("none", None, 0.0, "none", 0)
        if same:
            exact = [s for s in same if fold(s["institution_name"]) == i]
            hit = ("exact", exact[0]["id"], 1.0, "name+inst", len(same)) if exact else ("close", same[0]["id"], 1.0, "name", len(same))
        elif len(n) >= 12:
            if n not in cache:
                best = (0.0, None)
                for c in cnames:
                    if abs(len(c) - len(n)) > 0.15 * len(n):
                        continue
                    m = SequenceMatcher(None, n, c)
                    if m.real_quick_ratio() < RATIO_MIN or m.quick_ratio() < RATIO_MIN:
                        continue
                    r = m.ratio()
                    if r > best[0]:
                        best = (r, c)
                cache[n] = best
            r, c = cache[n]
            if r >= RATIO_MIN:
                hit = ("close", by_name[c][0]["id"], round(r, 3), "ratio", len(by_name[c]))
        res.append({"roepas_id": p["id"], "level": hit[0], "cnsp_id": hit[1] or "", "score": hit[2], "method": hit[3], "ambiguous": hit[4]})
    return res


def cmd_overlap(a):
    """Write overlap.csv again from procedures.json (offline; no cache needed)."""
    procs = json.loads((OUT / "procedures.json").read_text())
    ov = overlap(procs)
    write_csv(OUT / "overlap.csv", ov, OVERLAP_COLS)
    log(json.dumps({f"{k[0]}/{k[1]}": v for k, v in Counter((r["level"], r["method"]) for r in ov).items()}))
    meta = json.loads((OUT / "meta.json").read_text())
    meta["overlap_with_cnsp"] = dict(sorted(Counter(r["level"] for r in ov).items()))
    meta["overlap_methods"] = dict(sorted(Counter(r["method"] for r in ov).items()))
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n")


OVERLAP_COLS = ["roepas_id", "level", "cnsp_id", "score", "method", "ambiguous"]


def cmd_parse(a):
    data = load_list()
    rows = [clean(r) | {"type_id": r["typeId"]} for r in data["rows"]]
    OUT.mkdir(parents=True, exist_ok=True)
    procs, missing = [], 0
    for c in rows:
        if c["type_id"] != "1":
            continue
        p = {k: v for k, v in c.items() if k != "type_id"}
        p["url"] = BASE + DETAIL_PATH["1"].format(c["id"])
        p["is_test"] = is_test(c)
        cf = detail_cache(c["id"])
        if cf.exists():
            p.update(parse_detail(gzip.decompress(cf.read_bytes()).decode("utf-8")))
            p["detail_available"] = True
        else:
            missing += 1
            p["detail_available"] = False
        dbg(f"parsed {c['id']}: {len(p.get('documents', []))} documents")
        procs.append(mask_emails(p))
    procs.sort(key=lambda p: p["id"])
    (OUT / "procedures.json").write_text(json.dumps(procs, ensure_ascii=False, indent=1) + "\n")
    flat = []
    for p in procs:
        q = {k: v for k, v in p.items() if k not in ("documents", "forms", "issued_documents", "legal_acts",
                                                    "time_limits", "contact", "annexes")}
        q["documents_count"] = len(p.get("documents", []))
        q["required_documents_count"] = sum(1 for d in p.get("documents", []) if d["required"])
        q["forms_count"] = len(p.get("forms", []))
        q["form_urls"] = [f["url"] for f in p.get("forms", [])]
        q["issued_documents"] = [d["name"] for d in p.get("issued_documents", [])]
        q["legal_acts"] = [f"{a['kind']} {a['number']}/{a['year']}" for a in p.get("legal_acts", [])]
        q["time_limits"] = "; ".join(f"{k}: {v}" for k, v in p.get("time_limits", {}).items())
        q["contact_email"] = p.get("contact", {}).get("email", "")
        q["contact_phone"] = p.get("contact", {}).get("phone", "")
        q["contact_address"] = p.get("contact", {}).get("address", "")
        flat.append(q)
    cols = list(flat[0].keys())
    for q in flat:
        for k in q:
            if k not in cols:
                cols.append(k)
    write_csv(OUT / "procedures.csv", flat, cols)

    inst = sorted(({k: v for k, v in c.items() if k not in ("type_id", "annexes", "target_audience", "areas",
                                                          "domain", "category", "availability", "description")}
                   | {"url": BASE + DETAIL_PATH["2"].format(c["id"])} for c in rows if c["type_id"] == "2"),
                  key=lambda r: r["id"])
    write_csv(OUT / "institutions.csv", inst, list(inst[0].keys()))
    info = sorted(({k: v for k, v in c.items() if k in ("id", "name", "description", "target_audience", "areas")}
                   | {"url": BASE + DETAIL_PATH["3"].format(c["id"])} for c in rows if c["type_id"] == "3"),
                  key=lambda r: r["id"])
    write_csv(OUT / "info_pages.csv", info, list(info[0].keys()))
    (OUT / "labels.json").write_text(json.dumps((data.get("meta") or {}).get("facetLabels", {}),
                                                ensure_ascii=False, indent=1, sort_keys=True) + "\n")

    ov = overlap(procs)
    write_csv(OUT / "overlap.csv", ov, OVERLAP_COLS)
    det = [p for p in procs if p["detail_available"]]

    def cov(fn):
        return sum(1 for p in det if fn(p))
    meta = {
        "source": BASE,
        # The date of the data is the date of the fetch (the stats file of the fetch), not the date of the parse.
        "run_date": time.strftime("%Y-%m-%d", time.localtime((CACHE / "_fetch_stats.json").stat().st_mtime if (CACHE / "_fetch_stats.json").exists() else time.time())),
        "list_tries": data.get("tries"),
        "rows": len(rows),
        "procedures": len(procs),
        "institutions": len(inst),
        "info_pages": len(info),
        "procedures_without_detail": missing,
        "test_procedures": sum(1 for p in procs if p["is_test"]),
        "availability": dict(sorted(Counter(p["availability"] for p in procs).items())),
        "coverage_of_detail_pages": {
            "detail_pages": len(det),
            "documents": cov(lambda p: p["documents"]),
            "forms_with_url": cov(lambda p: p["forms"]),
            "issued_documents": cov(lambda p: p["issued_documents"]),
            "time_limits": cov(lambda p: p["time_limits"]),
            "legal_acts": cov(lambda p: p["legal_acts"]),
            "appeal": cov(lambda p: p["appeal"]),
            "fees": cov(lambda p: p["fees"]),
            "last_update": cov(lambda p: p["last_update"]),
            "apply_url": cov(lambda p: p["apply_url"]),
            "contact_email": cov(lambda p: p["contact"]["email"]),
        },
        "overlap_with_cnsp": dict(sorted(Counter(r["level"] for r in ov).items())),
    }
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n")
    log(json.dumps(meta, ensure_ascii=False, indent=1))


def main():
    global DEBUG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--limit", type=int, help="test run: fetch only N procedure pages")
    f.add_argument("--refresh", action="store_true", help="fetch again, ignore the cache")
    p = sub.add_parser("parse")
    sub.add_parser("overlap").set_defaults(debug=False)
    for s in (f, p):
        s.add_argument("--debug", action="store_true", help="verbose logging")
    a = ap.parse_args()
    DEBUG = a.debug
    {"fetch": cmd_fetch, "parse": cmd_parse, "overlap": cmd_overlap}[a.cmd](a)


if __name__ == "__main__":
    main()
