"""Search over data/cnsp.sqlite: question in Romanian -> ranked services. Used by the MCP server and the evaluation.

Query side: fold (lower case, no diacritics), drop stop words, stem each token to a prefix term, join with OR, rank with bm25().
"""
import os
import re
import sqlite3
import unicodedata
from pathlib import Path

DB_PATH = Path(os.environ.get("CNSP_DB") or Path(__file__).resolve().parent.parent / "data" / "cnsp.sqlite")

STOP = set("""a ai al ale am are as asa asta at ati au aveti avem ca cand care cat ce cei cel cele cu cum da dar de deci din
dupa e ei el ele era este esti eu fi fie fara in intr într la le li lui ma mai me mi mie mod nu noi o ori pe pentru poate
prin sa sau se si sunt sunteti te ti tu un una unei unor unui va vei voi vreau vrea vrem vreti as aș sa să trebuie
cine unde cand cum doresc dori imi iti ne nevoie fac face faca unul second hand sh""".split())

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
    if how == "prefix4":
        return token[:4]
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


# Synonyms: key (consecutive query words) -> alternative words. An alternative of several words needs all of them.
# A row either helps a question of data/eval (ablation in the activity log), or states a plain Romanian equivalence:
# a common word for an official term, or an inflection that the 5-letter prefix misses (Opus review, 2026-12-05). Applied at query time as OR.
SYNONYMS = {
    "masina": ["autovehicul", "vehicul"],
    "autoturism": ["autovehicul", "vehicul"],
    "pisica": ["animale companie"],
    "buletin": ["cartii identitate"],   # common word for the ID card
}


# Word-form rule: a 5-letter stem that ends in l or e also matches the same stem with the ending i (copil/copii, carte/carti).
# It replaces the hand rows "carte" and "copil" of SYNONYMS (same dev score). The rule with a, e, i and l in both directions
# lowered dev h@1 (0.800 -> 0.727): "firma" -> "firme" and "pasaport" family words add noise.
ALTERNATION = True
ENDINGS = {"l": "i", "e": "i"}


def form_variants(st: str) -> list:
    if not ALTERNATION or len(st) != 5 or st[-1] not in ENDINGS or st.isdigit():
        return []
    return [st[:-1] + c for c in ENDINGS[st[-1]]]


def query_groups(query: str, how: str, synonyms: bool = True) -> list:
    """List of groups, one for each query word. A group is a list of alternatives; an alternative is a tuple of stems (all needed)."""
    toks = [t for t in fold(query).split() if not (t in STOP_FOLDED or (len(t) < 2 and not t.isdigit()))]
    stems = [stem(t, how) for t in toks]
    groups, seen = [], set()
    for i, st in enumerate(stems):
        if st in seen:
            continue
        seen.add(st)
        alts = [(st,)] + [(v,) for v in form_variants(st)] if how == "prefix5" else [(st,)]
        if synonyms:
            for key, syns in SYNONYMS.items():
                kst = [stem(w, how) for w in key.split()]
                if stems[i:i + len(kst)] == kst:
                    alts += [tuple(stem(w, how) for w in a.split()) for a in syns]
        groups.append(alts)
    return groups


def match_expr(groups) -> str:
    def alt(a):
        return " AND ".join(f'"{t}"*' for t in a)

    parts = []
    for alts in groups:
        parts.append(alt(alts[0]) if len(alts) == 1 else "(" + " OR ".join(f"({alt(a)})" if len(a) > 1 else alt(a) for a in alts) + ")")
    return " OR ".join(parts)


def open_db(path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(path or DB_PATH).resolve()}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


# --- near-duplicates: the same name for many counties or cities ---
PLACES = set(fold("""alba arad arges bacau bihor bistrita nasaud botosani brasov braila buzau caras severin calarasi cluj constanta covasna
dambovita dolj galati giurgiu gorj harghita hunedoara ialomita iasi ilfov maramures mehedinti mures neamt olt prahova satu mare salaj sibiu
suceava teleorman timis tulcea vaslui valcea vrancea bucuresti sector sectorul municipiul judetul orasul""").split())


def group_key(name: str) -> str:
    return " ".join(w for w in fold(name).split() if w not in PLACES and not any(c.isdigit() for c in w))


# --- phrase and proximity boost ---
PHRASE_BONUS = 2.0      # subtracted from the bm25 score for each pair of neighbour query words that are close in the name
PHRASE_GAP = 2          # at most 2 other words between the two words, as FTS5 NEAR(a b, 2)


