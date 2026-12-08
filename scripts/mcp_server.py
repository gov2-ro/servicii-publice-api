#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp==2.3.0"]
# ///
"""MCP server: find a public service of the CNSP catalogue, or a local procedure of the ROePAS catalogue, from a question in Romanian. Read-only, no network.

  uv run scripts/mcp_server.py [--db data/cnsp.sqlite]            # stdio (default)
  uv run scripts/mcp_server.py --http 127.0.0.1:8772              # Streamable HTTP at /mcp; SERVICII_ALLOWED_HOSTS is required

The database path comes from `--db`, else from the variable `CNSP_DB`, else `data/cnsp.sqlite`.
HTTP settings (all from the environment, checked at start; an invalid value stops the start, zero never means "no limit"):
  SERVICII_ALLOWED_HOSTS (required, exact Host values), SERVICII_ALLOWED_ORIGINS, SERVICII_MAX_BODY_BYTES (65536),
  SERVICII_RATE_GLOBAL_PER_MIN (600), SERVICII_RATE_CLIENT_PER_MIN (60), SERVICII_LOG_CALLS (false), SERVICII_LOG_DIR, SERVICII_LOG_MAX_BYTES (64 MiB).

Pattern of Baby INA (low-level `mcp.server.Server`, handlers `(ctx, params)`, JSON envelope as text and as `structured_content`).
"""
import argparse
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search  # noqa: E402
import search_roepas  # noqa: E402

SERVER_NAME = "cnsp-services"
SERVER_VERSION = "1.3.3"
LOG = logging.getLogger("servicii")
MCP_PATH = "/mcp"
CALL_LOG_NAME = "servicii-calls.jsonl"
STDIO_CLIENT = "stdio"
SOURCE = "Catalogul Național al Serviciilor Publice (serviciipublice.gov.ro), ADR"
ROEPAS_SOURCE = search_roepas.SOURCE
ROEPAS_TOOLS = ("find_local_services", "get_procedure")
MAX_FIELD_CHARS = 2000
MAX_LIST_ITEMS = 100
NOTE = ("Datele sunt orientative; verificați pe site-ul oficial. / The data is for orientation only; check the official site.")
MAX_QUERY = 300
URL_WARNING = "This URL shows another service with the same name. Do not read that page as the details of this service."
MAX_INSTITUTION_SERVICES = 200

INSTRUCTIONS = (
    "RO: Caută servicii publice în catalogul CNSP. Rescrie întrebarea utilizatorului ca cuvinte-cheie în română (fără cuvinte de legătură). "
    "Verifică `detail_available`: dacă este false, serviciul are doar câmpurile din listă. Trimite utilizatorul la `url` oficial al serviciului.\n"
    "EN: Search public services in the CNSP catalogue. Rewrite the user's question as Romanian key words. "
    "Check `detail_available`: when false, the service has list fields only. Send the user to the official `url` of the service.\n"
    "RO: Verifică `confidence`. Dacă este `low`, răspunsul poate fi greșit; citește `scope_note` și spune utilizatorului. "
    "Un rezultat cu `variants` > 1 reprezintă mai multe servicii cu același nume (de exemplu, câte unul pe județ); ids în `variant_ids`.\n"
    "EN: Check `confidence`. When it is `low`, the answer can be wrong; read `scope_note` and tell the user. "
    "A result with `variants` > 1 stands for several services with the same name (for example one for each county); their ids are in `variant_ids`.\n"
    + search.SCOPE_NOTE + "\n"
    "RO: Pentru servicii locale (primărie, consiliu județean, instituții județene) folosește `find_local_services` (catalogul ROePAS), cu `county` sau `city` "
    "sau cu numele locului în întrebare; apoi `get_procedure` pentru documente, formulare, termene și taxe. Fiecare rezultat are `source`. "
    "ROePAS și CNSP sunt două cataloage separate; `cnsp_id` leagă o procedură de serviciul CNSP cu același nume.\n"
    "EN: For local services (city hall, county bodies) use `find_local_services` (the ROePAS catalogue), with `county` or `city`, "
    "or with a place name in the question; then `get_procedure` for documents, forms, time limits and fees. Each result has `source`. "
    "ROePAS and CNSP are two separate catalogues; `cnsp_id` links a procedure to the CNSP service with the same name."
)
_P = search.PAYMENT_PLATFORM
# No crawler status here (Opus review, 2026-12-07): "blocked" in our register means a bot check, and a client could read it as "the site is down".
PAYMENT_NOTE = (f"To pay a tax or a fee online, use the national payment platform {_P['host']} ({_P['url']}). Not every institution is enrolled; "
                f"check on the site, or ask the institution for its payment channels. This server lists no other payment channel. / "
                f"Pentru plata online a unei taxe sau a unui impozit folosiți platforma națională {_P['host']} ({_P['url']}). Nu toate instituțiile sunt înrolate; "
                f"verificați pe site sau întrebați instituția ce modalități de plată are. Acest server nu listează alt canal de plată.")
