#!/usr/bin/env python3
"""Mirror of the CNSP catalogue (serviciipublice.gov.ro).

  uv run scripts/scrape.py fetch [--limit N] [--refresh] [--debug]   # network -> cache/
  uv run scripts/scrape.py parse [--debug]                           # cache/ -> data/ (offline)

The site has no data API. The HTML is server-rendered; the service ID is only in the
RSC payload (React key of each list row), so the list parser reads both.
"""
import argparse
import csv
import hashlib
import json
import math
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser as HTML

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache"
DATA = ROOT / "data"
BASE = "https://serviciipublice.gov.ro"
UA = "gov2.ro CNSP mirror (+https://gov2.ro)"
MIN_GAP = 1.0  # seconds between requests
MAX_CONSECUTIVE_ERRORS = 5
BACKOFF = (5, 15, 45)
EVENT_KINDS = {"viata": "life_events", "business": "business_events"}
MONTHS = {m: i + 1 for i, m in enumerate(
    "ianuarie februarie martie aprilie mai iunie iulie august septembrie octombrie noiembrie decembrie".split())}
PLACEHOLDER_IDS = {2294, 2312, 2743, 2814}  # CNSP test rows, 0 services each (checked 2026-12-05)
PLACEHOLDER_RE = re.compile(r"\b(test|exemplu)\b", re.I)
UNAVAILABLE = "Informație indisponibilă momentan."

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
        self.consecutive = 0
        self.cached_hits = 0
        self.start = time.time()

    @staticmethod
    def cache_path(path):
        name = re.sub(r"[^A-Za-z0-9._=-]+", "_", path.strip("/")) or "root"
        digest = hashlib.sha1(path.encode()).hexdigest()[:10]
        return CACHE / f"{name[:90]}-{digest}.html"

    def get(self, path):
        """Return cached bytes; fetch when missing (or --refresh). Return None on a failed URL."""
        f = self.cache_path(path)
        if f.exists() and not self.refresh:
            self.cached_hits += 1
            return f.read_bytes()
        for attempt in range(len(BACKOFF) + 1):
            wait = MIN_GAP - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.requests += 1
            req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = r.read()
                self.consecutive = 0
                CACHE.mkdir(exist_ok=True)
                f.write_bytes(body)
                dbg(f"GET {path} -> {len(body)} bytes")
                return body
            except urllib.error.HTTPError as e:
                dbg(f"GET {path} -> HTTP {e.code}")
                if e.code in (401, 403):
                    raise Blocked(f"HTTP {e.code} on {path}: the site blocks the crawler")
                retry = e.code == 429 or e.code >= 500
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                dbg(f"GET {path} -> {e!r}")
                retry = True
            if retry and attempt < len(BACKOFF):
                log(f"retry {path} in {BACKOFF[attempt]}s")
                time.sleep(BACKOFF[attempt])
                continue
            break
        self.errors += 1
        self.consecutive += 1
        log(f"ERROR {path} ({self.consecutive} in a row)")
        if self.consecutive >= MAX_CONSECUTIVE_ERRORS:
            raise Blocked(f"{MAX_CONSECUTIVE_ERRORS} errors in a row; last on {path}")
        return None


