"""Search over the ROePAS tables of data/cnsp.sqlite: question in Romanian -> ranked local procedures.

Same query side as scripts/search.py (fold, stem, query_groups); it does not change that file.
Place: a county or a city, as an argument or found in the query. Rows with an equal name (the same procedure in many places) are grouped.
"""
import re
import sqlite3

from search import fold, query_groups, match_expr, STOP_FOLDED, phrase_pairs, variant_penalty, open_db  # noqa: F401  (open_db: re-export for the callers)
import search  # noqa: E402  (confidence rule v3)

# Column order of roepas_fts: name, description, category, institution_name, domain
WEIGHT_SETS = {
    "A": (10, 3, 4, 2, 1),
    "B": (10, 5, 3, 1, 1),
}
DEFAULT_STEMMER = "prefix5"
DEFAULT_WEIGHTS = "A"
POOL = 400
NAME_MIN_TERMS = 2       # the name holds at least min(NAME_MIN_TERMS, N) query words
# A question with no place was tried as `low` (real dev: no wrong answer found, ROePAS gold right kept `high` 29 to 16): dropped, see the activity log.
PAYMENT_LOW = True       # a payment question: every row `low`
CONTEXT_DROP = True
CONTEXT_TOP = 10
CONFIDENCE_MIN_TERMS = 2
SOURCE = "ROePAS (roepas.ro), Autoritatea pentru Digitalizarea României"
PLACE_MIN_LEN = 4
PLACE_SKIP = {"roman"}  # the city Roman is also the folded word "român"; give it with `city`

SECTOR_RE = re.compile(r"^(sector|sectorul)\s*\d$")


def strip_inst(name, inst):
    """ROePAS procedure names can end with ' - <institution>'. Remove that suffix."""
    fn, fi = fold(name), fold(inst)
    if fi and fn.endswith(" " + fi):
        fn = fn[: -len(fi)].strip()
    return fn


def strip_place(p):
    """Folded name of a procedure without the place suffix: ' - Sector 1', ' - <city>', ' - <county>', ' - Primaria ...', ' - <institution>'.

    `p` has the keys name, institution_name, city, county."""
    name, inst = p["name"], fold(p["institution_name"])
    place = {fold(p["city"]), fold(p["county"]), "bucuresti"}
    while " - " in name:
        head, tail = name.rsplit(" - ", 1)
        t = fold(tail)
        if t in place or SECTOR_RE.match(t) or t.startswith(("primaria", "municipiul", "orasul", "comuna")) or (inst and (t == inst or t in inst)):
            name = head
        else:
            break
    return strip_inst(name, p["institution_name"])


_PLACES = {}


def place_index(conn):
    """(counties, cities): a set of folded county names and a dict folded city name -> set of folded county names. Cached for each connection."""
    cached = _PLACES.get(id(conn))
    if cached is None:
        counties, cities = set(), {}
        for r in conn.execute("SELECT DISTINCT county_fold, city_fold FROM roepas_procedures WHERE is_test = 0"):
            if r[0]:
                counties.add(r[0])
            if r[1]:
                cities.setdefault(r[1], set()).add(r[0])
        cached = (counties, cities)
        _PLACES[id(conn)] = cached
    return cached


def detect_place(conn, query):
    """Find one county or city name in the query. Return (value, query without the name), or (None, query) when none or several are found."""
    counties, cities = place_index(conn)
    toks = ["sector" if t == "sectorul" else t for t in fold(query).split()]   # "Sectorul 3" is the place "sector 3"
    found, used = set(), set()
    i = 0
    while i < len(toks):
        for n in (3, 2, 1):
            gram = " ".join(toks[i:i + n])
            if len(gram) < PLACE_MIN_LEN or gram in STOP_FOLDED or gram in PLACE_SKIP or i + n > len(toks):
                continue
            if gram in counties or (gram in cities and len(cities[gram]) == 1):
                found.add(gram)
                used.update(range(i, i + n))
                i += n - 1
                break
        i += 1
    if len(found) != 1:
        return None, query
    return next(iter(found)), " ".join(t for j, t in enumerate(toks) if j not in used)


def confidence(groups, row, gap=None):
    """The CNSP rule of `search.confidence` (v3), on the ROePAS columns (name, description, category, institution). All must be true for `high`:
    min(2, N) of the N query words in the text; one query word in the name; for a one-word query, rank 1 leads rank 2 by `search.CONFIDENCE_MIN_GAP`."""
    if not groups:
        return "low"
    text = " ".join(str(row.get(k) or "") for k in ("name", "description", "category", "institution_name"))
    if search.covered(groups, text) < min(CONFIDENCE_MIN_TERMS, len(groups)) or search.covered(groups, row.get("name") or "") < min(NAME_MIN_TERMS, len(groups)):
        return "low"
    if len(groups) == 1 and gap is not None and gap < search.CONFIDENCE_MIN_GAP:
        return "low"
    return "high"