NAME_BONUS = 2.0        # subtracted for each query word that starts a word of the name
HEAD_BONUS = 0.0        # extra, when that word is one of the first HEAD_WORDS words of the name
HEAD_WORDS = 3


def name_bonus(groups, name: str) -> float:
    words = fold(name).split()
    total = 0.0
    for alts in groups:
        hit = [p for p, w in enumerate(words) if any(w.startswith(t) for a in alts for t in a)]
        if hit:
            total += NAME_BONUS + (HEAD_BONUS if hit[0] < HEAD_WORDS else 0.0)
    return total


# --- variant words: an extension, a duplicate or a change of a document is rarely what a citizen asks for ---
# Name stem -> query word starts that allow it: the word itself, and the plain word for the same act ("schimb" asks for a "modificare",
# "am pierdut" for a "duplicat", "a expirat" for a "prelungire" or a "reînnoire"). Words of the list: prelungire, duplicat, modificare, reînnoire, transfer, anulare, radiere.
VARIANTS = {
    "prelung": ("prelung", "expir"),
    "duplicat": ("duplic", "pierd", "furat"),
    "modific": ("modific", "schimb"),
    "reinnoi": ("reinnoi", "expir", "innoi"),
    "transfer": ("transfer",),
    "anula": ("anul",),
    "radie": ("radie", "radi"),
}
VARIANT_PENALTY = 3.0   # added to the score (worse) of a result whose name has a variant word that the query does not ask for


def variant_penalty(query: str, name: str) -> float:
    if not VARIANT_PENALTY:
        return 0.0
    qw, nw = fold(query).split(), fold(name).split()
    return VARIANT_PENALTY if any(any(w.startswith(v) for w in nw) and not any(q.startswith(allow) for q in qw for allow in ok)
                                  for v, ok in VARIANTS.items()) else 0.0


COL_BONUS = 0.5         # subtracted for each (query word, column) pair, columns: categories, description, institution, result
BONUS_COLS = ("categories", "short_description", "institution_name", "result")


def column_bonus(groups, row) -> float:
    total = 0.0
    for col in BONUS_COLS:
        words = fold(row.get(col)).split()
        total += sum(1 for alts in groups if any(any(w.startswith(t) for w in words) for a in alts for t in a))
    return COL_BONUS * total


def phrase_pairs(groups, name: str) -> int:
    pos = [[] for _ in groups]
    for p, w in enumerate(fold(name).split()):
        for g, alts in enumerate(groups):
            if any(w.startswith(t) for a in alts for t in a):
                pos[g].append(p)
    return sum(1 for g in range(len(groups) - 1)
               if any(p != q and abs(p - q) - 1 <= PHRASE_GAP for p in pos[g] for q in pos[g + 1]))


# --- confidence ---
SCOPE_NOTE = ("CNSP lists services of the central administration. Local services (building permit, local taxes, most civil-status papers) "
              "are at the city hall. / CNSP listează serviciile administrației centrale; serviciile locale (autorizație de construire, "
              "taxe locale, majoritatea actelor de stare civilă) se obțin de la primărie.")


def word_hit(w: str, t: str) -> bool:
    """A stem of 5 letters or more is a prefix of the word. A shorter stem (casa) needs the word itself or at most 2 more letters (not casatorie)."""
    return w.startswith(t) and (len(t) >= 5 or len(w) <= len(t) + 2)


def covered(groups, text: str) -> int:
    words = fold(text).split()
    return sum(1 for alts in groups if any(all(any(word_hit(w, t) for w in words) for t in a) for a in alts))


CONFIDENCE_MIN_TERMS = 2
CONFIDENCE_MIN_GAP = 1.0
CONFIDENCE_NAME_MIN = 1       # the name holds at least min(CONFIDENCE_NAME_MIN, N) query words
CONFIDENCE_NEEDS_NAME = True   # rule 2; the evaluation switches it off to show the old rule