PLACE_MISSING_NOTE = ("The question has no place, and the results come from different places. Give a city (`city`) or a county (`county`) to get the procedure of your place. / "
                      "Întrebarea nu are un loc, iar rezultatele vin din localități diferite. Dați un oraș (`city`) sau un județ (`county`) ca să primiți procedura locului dvs.")
LOCAL_NOTE = ("For local services (city hall, county bodies) use the tool find_local_services (ROePAS catalogue). / "
              "Pentru servicii locale (primărie, instituții județene) folosiți instrumentul find_local_services (catalogul ROePAS).")

CALL_LOG_NOTICE = ("This server records each tool call (the arguments and the count of results) to improve the search. "
                   "It records no client address. Do not send personal or confidential information.")


def build_instructions(run_date, log_calls=False, roepas_date=None):
    """The base text, the source with the data date, and, when the call log is on, one sentence about it."""
    text = (INSTRUCTIONS + f"\nSources: {SOURCE}; {ROEPAS_SOURCE}. Autoritatea pentru Digitalizarea României. "
            f"Data dates: CNSP {run_date or 'unknown'}; ROePAS {roepas_date or 'unknown'}.")
    return text + "\n" + CALL_LOG_NOTICE if log_calls else text


ANNOTATIONS = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}


def _obj(props, required=()):
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOL_SPECS = (
    {"name": "find_services", "title": "Find public services",
     "description": "Find public services by key words in Romanian. Optional filters: institution_id, digitisation_level, domain.",
     "inputSchema": _obj({
         "query": {"type": "string", "minLength": 1, "maxLength": MAX_QUERY, "description": "Key words in Romanian."},
         "institution_id": {"type": "integer"},
         "digitisation_level": {"type": "string", "description": "A value from list_facets, for example 'Complet online'."},
         "domain": {"type": "string", "maxLength": 100, "description": "Part of a domain name from list_facets."},
         "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 10}}, ["query"])},
    {"name": "get_service", "title": "Get one service",
     "description": "The full record of one service, with its institution and the parent chain. Give `id` or `slug`.",
     "inputSchema": _obj({"id": {"type": "integer"}, "slug": {"type": "string", "maxLength": 300}})},
    {"name": "find_institutions", "title": "Find institutions",
     "description": "Find institutions by words of their name.",
     "inputSchema": _obj({"query": {"type": "string", "minLength": 1, "maxLength": MAX_QUERY},
                          "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 10}}, ["query"])},
    {"name": "get_institution", "title": "Get one institution",
     "description": f"One institution: record, parent chain, children and its services (at most {MAX_INSTITUTION_SERVICES}).",
     "inputSchema": _obj({"id": {"type": "integer"}}, ["id"])},
    {"name": "find_local_services", "title": "Find local services (ROePAS)",
     "description": ("Find local public procedures (city hall, county bodies) in the ROePAS catalogue, by key words in Romanian. "
                     "Optional place filter: `county` or `city`; a place name in the query also works. A result with `variants` > 1 is the same procedure in several places (`places` counts them). Not the CNSP catalogue (use find_services for that)."),
     "inputSchema": _obj({
         "query": {"type": "string", "minLength": 1, "maxLength": MAX_QUERY, "description": "Key words in Romanian, with a place name if you know it."},
         "county": {"type": "string", "maxLength": 100, "description": "County, for example 'Constanța'. Bucharest is the county 'București'."},
         "city": {"type": "string", "maxLength": 100, "description": "City, for example 'Lugoj' or 'Sector 3'. Used when `county` is empty."},
         "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 10}}, ["query"])},
    {"name": "get_procedure", "title": "Get one local procedure (ROePAS)",
     "description": "The full record of one ROePAS procedure (from find_local_services): documents, forms, issued documents, time limits, fees, legal acts, contact.",
     "inputSchema": _obj({"id": {"type": "integer"}}, ["id"])},
    {"name": "list_facets", "title": "List facets",
     "description": "The digitisation levels and the domains, with the number of services.",
     "inputSchema": _obj({})},
)


# --- HTTP settings, rate limit and call log ---

class SettingsError(ValueError):
    """An environment variable has an invalid value. The start stops."""


@dataclass(frozen=True)
class ServerSettings:
    allowed_hosts: tuple = ()
    allowed_origins: tuple = ()
    max_body_bytes: int = 65536
    rate_global_per_min: int = 600
    rate_client_per_min: int = 60
    log_calls: bool = False
    log_dir: Path | None = None
    log_max_bytes: int = 67108864

    @classmethod
    def from_env(cls, env, http=False):
        def text(name, default=""):
            return (env.get(name) or default).strip()

        def number(name, default):
            raw = text(name)
            if not raw:
                return default
            if not raw.isascii() or not raw.isdigit() or int(raw) < 1:
                raise SettingsError(f"{name} must be a whole number of at least 1. Zero does not mean \"no limit\". The value is {raw!r}.")
            return int(raw)

        def names(name, shape):
            found = []
            for part in text(name).split(","):
                part = part.strip()
                if not part:
                    continue
                if "*" in part or any(c.isspace() for c in part) or not shape(part):
                    raise SettingsError(f"{name} holds exact names, with no wildcard. The value {part!r} is not valid.")
                found.append(part)
            return tuple(dict.fromkeys(found))

        flag = text("SERVICII_LOG_CALLS", "false").lower()
        if flag not in ("true", "false"):
            raise SettingsError(f"SERVICII_LOG_CALLS must be true or false. The value is {flag!r}.")
        settings = cls(
            allowed_hosts=names("SERVICII_ALLOWED_HOSTS", lambda v: "/" not in v and "://" not in v),
            allowed_origins=names("SERVICII_ALLOWED_ORIGINS", lambda v: v.startswith(("http://", "https://")) and v.count("/") == 2),
            max_body_bytes=number("SERVICII_MAX_BODY_BYTES", 65536),
            rate_global_per_min=number("SERVICII_RATE_GLOBAL_PER_MIN", 600),
            rate_client_per_min=number("SERVICII_RATE_CLIENT_PER_MIN", 60),
            log_calls=flag == "true",
            log_dir=Path(text("SERVICII_LOG_DIR")) if text("SERVICII_LOG_DIR") else None,
            log_max_bytes=number("SERVICII_LOG_MAX_BYTES", 67108864))
        if settings.log_calls and settings.log_dir is None:
            raise SettingsError("SERVICII_LOG_CALLS is true, so SERVICII_LOG_DIR is required.")
        if http and not settings.allowed_hosts:
            raise SettingsError("SERVICII_ALLOWED_HOSTS is required for --http. Name each Host value that clients send, for example 127.0.0.1:8772.")
        return settings


class RateLimiter:
    """Tool calls for each minute: one global window and one window for each client key. The key is a salted hash that lives in memory only."""

    WINDOW_S = 60.0
    MAX_KEYS = 10000

    def __init__(self, global_per_min, client_per_min, clock=time.monotonic):
        self.global_limit, self.client_limit, self.clock = global_per_min, client_per_min, clock
        self.salt = secrets.token_bytes(16)
        self._global = deque()
        self._clients = {}
        self._lock = threading.Lock()

    def key(self, raw):
        return hashlib.sha256(self.salt + raw.encode("utf-8")).hexdigest()[:16]

    def allow(self, key):
        """True and count the call, or False and count nothing."""
        now = self.clock()
        with self._lock:
            self._expire(self._global, now)
            window = self._clients.get(key)
            if window is not None:
                self._expire(window, now)
            if len(self._global) >= self.global_limit or (window is not None and len(window) >= self.client_limit):
                return False
            if window is None:
                if len(self._clients) >= self.MAX_KEYS:
                    for k in list(self._clients):
                        self._expire(self._clients[k], now)
                        if not self._clients[k]:
                            del self._clients[k]
                    if len(self._clients) >= self.MAX_KEYS:
                        return False  # more clients than the table holds in one minute: refuse, never grow
                window = self._clients[key] = deque()
            window.append(now)
            self._global.append(now)
            return True

    def _expire(self, window, now):
        while window and now - window[0] >= self.WINDOW_S:
            window.popleft()


class CallLog:
    """One JSON line for each accepted call: time, tool, arguments, result count, confidence. No client address. Moves to `.1` at the size limit."""

    def __init__(self, directory, max_bytes):
        self.path = Path(directory) / CALL_LOG_NAME
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, tool, arguments, envelope, duration_ms):
        data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
        line = json.dumps({"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "tool": tool, "status": envelope.get("status"),
                           "duration_ms": duration_ms, "arguments": arguments, "count": data.get("count"), "confidence": data.get("confidence")},
                          ensure_ascii=False, separators=(",", ":")) + "\n"
        raw = line.encode("utf-8")
        try:
            with self._lock:
                try:
                    current = self.path.stat().st_size
                except FileNotFoundError:
                    current = 0
                if current and current + len(raw) > self.max_bytes:
                    os.replace(self.path, self.path.with_name(self.path.name + ".1"))
                with open(self.path, "ab") as f:
                    f.write(raw)
        except OSError as e:
            LOG.warning("cannot write the call log: %s", e)


class ToolError(ValueError):
    pass


def _cut(v):
    """Cut each text at MAX_FIELD_CHARS and each list at MAX_LIST_ITEMS (answers stay small)."""
    if isinstance(v, str):
        return v if len(v) <= MAX_FIELD_CHARS else v[:MAX_FIELD_CHARS] + "…"
    if isinstance(v, list):
        return [_cut(x) for x in v[:MAX_LIST_ITEMS]]
    if isinstance(v, dict):
        return {k: _cut(x) for k, x in v.items()}
    return v


class Service:
    def __init__(self, db_path, settings=None):
        """`settings` (HTTP mode) turns on the rate limit and, when set, the call log. Stdio mode passes none."""
        self.conn = search.open_db(db_path)
        self.meta = dict(self.conn.execute("SELECT key, value FROM meta").fetchall())
        self.settings = settings
        self.limiter = RateLimiter(settings.rate_global_per_min, settings.rate_client_per_min) if settings else None
        self.log = CallLog(settings.log_dir, settings.log_max_bytes) if settings and settings.log_calls else None

    def instructions(self):
        return build_instructions(self.meta.get("run_date"), self.log is not None, self.meta.get("roepas_run_date"))

    def handle(self, name, args, client=STDIO_CLIENT):
        """The call path of both transports: rate limit, tool call, call log."""
        started = time.perf_counter()
        if self.limiter and not self.limiter.allow(self.limiter.key(client)):
            return {"status": "error", "source": SOURCE, "note": NOTE, "error": "Too many requests. Wait a minute and try again."}
        env = self.call(name, args)
        if self.log:
            known = name if name in {s["name"] for s in TOOL_SPECS} else ""  # an unknown name is client text: never logged
            self.log.record(known, args if known else None, env, int((time.perf_counter() - started) * 1000))
        return env

    def envelope(self, data, name=""):
        if name in ROEPAS_TOOLS:
            return {"status": "ok", "source": ROEPAS_SOURCE, "snapshot_date": self.meta.get("roepas_run_date"), "note": NOTE, "data": data}
        return {"status": "ok", "source": SOURCE, "snapshot_date": self.meta.get("run_date"), "note": NOTE, "data": data}

    def call(self, name, args):
        try:
            fn = getattr(self, f"tool_{name}", None)
            if name not in {s["name"] for s in TOOL_SPECS} or fn is None:
                raise ToolError(f"Unknown tool {name!r}.")
            return self.envelope(fn(**self._check(name, args)), name)
        except ToolError as e:
            return {"status": "error", "source": SOURCE, "note": NOTE, "error": str(e)}
        except sqlite3.Error as e:
            return {"status": "error", "source": SOURCE, "note": NOTE, "error": f"Database error: {e}"}

    @staticmethod
    def _check(name, args):
        spec = next(s for s in TOOL_SPECS if s["name"] == name)["inputSchema"]
        props = spec["properties"]
        for k in args:
            if k not in props:
                raise ToolError(f"Unknown argument {k!r}.")
        for k in spec["required"]:
            if k not in args:
                raise ToolError(f"Missing argument {k!r}.")
        out = {}
        for k, v in args.items():
            p = props[k]
            if p["type"] == "integer":
                if isinstance(v, bool) or not isinstance(v, int):
                    raise ToolError(f"Argument {k!r} must be an integer.")
                if not p.get("minimum", v) <= v <= p.get("maximum", v):
                    raise ToolError(f"Argument {k!r} must be between {p.get('minimum')} and {p.get('maximum')}.")
            elif not isinstance(v, str) or len(v) > p.get("maxLength", 10**6) or len(v) < p.get("minLength", 0):
                raise ToolError(f"Argument {k!r} must be a text of {p.get('minLength', 0)} to {p.get('maxLength')} characters.")
            out[k] = v
        return out

    # --- tools ---
    def tool_find_services(self, query, institution_id=None, digitisation_level=None, domain=None, limit=10):
        rows = search.find_services(query, institution_id, digitisation_level, domain, limit, conn=self.conn)
        keep = ("id", "name", "institution_name", "digitisation_level", "domain", "url", "detail_available", "snippet", "variants", "variant_ids")
        out = []
        for r in rows:
            d = {k: r[k] for k in keep}
            if not d["detail_available"]:
                d["url_warning"] = URL_WARNING
            out.append(d)
        conf = rows[0]["confidence"] if rows else "low"
        res = {"count": len(rows), "confidence": conf, "results": out}
        if search.payment_intent(query):
            res["payment_note"] = PAYMENT_NOTE
        if conf == "low":
            res["scope_note"] = search.SCOPE_NOTE + " " + LOCAL_NOTE
        else:
            res["local_note"] = LOCAL_NOTE
        return res

    def _chain(self, inst_id):
        chain, seen = [], set()
        while inst_id and inst_id not in seen:
            seen.add(inst_id)
            r = self.conn.execute("SELECT id, name, type, parent_id, url FROM institutions WHERE id = ?", (inst_id,)).fetchone()
            if r is None:
                break
            chain.append({"id": r["id"], "name": r["name"], "type": r["type"], "url": r["url"]})
            inst_id = r["parent_id"]
        return chain

    def tool_get_service(self, id=None, slug=None):
        if (id is None) == (slug is None):
            raise ToolError("Give exactly one of `id` or `slug`.")
        r = self.conn.execute("SELECT * FROM services WHERE id = ?" if id is not None else "SELECT * FROM services WHERE slug = ? ORDER BY detail_available DESC, id",
                              (id if id is not None else slug,)).fetchall()
        if not r:
            raise ToolError("No such service.")
        s = dict(r[0])
        for k in ("fee_free", "detail_available"):
            s[k] = None if s[k] is None else bool(s[k])
        sid = s["id"]
        q = lambda sql: [dict(x) for x in self.conn.execute(sql, (sid,))]  # noqa: E731
        s["categories"] = [x["category"] for x in q("SELECT category FROM service_categories WHERE service_id = ? ORDER BY rowid")]
        s["required_documents"] = [x["text"] for x in q("SELECT text FROM service_documents WHERE service_id = ? ORDER BY pos")]
        s["steps"] = [x["text"] for x in q("SELECT text FROM service_steps WHERE service_id = ? ORDER BY pos")]
        s["channels"] = q("SELECT type, recommended, url, address FROM service_channels WHERE service_id = ? ORDER BY pos")
        for c in s["channels"]:
            c["recommended"] = bool(c["recommended"])
        s["institution_chain"] = self._chain(s["institution_id"])
        s["local_note"] = LOCAL_NOTE
        if not s["detail_available"]:
            s["url_warning"] = URL_WARNING
            s["warning"] = ("Only list fields exist for this service. Its URL shows another service with the same name"
                            + (f" (id {s['shared_slug_owner_id']})." if s["shared_slug_owner_id"] else ".") + " Do not use that page as its details.")
        elif len(r) > 1:
            s["note"] = f"{len(r)} services share this slug; this is the one with the page."
        return s

    def tool_find_local_services(self, query, county=None, city=None, limit=10):
        rows, info = search_roepas.find_local_services(query, county or None, city or None, limit, conn=self.conn)
        keep = ("id", "name", "institution_name", "county", "city", "availability", "url", "cnsp_id", "variants", "variant_ids", "places")
        out = []
        for r in rows:
            d = {k: r[k] for k in keep}
            desc = r["description"] or ""
            d["snippet"] = desc[:200] + ("…" if len(desc) > 200 else "")
            d["detail_available"] = bool(r["detail_available"])
            d["source"] = ROEPAS_SOURCE
            out.append(d)
        res = {"count": len(rows), "confidence": info["confidence"], "place_filter": info["place"], "results": out}
        if info["place_dropped"]:
            res["place_note"] = "No procedure matched the place in the question. The place was ignored; results come from all places."
        elif info["place_missing"]:
            res["place_note"] = PLACE_MISSING_NOTE
        if info["payment"]:
            res["payment_note"] = PAYMENT_NOTE
        if info["confidence"] == "low":
            res["scope_note"] = ("The match is weak; the answer can be wrong. Try other key words, or find_services for central-administration services. / "
                                 "Potrivirea este slabă; răspunsul poate fi greșit. Încercați alte cuvinte-cheie sau find_services pentru serviciile administrației centrale.")
        return res

    def tool_get_procedure(self, id):
        r = self.conn.execute("SELECT * FROM roepas_procedures WHERE id = ? AND is_test = 0", (id,)).fetchone()
        if r is None:
            raise ToolError("No such procedure.")
        rec = {k: r[k] for k in ("id", "name", "description", "institution_name", "county", "city", "domain", "category", "availability",
                                 "last_update", "url", "apply_url")}
        rec["detail_available"] = bool(r["detail_available"])
        rec["source"] = ROEPAS_SOURCE
        cn = self.conn.execute("SELECT id, name, url, institution_name FROM services WHERE id = ?", (r["cnsp_id"],)).fetchone() if r["cnsp_id"] else None
        rec["cnsp_id"] = r["cnsp_id"]
        rec["cnsp_service"] = dict(cn) | {"match": r["cnsp_method"]} if cn else None
        if r["detail"]:
            detail = json.loads(r["detail"])
            for d in detail.get("documents", []):
                d.pop("url", None)  # the forms list carries the URLs
            rec.update(_cut(detail))
        else:
            rec["warning"] = "Only list fields exist for this procedure. Open `url` for the details."
        return rec

    def tool_find_institutions(self, query, limit=10):
        rows = search.find_institutions(query, limit, conn=self.conn)
        return {"count": len(rows), "results": [{k: r[k] for k in ("id", "name", "parent_name", "services_count")} for r in rows]}

    def tool_get_institution(self, id):
        r = self.conn.execute("SELECT * FROM institutions WHERE id = ? AND is_placeholder = 0", (id,)).fetchone()
        if r is None:
            raise ToolError("No such institution.")
        rec = {k: r[k] for k in ("id", "name", "type", "parent_id", "parent_name", "services_count", "url")}
        org = self.conn.execute("SELECT org_id, org_name, cif, org_url FROM org_links WHERE cnsp_id = ? AND status IN ('linked', 'linked_no_cif')", (id,)).fetchone()
        rec["org_gov2"] = dict(org) if org else None  # org.gov2.ro record, through the ciulei crosswalk; `linked` and `linked_no_cif` rows (ciulei rule, 2026-12-06)
        children = [dict(x) for x in self.conn.execute(
            "SELECT id, name, services_count FROM institutions WHERE parent_id = ? AND is_placeholder = 0 ORDER BY name, id", (id,))]
        total = self.conn.execute("SELECT count(*) FROM services WHERE institution_id = ?", (id,)).fetchone()[0]
        svcs = [dict(x) for x in self.conn.execute(
            "SELECT id, name, digitisation_level AS level FROM services WHERE institution_id = ? ORDER BY id LIMIT ?",
            (id, MAX_INSTITUTION_SERVICES))]
        return {"institution": rec, "parent_chain": self._chain(r["parent_id"]), "children": children,
                "services": svcs, "services_total": total, "services_truncated": total > len(svcs)}

    def tool_list_facets(self):
        lv = [dict(x) for x in self.conn.execute("SELECT digitisation_level AS name, count(*) AS services FROM services GROUP BY 1 ORDER BY 2 DESC, 1")]
        dm = [dict(x) for x in self.conn.execute("SELECT domain AS name, count(*) AS services FROM services GROUP BY 1 ORDER BY 2 DESC, 1")]
        return {"digitisation_levels": lv, "domains": dm}


def build_mcp_server(service):
    from mcp import types
    from mcp.server import Server

    listed = [types.Tool.model_validate({"name": s["name"], "title": s["title"], "description": s["description"],
                                         "inputSchema": s["inputSchema"], "annotations": {"title": s["title"], **ANNOTATIONS}})
              for s in TOOL_SPECS]

    async def on_list_tools(ctx, params):
        return types.ListToolsResult(tools=listed)

    async def on_call_tool(ctx, params):
        request = getattr(ctx, "request", None)
        client = getattr(getattr(request, "client", None), "host", None) or STDIO_CLIENT
        env = service.handle(params.name, params.arguments or {}, client)
        return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(env, ensure_ascii=False, separators=(",", ":")))],
                                    structured_content=env, is_error=env["status"] == "error")

    return Server(SERVER_NAME, version=SERVER_VERSION, title="Servicii publice (CNSP și ROePAS)", instructions=service.instructions(),
                  on_list_tools=on_list_tools, on_call_tool=on_call_tool)


# --- HTTP ---

def check_host_origin(settings, host, origin):
    """None when the Host and the Origin are allowed; else (HTTP status, text). An absent Origin is allowed (a client that is not a browser sends none)."""
    if not host or host not in settings.allowed_hosts:
        return 421, "Invalid Host header"
    if origin and origin not in settings.allowed_origins:
        return 403, "Invalid Origin header"
    return None


def build_http_app(service):
    """The SDK's stateless Streamable HTTP app (JSON responses) behind a gate for the path, the method, the Host, the Origin and the body size."""
    from mcp.server.transport_security import TransportSecuritySettings

    settings = service.settings
    sdk_app = build_mcp_server(service).streamable_http_app(
        streamable_http_path=MCP_PATH, json_response=True, stateless_http=True, max_request_body_size=settings.max_body_bytes,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=list(settings.allowed_hosts),
                                                     allowed_origins=list(settings.allowed_origins)))

    async def respond(send, status, text="", headers=()):
        body = text.encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(body)).encode()), *headers]})
        await send({"type": "http.response.body", "body": body})

    async def gate(scope, receive, send):
        if scope["type"] == "lifespan":
            await sdk_app(scope, receive, send)  # the session manager starts and stops here
            return
        if scope["type"] != "http":
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        refusal = check_host_origin(settings, headers.get("host"), headers.get("origin"))
        if refusal:
            await respond(send, *refusal)
            return
        if scope["path"] != MCP_PATH:
            await respond(send, 404, "Not found")
            return
        origin = headers.get("origin")
        cors = [(b"access-control-allow-origin", origin.encode()), (b"vary", b"Origin")] if origin else []
        if scope["method"] == "OPTIONS":
            asked = headers.get("access-control-request-headers", "")
            extra = [(b"access-control-allow-methods", b"POST, OPTIONS"), (b"access-control-allow-headers", asked.encode("latin-1"))] if origin else []
            await respond(send, 204, "", [(b"allow", b"POST, OPTIONS"), *cors, *extra])
            return
        if scope["method"] != "POST":
            await respond(send, 405, "Method not allowed", [(b"allow", b"POST, OPTIONS")])
            return
        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > settings.max_body_bytes:
            await respond(send, 413, "Request body too large", cors)
            return

        async def send_with_cors(message):
            if message["type"] == "http.response.start" and cors:
                message = {**message, "headers": [*message.get("headers", []), *cors]}
            await send(message)

        await sdk_app(scope, receive, send_with_cors)

    return gate