def find_local_services(query, county=None, city=None, limit=10, *, conn, stemmer=None, weights=None, detect=True, boost=True, group=True):
    """Return (rows, info). Rows are in rank order, one for each group of equal names. Test rows never appear.

    info: `place` (the applied filter: {"county"|"city": value, "from": "argument"|"query"} or None), `place_dropped` (True when a place
    found in the query gave no result and was removed), `confidence`."""
    info = {"place": None, "place_dropped": False, "payment": search.payment_intent(query), "place_missing": False, "confidence": "low"}
    auto, orig = None, query
    if county:
        info["place"] = {"county": fold(county), "from": "argument"}
    elif city:
        info["place"] = {"city": fold(city), "from": "argument"}
    elif detect:
        auto, rest = detect_place(conn, query)
        if auto:
            info["place"] = {"city_or_county": auto, "from": "query"}
            query = rest
    groups = query_groups(query, stemmer or DEFAULT_STEMMER, True)
    if not groups:
        return [], info
    rows = _run(conn, groups, info["place"], weights, boost, query)
    if CONTEXT_DROP and len(groups) >= 3 and rows:
        # A query word that no name of the top rows holds is context ("divorț" in "schimbare nume divorț"). A rare context word lifts
        # long legal texts that name it. Search again without it, when 2 or more words stay.
        words = [fold(d["name"]).split() for d in rows[:CONTEXT_TOP]]
        counties, cities = place_index(conn)
        place_words = {w for name in (*counties, *cities) for w in name.split()}   # a place word stays: it is no context, it narrows the search
        keep = [alts for alts in groups
                if any(w.startswith(t) for ws in words for w in ws for a in alts for t in a) or any(w.startswith(t) for w in place_words for a in alts for t in a)]
        if 2 <= len(keep) < len(groups):
            groups = keep
            rows = _run(conn, groups, info["place"], weights, boost, query)
    if not rows and auto:  # a place name in the query can be a false hit: try again without it
        info["place"], info["place_dropped"] = None, True
        rows = _run(conn, query_groups(orig, stemmer or DEFAULT_STEMMER, True), None, weights, boost, orig)
    if group:
        by_key, out = {}, []
        for d in rows:
            k = d["gkey"]
            place = d["city"] or d["county"] or ""
            if k in by_key:
                by_key[k]["variant_ids"].append(d["id"])
                by_key[k]["_places"].add(place)
            else:
                d["variant_ids"] = [d["id"]]
                d["_places"] = {place}
                by_key[k] = d
                out.append(d)
        for d in out:
            d["variants"] = len(d["variant_ids"])
            d["variant_ids"] = d["variant_ids"][:10]
            d["places"] = len(d.pop("_places") - {""})  # distinct places (city, else county) of the group; variant_ids shows at most 10
        rows = out
    rows = rows[:int(limit)]
    for i, d in enumerate(rows):
        d["confidence"] = confidence(groups, d, rows[1]["score"] - d["score"] if i == 0 and len(rows) > 1 else None)
    if PAYMENT_LOW and search.payment_intent(orig, online=False):   # the catalogue lists filings and requests, not payments: no row answers "how do I pay"
        for d in rows:
            d["confidence"] = "low"
    info["confidence"] = rows[0]["confidence"] if rows else "low"
    if not info["place"] and rows and (rows[0].get("variants", 1) > 1 or len({d["county"] for d in rows[:5]}) > 1):
        info["place_missing"] = True
    return rows, info


def _run(conn, groups, place, weights, boost, query=""):
    w = WEIGHT_SETS[weights or DEFAULT_WEIGHTS] if not isinstance(weights, (tuple, list)) else weights
    sql = f"""SELECT p.id, p.name, p.description, p.category, p.institution_name, p.county, p.city, p.availability, p.url, p.cnsp_id,
                     p.gkey, p.detail_available, bm25(roepas_fts, {",".join(str(x) for x in w)}) AS score
              FROM roepas_fts JOIN roepas_procedures p ON p.id = roepas_fts.rowid
              WHERE roepas_fts MATCH ? AND p.is_test = 0"""
    args = [match_expr(groups)]
    if place:
        if "county" in place:
            sql += " AND p.county_fold = ?"
            args.append(place["county"])
        elif "city" in place:
            sql += " AND (p.city_fold = ? OR p.county_fold = ?)"
            args += [place["city"]] * 2
        else:
            sql += " AND (p.city_fold = ? OR p.county_fold = ?)"
            args += [place["city_or_county"]] * 2
    sql += " ORDER BY score, p.id LIMIT ?"
    args.append(POOL)
    rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    if boost:
        for d in rows:
            d["score"] += variant_penalty(query, d["name"]) - 2.0 * phrase_pairs(groups, d["name"])
        rows.sort(key=lambda d: (d["score"], d["id"]))
    return rows
