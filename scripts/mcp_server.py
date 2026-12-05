#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp==2.3.0"]
# ///
"""MCP server (stdio): find a public service of the CNSP catalogue from a question in Romanian. Read-only, no network.

  uv run scripts/mcp_server.py [--db data/cnsp.sqlite]

Pattern of Baby INA (low-level `mcp.server.Server`, handlers `(ctx, params)`, JSON envelope as text and as `structured_content`).
"""
import argparse
import json
import logging
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search  # noqa: E402

SERVER_NAME = "cnsp-services"
SERVER_VERSION = "1.1.0"
SOURCE = "Catalogul Național al Serviciilor Publice (serviciipublice.gov.ro), ADR"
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
    + search.SCOPE_NOTE
)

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
    {"name": "list_facets", "title": "List facets",
     "description": "The digitisation levels and the domains, with the number of services.",
     "inputSchema": _obj({})},
)


class ToolError(ValueError):
    pass


class Service:
    def __init__(self, db_path):
        self.conn = search.open_db(db_path)
        self.meta = dict(self.conn.execute("SELECT key, value FROM meta").fetchall())

    def envelope(self, data):
        return {"status": "ok", "source": SOURCE, "snapshot_date": self.meta.get("run_date"), "note": NOTE, "data": data}

    def call(self, name, args):
        try:
            fn = getattr(self, f"tool_{name}", None)
            if name not in {s["name"] for s in TOOL_SPECS} or fn is None:
                raise ToolError(f"Unknown tool {name!r}.")
            return self.envelope(fn(**self._check(name, args)))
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
        if conf == "low":
            res["scope_note"] = search.SCOPE_NOTE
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
        if not s["detail_available"]:
            s["url_warning"] = URL_WARNING
            s["warning"] = ("Only list fields exist for this service. Its URL shows another service with the same name"
                            + (f" (id {s['shared_slug_owner_id']})." if s["shared_slug_owner_id"] else ".") + " Do not use that page as its details.")
        elif len(r) > 1:
            s["note"] = f"{len(r)} services share this slug; this is the one with the page."
        return s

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
        env = service.call(params.name, params.arguments or {})
        return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(env, ensure_ascii=False, separators=(",", ":")))],
                                    structured_content=env, is_error=env["status"] == "error")

    return Server(SERVER_NAME, version=SERVER_VERSION, title="Servicii publice (CNSP)", instructions=INSTRUCTIONS,
                  on_list_tools=on_list_tools, on_call_tool=on_call_tool)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(search.DB_PATH))
    args = ap.parse_args()
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)  # stdout belongs to the protocol
    import anyio
    from mcp.server.stdio import stdio_server

    server = build_mcp_server(Service(args.db))

    async def run():
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())

    anyio.run(run)


if __name__ == "__main__":
    main()
