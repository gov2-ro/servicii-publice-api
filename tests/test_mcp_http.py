"""Tests of the HTTP mode of the MCP server, in process (no network, no port). Run: uv run python -m unittest discover -s tests"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_db  # noqa: E402
import mcp_server  # noqa: E402

HOST = "api-servicii.gov2.ro"
HEADERS = {"Host": HOST, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def rpc(method, params=None, id=1):
    return {"jsonrpc": "2.0", "id": id, "method": method, **({"params": params} if params is not None else {})}


class TestHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from starlette.testclient import TestClient

        cls.tmp = tempfile.TemporaryDirectory()
        db = Path(cls.tmp.name) / "t.sqlite"
        build_db.build(db)
        cls.settings = mcp_server.ServerSettings.from_env({
            "SERVICII_ALLOWED_HOSTS": HOST, "SERVICII_LOG_CALLS": "true", "SERVICII_LOG_DIR": cls.tmp.name,
            "SERVICII_MAX_BODY_BYTES": "4096", "SERVICII_RATE_CLIENT_PER_MIN": "5"}, http=True)
        cls.service = mcp_server.Service(db, cls.settings)
        cls.client = TestClient(mcp_server.build_http_app(cls.service), base_url=f"http://{HOST}")
        cls.client.__enter__()  # runs the lifespan of the SDK app

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.service.conn.close()
        cls.tmp.cleanup()

    def post(self, body, headers=None):
        return self.client.post("/mcp", content=json.dumps(body), headers=headers or HEADERS)

    def test_get_gives_405(self):
        self.assertEqual(self.client.get("/mcp", headers={"Host": HOST}).status_code, 405)

    def test_wrong_host_gives_421(self):
        self.assertEqual(self.client.get("/mcp", headers={"Host": "other.example"}).status_code, 421)

    def test_origin_not_allowed_gives_403(self):
        self.assertEqual(self.post(rpc("tools/list"), {**HEADERS, "Origin": "https://evil.example"}).status_code, 403)

    def test_other_path_gives_404(self):
        self.assertEqual(self.client.post("/other", content="{}", headers=HEADERS).status_code, 404)

    def test_body_limit_gives_413(self):
        r = self.client.post("/mcp", content=b"x" * 5000, headers=HEADERS)
        self.assertEqual(r.status_code, 413)

    def test_tools_list_has_5_tools(self):
        tools = self.post(rpc("tools/list")).json()["result"]["tools"]
        self.assertEqual(len(tools), 5)

    def test_instructions_name_source_date_and_log(self):
        r = self.post(rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}))
        text = r.json()["result"]["instructions"]
        self.assertIn("Autoritatea pentru Digitalizarea României", text)
        self.assertIn(self.service.meta["run_date"], text)
        self.assertIn("no client address", text)
        self.assertIn("primărie", text)

    def test_find_services_and_call_log_without_address(self):
        r = self.post(rpc("tools/call", {"name": "find_services", "arguments": {"query": "carte de identitate"}}))
        env = r.json()["result"]["structuredContent"]
        self.assertEqual(env["status"], "ok")
        top3 = [x["id"] for x in env["data"]["results"][:3]]
        self.assertTrue({281, 282} & set(top3), top3)
        lines = (Path(self.tmp.name) / mcp_server.CALL_LOG_NAME).read_text(encoding="utf-8").splitlines()
        entry = json.loads(lines[-1])
        self.assertEqual(entry["tool"], "find_services")
        self.assertEqual(entry["arguments"], {"query": "carte de identitate"})
        self.assertIn("confidence", entry)
        self.assertIsNotNone(entry["count"])
        self.assertFalse(re.search(r"\d+\.\d+\.\d+\.\d+|testclient|client", "\n".join(lines)))

    def test_rate_limit_per_client(self):
        limiter = mcp_server.RateLimiter(100, 3, clock=lambda: 0.0)
        k = limiter.key("a")
        self.assertEqual([limiter.allow(k) for _ in range(4)], [True, True, True, False])
        self.assertTrue(limiter.allow(limiter.key("b")))


class TestSettings(unittest.TestCase):
    def test_http_needs_allowed_hosts(self):
        with self.assertRaises(mcp_server.SettingsError):
            mcp_server.ServerSettings.from_env({}, http=True)

    def test_zero_is_not_unlimited(self):
        with self.assertRaises(mcp_server.SettingsError):
            mcp_server.ServerSettings.from_env({"SERVICII_ALLOWED_HOSTS": "a", "SERVICII_RATE_GLOBAL_PER_MIN": "0"}, http=True)

    def test_wildcard_refused_and_log_needs_dir(self):
        with self.assertRaises(mcp_server.SettingsError):
            mcp_server.ServerSettings.from_env({"SERVICII_ALLOWED_HOSTS": "*.gov2.ro"}, http=True)
        with self.assertRaises(mcp_server.SettingsError):
            mcp_server.ServerSettings.from_env({"SERVICII_ALLOWED_HOSTS": "a", "SERVICII_LOG_CALLS": "true"}, http=True)


if __name__ == "__main__":
    unittest.main()
