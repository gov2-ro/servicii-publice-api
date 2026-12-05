#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp==2.3.0"]
# ///
"""Small stdio client: start the server, list the tools, ask 3 example questions."""
import json
import sys
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = str(Path(__file__).resolve().parent / "mcp_server.py")
CALLS = [("find_services", {"query": "cum îmi fac pașaport", "limit": 3}),
         ("find_services", {"query": "autorizație de mediu pentru o fermă", "limit": 3}),
         ("find_services", {"query": "carte de identitate", "limit": 3}),
         ("find_services", {"query": "autorizatie de construire", "limit": 3}),
         ("find_services", {"query": "declaratie de avere", "limit": 3}),
         ("find_institutions", {"query": "agentia nationala fiscala", "limit": 3}),
         ("get_service", {"id": 8}),
         ("get_institution", {"id": 2781}),
         ("list_facets", {})]


async def main():
    params = StdioServerParameters(command=sys.executable, args=[SERVER])
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("tools:", [t.name for t in tools.tools], [t.annotations.read_only_hint for t in tools.tools])
            for name, args in CALLS:
                res = await session.call_tool(name, args)
                env = res.structured_content or json.loads(res.content[0].text)
                print(f"\n{name} {args} -> {env['status']}")
                data = env.get("data", env)
                if "confidence" in data:
                    print("   confidence:", data["confidence"], "| scope_note:", "scope_note" in data)
                for r in data.get("results", []):
                    print("  ", r["id"], r["name"][:80], "|", r.get("institution_name") or r.get("parent_name"),
                          f"(+{r['variants'] - 1} variants)" if r.get("variants", 1) > 1 else "")
                if "results" not in data:
                    print(json.dumps(data, ensure_ascii=False)[:300])

anyio.run(main)