def serve_http(service, host, port):
    import uvicorn  # installed with `mcp`

    # access_log False: the access log of uvicorn would write the client address. server_header False: no product name.
    uvicorn.Server(uvicorn.Config(build_http_app(service), host=host, port=port, log_level="warning", access_log=False,
                                  server_header=False, date_header=False)).run()


def parse_listen(value):
    host, _, port = value.rpartition(":")
    if not host or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise argparse.ArgumentTypeError("use HOST:PORT, for example 127.0.0.1:8772")
    return host.strip("[]"), int(port)


def main(argv=None, env=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(search.DB_PATH))
    ap.add_argument("--http", metavar="HOST:PORT", type=parse_listen, help="serve stateless Streamable HTTP at /mcp (SERVICII_ALLOWED_HOSTS is required)")
    args = ap.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)  # stdout belongs to the protocol
    try:
        settings = ServerSettings.from_env(os.environ if env is None else env, http=True) if args.http else None
        service = Service(args.db, settings)
    except (SettingsError, OSError, sqlite3.Error) as e:
        print(f"servicii-mcp: {e}", file=sys.stderr)
        return 2 if isinstance(e, SettingsError) else 1
    if args.http:
        serve_http(service, *args.http)
        return 0
    import anyio
    from mcp.server.stdio import stdio_server

    server = build_mcp_server(service)

    async def run():
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())

    anyio.run(run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
