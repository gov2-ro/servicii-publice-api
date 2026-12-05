"""Search over data/cnsp.sqlite: question in Romanian -> ranked services. Used by the MCP server and the evaluation.

Query side: fold (lower case, no diacritics), drop stop words, stem each token to a prefix term, join with OR, rank with bm25().
"""
import re
import sqlite3
import unicodedata
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "cnsp.sqlite"

STOP = set("""a ai al ale am are as asa asta at ati au aveti avem ca cand care cat ce cei cel cele cu cum da dar de deci din
dupa e ei el ele era este esti eu fi fie fara in intr într la le li lui ma mai me mi mie mod nu noi o ori pe pentru poate
prin sa sau se si sunt sunteti te ti tu un una unei unor unui va vei voi vreau vrea vrem vreti as aș sa să trebuie
cine unde cand cum doresc dori imi iti ne nevoie""".split())

# Column order of services_fts: name, categories, short_description, institution_name, domain, result
WEIGHT_SETS = {
    "A": (10, 4, 2, 3, 2, 1),   # start set of the brief
    "B": (10, 6, 3, 1, 1, 2),   # less weight for the institution and the domain, more for the text
}
SUFFIXES = tuple(sorted(
    "ilor ului elor ele ile uri ul ului ii ei ea a e i le lor ilor ilor area erea irea ării ari eri iri ător ători".split(),
    key=len, reverse=True))
MIN_STEM = 4

DEFAULT_STEMMER = "prefix5"
DEFAULT_WEIGHTS = "B"  # chosen by data/eval/gold.csv, see the activity log


def fold(text) -> str:
    d = unicodedata.normalize("NFKD", (text or "").lower())
    plain = "".join(c for c in d if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", plain).strip()


STOP_FOLDED = {fold(w) for w in STOP}


def stem(token: str, how: str) -> str:
    if how == "exact":
        return token
    if how == "prefix5":
        return token[:5]
    if how == "prefix6":
        return token[:6]
    if how == "suffix":
        for s in SUFFIXES:
            if token.endswith(s) and len(token) - len(s) >= MIN_STEM:
                return token[: -len(s)]
        return token
    raise ValueError(f"unknown stemmer {how!r}")


def query_terms(query: str, how: str) -> list:
    out = []
    for t in fold(query).split():
        if t in STOP_FOLDED or (len(t) < 2 and not t.isdigit()):
            continue
        s = stem(t, how)
        if s not in out:
            out.append(s)
    return out


def open_db(path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(path or DB_PATH).resolve()}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def find_services(query, institution_id=None, digitisation_level=None, domain=None, limit=10, *,
                  conn=None, stemmer=None, weights=None):
    """Return a list of dicts (rank order). Placeholder institutions never appear."""
    conn = conn or open_db()
    terms = query_terms(query, stemmer or DEFAULT_STEMMER)
    if not terms:
        return []
    match = " OR ".join(f'"{t}"*' for t in terms)
    w = WEIGHT_SETS[weights or DEFAULT_WEIGHTS] if not isinstance(weights, (tuple, list)) else weights
    sql = f"""SELECT s.id, s.name, s.slug, s.institution_id, s.institution_name, s.digitisation_level, s.domain, s.url,
                     s.detail_available, s.short_description, bm25(services_fts, {",".join(str(x) for x in w)}) AS score
              FROM services_fts JOIN services s ON s.id = services_fts.rowid
              JOIN institutions i ON i.id = s.institution_id
              WHERE services_fts MATCH ? AND i.is_placeholder = 0"""
    args = [match]
    if institution_id is not None:
        sql += " AND s.institution_id = ?"
        args.append(int(institution_id))
    if digitisation_level:
        sql += " AND s.digitisation_level = ?"
        args.append(digitisation_level)
    if domain:
        sql += " AND s.domain LIKE ?"
        args.append(f"%{domain}%")
    sql += " ORDER BY score, s.id LIMIT ?"
    args.append(int(limit))
    rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        desc = d.pop("short_description") or ""
        d["snippet"] = desc[:200] + ("…" if len(desc) > 200 else "")
        d["detail_available"] = bool(d["detail_available"])
        out.append(d)
    return out


def find_institutions(query, limit=10, *, conn=None):
    """Match every query token as a prefix of a word of the folded name. Placeholders are hidden. Rank: shorter name first."""
    conn = conn or open_db()
    toks = [t for t in fold(query).split() if t not in STOP_FOLDED]
    if not toks:
        return []
    hits = []
    for r in conn.execute("SELECT id, name, parent_name, services_count FROM institutions WHERE is_placeholder = 0 ORDER BY id"):
        words = fold(r["name"]).split()
        if all(any(w.startswith(t) for w in words) for t in toks):
            hits.append(dict(r))
    hits.sort(key=lambda d: (0 if d["services_count"] else 1, len(d["name"]), d["id"]))
    return hits[:int(limit)]