def confidence(groups, row, gap=None) -> str:
    """`high` only when the result answers the question; else `low`. All three must be true:
    1. the result holds at least min(2, N) of the N significant query words (name, description, institution, domain, result);
    2. the name of the result holds at least one query word;
    3. N is 1 and the result leads: `gap` (score of rank 2 minus score of rank 1) is at least 1.0, or N is 2 or more. `gap` None = unknown, passes.
    Numbers (dev 55 questions + dev_none 13, 2026-12-07; correct at rank 1 kept high / wrong at rank 1 made low / dev_none low):
    old rule (1 only, 5-letter prefix for "casa") 40/44, 2/11, 8/13; with the whole-word match for stems shorter than 5 letters: 40/44, 2/11, 10/13;
    rules 1+2+3: 38/44, 3/11, 10/13. Stricter rules (all words but one in the text, idf-weighted coverage 0.5) keep 24 to 28 of 44: dropped.
    Limit: a wrong first result that holds the words of the question (for example "Servicii de pre-concediere" for "am fost concediat") stays `high`."""
    if not groups:
        return "low"
    text = " ".join(str(row.get(k) or "") for k in ("name", "short_description", "institution_name", "domain", "result"))
    if covered(groups, text) < min(CONFIDENCE_MIN_TERMS, len(groups)) or (CONFIDENCE_NEEDS_NAME and covered(groups, row.get("name") or "") < min(CONFIDENCE_NAME_MIN, len(groups))):
        return "low"
    if len(groups) == 1 and gap is not None and gap < CONFIDENCE_MIN_GAP:
        return "low"
    return "high"


# --- payment questions ---
# The row of data/platforms.csv for ghiseul.ro (a test checks that it stays equal). The deploy package has no platforms.csv, so the server cannot read it.
PAYMENT_PLATFORM = {"host": "ghiseul.ro", "url": "https://ghiseul.ro/", "name": "Ghiseul.ro", "status": "blocked",
                    "role": "ADR national payment portal for taxes and fees"}
PAY_WORDS = ("platesc", "plati", "plata", "platit", "achit")   # plătesc, a plăti, plata, plătit, achit
TAX_WORDS = ("tax", "impoz", "amend")                            # taxa, impozit, amendă


def payment_intent(query: str, online: bool = True) -> bool:
    """True when the question asks how to pay: a tax word (taxa, impozit, amendă) and a pay word, or (online=True) the word "online"."""
    words = fold(query).split()
    return any(w.startswith(TAX_WORDS) for w in words) and any(w.startswith(PAY_WORDS) or (online and w == "online") for w in words)


POOL = 300


def find_services(query, institution_id=None, digitisation_level=None, domain=None, limit=10, *,
                  conn=None, stemmer=None, weights=None, boost=True, group=True, synonyms=True):
    """Return a list of dicts (rank order). Placeholder institutions never appear.

    boost: phrase/proximity bonus. group: one result for each near-equal name (`variants`, `variant_ids`). synonyms: query-time OR.
    Each row has `confidence`; the answer confidence is the one of the first row."""
    conn = conn or open_db()
    groups = query_groups(query, stemmer or DEFAULT_STEMMER, synonyms)
    if not groups:
        return []
    match = match_expr(groups)
    w = WEIGHT_SETS[weights or DEFAULT_WEIGHTS] if not isinstance(weights, (tuple, list)) else weights
    sql = f"""SELECT s.id, s.name, s.slug, s.institution_id, s.institution_name, s.digitisation_level, s.domain, s.url,
                     s.detail_available, s.short_description, s.result, services_fts.categories, bm25(services_fts, {",".join(str(x) for x in w)}) AS score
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
    args.append(max(int(limit), POOL) if (boost or group) else int(limit))
    rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    if boost:
        for d in rows:
            d["score"] += variant_penalty(query, d["name"]) - (PHRASE_BONUS * phrase_pairs(groups, d["name"]) + name_bonus(groups, d["name"]) + column_bonus(groups, d))
        rows.sort(key=lambda d: (d["score"], d["id"]))
    if group:
        by_key, out = {}, []
        for d in rows:
            k = group_key(d["name"])
            if k in by_key:
                by_key[k]["variant_ids"].append(d["id"])
            else:
                d["variant_ids"] = [d["id"]]
                by_key[k] = d
                out.append(d)
        for d in out:
            d["variants"] = len(d["variant_ids"])
            d["variant_ids"] = d["variant_ids"][:10]
        rows = out
    rows = rows[:int(limit) + 1]   # one more row: the confidence needs the score gap to the next row
    for i, d in enumerate(rows):
        d["confidence"] = confidence(groups, d, rows[i + 1]["score"] - d["score"] if i + 1 < len(rows) else None)
        d.pop("result", None)
        d.pop("categories", None)
        desc = d.pop("short_description") or ""
        d["snippet"] = desc[:200] + ("…" if len(desc) > 200 else "")
        d["detail_available"] = bool(d["detail_available"])
    return rows[:int(limit)]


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