def rsc_text(html):
    """Concatenate the RSC chunks of a page into one string."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,(".*?")\]\)</script>', html, re.S)
    return "".join(json.loads(c) for c in chunks)


def list_rows(html):
    """Service list rows: [{id, slug, name, institution_name, digitisation_level, domain}]."""
    ids = re.findall(r'\["\$","tr","(\d+)"', rsc_text(html))
    rows = HTML(html).css("tbody tr")
    if len(ids) != len(rows):
        raise ValueError(f"list page: {len(ids)} RSC ids but {len(rows)} rows")
    out = []
    for sid, tr in zip(ids, rows):
        tds = tr.css("td")
        a = tds[0].css_first("a")
        out.append({
            "id": int(sid),
            "slug": a.attributes["href"].removeprefix("/serviciu/"),
            "name": a.attributes.get("title") or txt(a),
            "institution_name": txt(tds[1]),
            "digitisation_level": txt(tds[2]),
            "domain": "" if txt(tds[3]) in ("–", "-") else txt(tds[3]),
        })
    return out


def last_page(html):
    pages = [int(n) for n in re.findall(r'aria-label="Pagina (\d+)"', html)]
    return max(pages) if pages else 1


def inst_list_rows(html):
    out = []
    for art in HTML(html).css("article"):
        a = art.css_first("a[href^='/institutii/']")
        if not a:
            continue
        p = art.css_first("h3 + p")
        strong = art.css_first("strong")
        out.append({
            "id": int(a.attributes["href"].rsplit("/", 1)[1]),
            "name": txt(art.css_first("h3")),
            "parent_name": txt(p).removeprefix("Subordonată").strip() if p else "",
            "services_count": int(txt(strong)) if strong and txt(strong).isdigit() else 0,
        })
    return out


def event_groups(html):
    """Events of one kind from the RSC of an events page: [{slug, name, group}]."""
    s = rsc_text(html)
    out = []
    for g in re.finditer(r'\{"label":"([^"]+)","items":\[(.*?)\]\}', s):
        for it in re.finditer(r'\{"slug":"([^"]+)","name":"([^"]+)"', g.group(2)):
            out.append({"slug": it.group(1), "name": it.group(2), "group": g.group(1)})
    return out


def cmd_fetch(args):
    global DEBUG
    DEBUG = args.debug
    F = Fetcher(args.refresh)
    lim = args.limit

    def page(path):
        body = F.get(path)
        return body.decode() if body else None

    try:
        # 1. service list pages
        first = page("/servicii?page=1")
        pages = min(last_page(first), lim) if lim else last_page(first)
        log(f"service list: {pages} pages")
        slugs = []
        for p in range(1, pages + 1):
            html = first if p == 1 else page(f"/servicii?page={p}")
            if html:
                slugs += [r["slug"] for r in list_rows(html)]
        # 1b. The list order is unstable for equal names, so a row can move to the next page.
        # Fetch the pages around repeated IDs again until the unique IDs reach the site total.
        total = int(re.search(r"</span> <!-- -->din <span[^>]*>(\d+)", first, re.S).group(1))
        for rnd in range(2, 7):
            if lim:
                break
            where = {}
            for p in range(1, pages + 1):
                for html in list_variants(p):
                    for r in list_rows(html):
                        where.setdefault(r["id"], set()).add(p)
            log(f"unique service IDs in list: {len(where)} of {total}")
            if len(where) >= total:
                break
            near = {q for ps in where.values() if len(ps) > 1 for p in ps for q in (p - 1, p, p + 1)}
            near |= {p for p in range(1, pages + 1) if not any(True for _ in list_variants(p))}
            for p in sorted(q for q in near if 1 <= q <= pages):
                html = page(f"/servicii?page={p}&r={rnd}")
                if html:
                    slugs += [r["slug"] for r in list_rows(html)]
        # 2. institution list pages
        first = page("/institutii?page=1")
        ipages = min(last_page(first), lim) if lim else last_page(first)
        iids = []
        for p in range(1, ipages + 1):
            html = first if p == 1 else page(f"/institutii?page={p}")
            if html:
                iids += [r["id"] for r in inst_list_rows(html)]
        # 3. events and domains
        events = set()
        for kind in EVENT_KINDS:
            html = page(f"/evenimente-{kind}")
            events |= {(kind, e["slug"]) for e in event_groups(html)}
            events |= {(kind, s) for s in re.findall(rf'href="/evenimente-{kind}/([a-z0-9-]+)"', html)}
        events = sorted(events)
        page("/domenii")
        # 4. details
        todo = [f"/serviciu/{s}" for s in sorted(set(slugs))[: lim or None]]
        todo += [f"/institutii/{i}" for i in sorted(set(iids))[: lim or None]]
        todo += [f"/evenimente-{k}/{s}" for k, s in events[: lim or None]]
        log(f"details to get: {len(todo)}")
        for n, path in enumerate(todo, 1):
            F.get(path)
            if n % 100 == 0:
                log(f"{n}/{len(todo)} requests={F.requests} errors={F.errors} elapsed={time.time() - F.start:.0f}s")
    except Blocked as e:
        log(f"STOP: {e}")
        report_fetch(F)
        return 2
    report_fetch(F)
    return 0


def report_fetch(F):
    log(f"fetch done: requests={F.requests} cache_hits={F.cached_hits} errors={F.errors} "
        f"seconds={time.time() - F.start:.0f}")
    CACHE.mkdir(exist_ok=True)
    (CACHE / "_fetch_stats.json").write_text(json.dumps(
        {"requests": F.requests, "cache_hits": F.cached_hits, "errors": F.errors,
         "seconds": round(time.time() - F.start)}), "utf-8")


# ---------------------------------------------------------------- parse

def txt(node):
    if node is None:
        return ""
    return re.sub(r"\s+", " ", node.text(separator="")).strip()


def inst_services(html):
    """Services on an institution page: [{id, slug, name, digitisation_level}]. IDs come from the RSC keys."""
    keys = re.findall(r'\["\$","li","(\d+)",\{"children":\["\$","\$L\w+",null,\{"href":"/serviciu/', rsc_text(html))
    lis = HTML(html).css("main section ul li > a[href^='/serviciu/']")
    if len(keys) != len(lis):
        raise ValueError(f"institution page: {len(keys)} RSC ids but {len(lis)} rows")
    out = []
    for k, a in zip(keys, lis):
        spans = a.css("span")
        out.append({"id": int(k), "slug": a.attributes["href"].removeprefix("/serviciu/"),
                    "name": txt(a.css_first("div.font-medium")),
                    "digitisation_level": txt(spans[-2]) if len(spans) > 2 and txt(spans[-1]).startswith("cu ") else txt(spans[-1])})
    return out


def list_variants(p):
    """Cached copies of service list page p (the first fetch and the recovery passes `&r=N`)."""
    out = []
    for path in [f"/servicii?page={p}"] + [f"/servicii?page={p}&r={k}" for k in range(2, 7)]:
        html = cached(path)
        if html:
            out.append(html)
    return out


def cached(path):
    f = Fetcher.cache_path(path)
    return f.read_text("utf-8") if f.exists() else None


def date_iso(s):
    m = re.match(r"(\d{1,2}) (\w+) (\d{4})", s or "")
    if not m or m.group(2).lower() not in MONTHS:
        return ""
    return f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"


def children(node):
    return [c for c in node.iter(include_text=False)]


def split_joined(text: str) -> str:
    """CNSP joins some values in one element: "49.00 RON20.00 RON", "OUG. 152/2020OMAI 202/2007". Put "; " between them."""
    text = re.sub(r"(RON|EUR|lei)(?=\d)", r"\1; ", text)
    return re.sub(r"(/\d{4})(?=[A-ZĂÂÎȘȚ])", r"\1; ", text)


def blocks(content):
    """List of text items from a card body: li items, else p items."""
    if content is None:
        return []
    items = [txt(li.css("span")[-1] if li.css("span") and li.parent.tag == "ol" else li)
             for li in content.css("li")]
    if not items:
        items = [txt(p) for p in content.css("p")]
    if not items and txt(content):
        items = [txt(content)]
    return [i for i in items if i and i != UNAVAILABLE and re.search(r"[^\W_]", i)]  # drop "|||", ".", "-"


CHANNEL_TYPES = {"la ghișeu": "ghiseu", "online": "online", "prin poștă": "posta", "telefonic": "telefon",
                 "prin e-mail": "email"}


def parse_service(html, sid, slug, row):
    t = HTML(html)
    for n in t.css("script,style,svg"):
        n.decompose()
    main = t.css_first("main")
    header = main.css_first("header")
    rec = {"id": sid, "slug": slug, "url": f"{BASE}/serviciu/{slug}"}
    rec["name"] = txt(main.css_first("h1"))
    rec["short_description"] = txt(header.css_first("p.max-w-3xl"))
    inst = header.css_first("a[href^='/institutii/']")
    rec["institution_id"] = int(inst.attributes["href"].rsplit("/", 1)[1]) if inst else None
    rec["institution_name"] = (inst.attributes.get("title") or txt(inst)) if inst else ""
    legal = ""
    for p in header.css("p"):
        if txt(p).startswith("Bază legală:"):
            legal = txt(p).removeprefix("Bază legală:").strip()
    rec["legal_basis"] = legal
    # side facts
    dl = {txt(d.css_first("dt")): d.css_first("dd") for d in main.css("aside dl > div")}
    rec["digitisation_level"] = txt(dl.get("Nivel de digitalizare")) or row.get("digitisation_level", "")
    rec["last_updated"] = date_iso(txt(dl.get("Ultima actualizare")))
    rec["categories"] = [txt(li) for li in dl["Categorie"].css("li")] if dl.get("Categorie") else []
    rec["domain"] = row.get("domain", "")
    rec["beneficiaries"] = txt(dl.get("Beneficiari"))
    fee_label = txt(dl.get("Taxă"))
    rec["fee_free"] = True if fee_label == "Gratuit" else False if fee_label == "Cu taxă" else None
    # links under the header (access / info)
    rec["access_url"] = rec["info_url"] = ""
    for a in header.css("div a[href]"):
        href, label = a.attributes["href"], txt(a)
        if href.startswith("#") or href.startswith("/"):
            continue
        if "Accesează" in label and not rec["access_url"]:
            rec["access_url"] = href
        elif not rec["info_url"]:
            rec["info_url"] = href
        dbg(f"  header link [{label}] {href}")
    # cards by title
    cards = {}
    for sec in main.css("section"):
        h3 = sec.css_first("h3")
        if h3 is None:
            continue
        kids = children(sec)
        cards[txt(h3)] = kids[1] if len(kids) > 1 else None
    rec["who_can_apply"] = " ".join(blocks(cards.get("Cine poate solicita")))
    rec["required_documents"] = blocks(cards.get("Documente necesare"))
    rec["steps"] = blocks(cards.get("Pașii procedurii"))
    term = txt(cards.get("Termene"))
    rec["term_text"] = "" if term == UNAVAILABLE else term
    for key, label in (("term_average_days", "mediu"), ("term_max_days", "maxim")):
        m = re.search(rf"Termen {label} de soluționare:\s*(\d+)\s*zi|Termen {label}:\s*(\d+)\s*zi", term)
        rec[key] = int(m.group(1) or m.group(2)) if m else None
    rec["fee"] = split_joined(" ".join(blocks(cards.get("Taxe"))))
    rec["result"] = " ".join(blocks(cards.get("Rezultat")))
    chans = []
    body = cards.get("Canale disponibile")
    if body is not None and txt(body) != UNAVAILABLE:
        for box in body.css("div"):
            kids = children(box)
            head = kids[0] if kids else None
            if len(kids) < 2 or head.tag != "div" or len(head.css("div")) > 1 or not txt(head):
                continue
            label = txt(head)
            a = box.css_first("a[href]")
            ps = [txt(p) for p in box.css("p")]
            spans = [txt(x) for x in head.css("span") if txt(x)]
            dbg(f"  channel labels: {spans}")
            kind = CHANNEL_TYPES.get(spans[0].lower(), spans[0].lower()) if spans else label.lower()
            chans.append({"type": kind, "recommended": len(spans) > 1,
                          "url": a.attributes["href"] if a else "", "address": " ".join(ps)})
    rec["channels"] = chans
    rec["life_events"] = []
    rec["business_events"] = []
    return rec


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: flat(r.get(k)) for k in fields})


def flat(v):
    if isinstance(v, list):
        if v and isinstance(v[0], dict):
            return " | ".join(";".join(str(x) for x in d.values() if x) for d in v)
        return " | ".join(str(x) for x in v)
    if v is None:
        return ""
    return v


def cmd_parse(args):
    global DEBUG
    DEBUG = args.debug
    DATA.mkdir(exist_ok=True)
    # service list
    first = cached("/servicii?page=1")
    if first is None:
        log("cache is empty: run fetch first")
        return 1
    rows = {}
    for p in range(1, last_page(first) + 1):
        for html in list_variants(p):
            for r in list_rows(html):
                rows[r["id"]] = r
    # domains
    domains = []
    s = rsc_text(first)
    m = re.search(r'"domains":(\[\{.*?\}\]),"', s)
    for d in json.loads(m.group(1)):
        domains.append({"id": int(d["id"]), "slug": d["slug"], "name": d["name"],
                        "services_count": d["servicesCount"], "description": d.get("description") or ""})
    domains.sort(key=lambda d: d["id"])
    write_csv(DATA / "domains.csv", ["id", "slug", "name", "services_count", "description"], domains)
    # institutions
    inst = {}
    ifirst = cached("/institutii?page=1")
    for p in range(1, last_page(ifirst) + 1 if ifirst else 1):
        html = cached(f"/institutii?page={p}")
        for r in (inst_list_rows(html) if html else []):
            inst[r["id"]] = r
    name_to_id = {}
    inst_svc = {}
    for r in inst.values():
        name_to_id[r["name"]] = None if r["name"] in name_to_id else r["id"]  # None: name is not unique
    for i, r in inst.items():
        r["url"] = f"{BASE}/institutii/{i}"
        r["type"] = ""
        r["parent_id"] = None
        r["service_slugs"] = []
        html = cached(f"/institutii/{i}")
        if html is None:
            continue
        t = HTML(html)
        h = t.css_first("main header")
        if h is None:
            continue
        sp = h.css_first("span")
        r["type"] = txt(sp)
        pa = h.css_first("a[href^='/institutii/']")
        if pa:
            r["parent_id"] = int(pa.attributes["href"].rsplit("/", 1)[1])
        r["service_slugs"] = [a.attributes["href"].removeprefix("/serviciu/")
                              for a in t.css("main section ul li > a[href^='/serviciu/']")]
        for x in inst_services(html):
            inst_svc.setdefault(x["id"], []).append({**x, "institution_id": i, "institution_name": r["name"]})
    insts = [inst[i] for i in sorted(inst)]
    for r in insts:
        r["is_placeholder"] = bool(PLACEHOLDER_RE.search(r["name"]))
    found = {r["id"] for r in insts if r["is_placeholder"]}
    if found != PLACEHOLDER_IDS:
        log(f"WARNING: placeholder rule gives {sorted(found)}, known list is {sorted(PLACEHOLDER_IDS)}")
    write_csv(DATA / "institutions.csv",
              ["id", "name", "type", "parent_id", "services_count", "url", "parent_name", "is_placeholder"], insts)
    # events
    events = {k: {} for k in EVENT_KINDS}
    for kind in EVENT_KINDS:
        html = cached(f"/evenimente-{kind}")
        if html is None:
            continue
        for e in event_groups(html):
            events[kind][e["slug"]] = {**e, "services_count": 0, "service_slugs": []}
        for slug, name in re.findall(rf'<a[^>]*href="/evenimente-{kind}/([a-z0-9-]+)"[^>]*><span[^>]*></span><span[^>]*>([^<]+)</span>', html):
            events[kind].setdefault(slug, {"slug": slug, "name": name, "group": "", "services_count": 0, "service_slugs": []})
        for slug, e in events[kind].items():
            ph = cached(f"/evenimente-{kind}/{slug}")
            if ph is None:
                continue
            tt = HTML(ph)
            sec = tt.css_first("main section[aria-label]")
            m = re.search(r"(\d+) de servicii asociate", txt(sec)) if sec else None
            e["services_count"] = int(m.group(1)) if m else 0
            e["service_slugs"] = sorted({a.attributes["href"].removeprefix("/serviciu/")
                                         for a in tt.css("main a[href^='/serviciu/']")})
    for kind, name in EVENT_KINDS.items():
        evs = sorted(events[kind].values(), key=lambda e: e["slug"])
        write_csv(DATA / f"{name}.csv", ["slug", "name", "group", "services_count", "service_slugs"], evs)
    # Cross-check the list against the institution pages (the list order is unstable, so rows can be lost).
    for r in rows.values():
        r["list_source"] = "list"
    only_inst = sorted(set(inst_svc) - set(rows))
    only_list = sorted(set(rows) - set(inst_svc))
    slug_diff = sorted(i for i in set(rows) & set(inst_svc) if rows[i]["slug"] != inst_svc[i][0]["slug"])
    dbg(f"on institution pages only: {only_inst}; in list only: {only_list}; slug differs: {slug_diff}")
    for i in only_inst:
        x = inst_svc[i][0]
        rows[i] = {"id": i, "slug": x["slug"], "name": x["name"], "institution_name": x["institution_name"],
                   "institution_id": x["institution_id"], "digitisation_level": x["digitisation_level"],
                   "domain": "", "list_source": "institution_page"}
    # services
    services = []
    missing = 0
    shared = 0
    for sid in sorted(rows):
        row = rows[sid]
        html = cached(f"/serviciu/{row['slug']}")
        owner = None
        if html is None:
            missing += 1
        else:
            m = re.search(r'serviceId\\":\\"(\d+)', html)
            owner = int(m.group(1)) if m else sid
        # Equal names give equal slugs, so one URL serves several services. The page names
        # its own service ID in the RSC payload; only that service owns the page.
        if owner == sid:
            rec = parse_service(html, sid, row["slug"], row)
            rec["detail_available"] = True
        else:
            shared += owner is not None
            rec = {"id": sid, "slug": row["slug"], "url": f"{BASE}/serviciu/{row['slug']}", "name": row["name"],
                   "institution_id": row.get("institution_id") or name_to_id.get(row["institution_name"]),
                   "institution_name": row["institution_name"],
                   "digitisation_level": row["digitisation_level"], "domain": row["domain"],
                   "detail_available": False, "shared_slug_owner_id": owner if owner != sid else None}
        rec["list_source"] = row["list_source"]
        for kind, field in EVENT_KINDS.items():
            rec[field] = sorted(s for s, e in events[kind].items() if row["slug"] in e["service_slugs"])
        services.append(rec)
    dbg(f"services without detail in cache: {missing}")
    (DATA / "services.json").write_text(json.dumps(services, ensure_ascii=False, indent=1) + "\n", "utf-8")
    fields = ["id", "slug", "url", "name", "short_description", "institution_id", "institution_name",
              "digitisation_level", "domain", "categories", "beneficiaries", "who_can_apply", "fee_free", "fee",
              "legal_basis", "info_url", "access_url", "required_documents", "steps", "term_average_days",
              "term_max_days", "term_text", "channels", "result", "last_updated", "life_events", "business_events",
              "detail_available", "shared_slug_owner_id", "list_source"]
    write_csv(DATA / "services.csv", fields, services)
    # checks + meta
    inst_ids = set(inst)
    bad = [s["id"] for s in services if s["institution_id"] not in inst_ids]
    ids = [s["id"] for s in services]
    own = [s for s in services if s["detail_available"]]  # coverage is measured on services with a detail page
    cover = {f: round(sum(1 for s in own if s.get(f) not in (None, "", [])) / max(len(own), 1), 3)
             for f in fields}
    stats = {}
    sf = CACHE / "_fetch_stats.json"
    if sf.exists():
        stats = json.loads(sf.read_text("utf-8"))
    meta = {
        "source": BASE, "run_date": time.strftime("%Y-%m-%d"),
        "counts": {"services": len(services), "service_list_rows": len(rows), "institutions": len(insts),
                   "domains": len(domains), "life_events": len(events["viata"]),
                   "business_events": len(events["business"]), "services_missing_detail": missing,
                   "services_without_own_detail_page": shared},
        "checks": {"ids_only_on_institution_pages": only_inst, "ids_only_in_list": only_list,
                   "slug_differs_list_vs_institution_page": slug_diff,"duplicate_service_ids": len(ids) - len(set(ids)),
                   "services_with_unknown_institution": len(bad), "unknown_institution_service_ids": bad[:20]},
        "last_fetch": stats, "field_coverage": cover,
    }
    (DATA / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", "utf-8")
    log(json.dumps(meta["counts"], ensure_ascii=False))
    log(json.dumps(meta["checks"], ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--limit", type=int, help="test run: N list pages, N details of each kind")
    f.add_argument("--refresh", action="store_true", help="fetch again, ignore the cache")
    p = sub.add_parser("parse")
    for s in (f, p):
        s.add_argument("--debug", action="store_true", help="verbose logging")
    args = ap.parse_args()
    return {"fetch": cmd_fetch, "parse": cmd_parse}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
