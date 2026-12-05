"""Offline tests: build, folding, search, tool layer. Run: uv run python -m unittest discover -s tests"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_db  # noqa: E402
import mcp_server  # noqa: E402
import search  # noqa: E402


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "t.sqlite"
        cls.check, cls.counts, cls.src = build_db.build(cls.path)
        cls.conn = search.open_db(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        getattr(cls, "svc", None) and cls.svc.conn.close()
        cls.tmp.cleanup()


class TestBuild(Base):
    def test_counts_match_meta(self):
        self.assertEqual(self.check, "ok")
        self.assertEqual(self.counts["services"], self.src["services"])
        self.assertEqual(self.counts["institutions"], self.src["institutions"])
        self.assertEqual(self.counts["domains"], self.src["domains"])
        self.assertEqual(self.counts["services_fts"], self.src["services"])
        self.assertEqual(self.counts["events"], self.src["life_events"] + self.src["business_events"])

    def test_detail_flag(self):
        n = self.conn.execute("SELECT count(*) FROM services WHERE detail_available = 0").fetchone()[0]
        self.assertEqual(n, 271)

    def test_placeholders(self):
        ids = {r[0] for r in self.conn.execute("SELECT id FROM institutions WHERE is_placeholder = 1")}
        self.assertEqual(ids, {2294, 2312, 2743, 2814})

    def test_read_only(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.conn.execute("DELETE FROM meta")

    def test_diacritics_fold_in_fts(self):
        c = sqlite3.connect(":memory:")
        c.execute('CREATE VIRTUAL TABLE t USING fts5(x, tokenize = "unicode61 remove_diacritics 2")')
        c.execute("INSERT INTO t VALUES ('sasiu tara tinta ansamblu ancora indrept')")
        for word in ("șasiu", "şasiu", "țara", "ţara", "ținta", "ţinta", "ănsamblu", "ânsamblu"):
            n = c.execute("SELECT count(*) FROM t WHERE t MATCH ?", (f'"{word}"',)).fetchone()[0]
            self.assertEqual(n, 1, word)
        n = c.execute("SELECT count(*) FROM t WHERE t MATCH ?", ('"îndrept"',)).fetchone()[0]
        self.assertEqual(n, 1)
        c.close()


class TestFold(unittest.TestCase):
    def test_fold(self):
        self.assertEqual(search.fold("Ștefan Țânțar Îmi ăâ"), "stefan tantar imi aa")

    def test_stop_words_and_stems(self):
        self.assertEqual(search.query_terms("cum îmi fac pașaport", "prefix5"), ["fac", "pasap"])
        self.assertEqual(search.query_terms("Vreau SĂ plătesc o taxă", "exact"), ["platesc", "taxa"])


class TestSearch(Base):
    def top(self, q, n=5, **kw):
        return [r["id"] for r in search.find_services(q, limit=n, conn=self.conn, **kw)]

    def test_known_questions(self):
        self.assertTrue({291, 575} & set(self.top("cum îmi fac pașaport")))
        self.assertIn(310, self.top("certificat de cazier pentru angajare"))
        self.assertIn(2460, self.top("ajutor de incalzire"))
        self.assertIn(2460, self.top("ajutor de incalzre"))  # typo

    def test_filters(self):
        r = search.find_services("autorizatie de mediu", institution_id=2294, conn=self.conn)
        self.assertEqual(r, [])
        r = search.find_services("pasaport", digitisation_level="La ghișeu", limit=25, conn=self.conn)
        self.assertTrue(r and all(x["digitisation_level"] == "La ghișeu" for x in r))

    def test_empty_query(self):
        self.assertEqual(search.find_services("de la si", conn=self.conn), [])

    def test_institutions_hide_placeholders(self):
        self.assertEqual(search.find_institutions("institutie test", conn=self.conn), [])
        self.assertTrue(search.find_institutions("administrare fiscala", conn=self.conn))


class TestTools(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.svc = mcp_server.Service(cls.path)

    def test_envelope(self):
        r = self.svc.call("find_services", {"query": "pasaport", "limit": 3})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["snapshot_date"], self.src and json.loads((ROOT / "data/meta.json").read_text())["run_date"])
        self.assertIn("serviciipublice.gov.ro", r["source"])
        self.assertLessEqual(len(r["data"]["results"]), 3)

    def test_limits_and_errors(self):
        self.assertEqual(self.svc.call("find_services", {"query": "x" * 301})["status"], "error")
        self.assertEqual(self.svc.call("find_services", {"query": "a", "limit": 26})["status"], "error")
        self.assertEqual(self.svc.call("get_service", {})["status"], "error")
        self.assertEqual(self.svc.call("nope", {})["status"], "error")

    def test_detail_unavailable_warns(self):
        r = self.svc.call("get_service", {"id": 8})["data"]
        self.assertFalse(r["detail_available"])
        self.assertIn("url_warning", r)

    def test_get_institution(self):
        r = self.svc.call("get_institution", {"id": 2781})["data"]
        self.assertEqual(r["parent_chain"][0]["id"], 2281)
        self.assertEqual(self.svc.call("get_institution", {"id": 2294})["status"], "error")

    def test_five_tools_read_only(self):
        self.assertEqual(len(mcp_server.TOOL_SPECS), 5)
        self.assertTrue(mcp_server.ANNOTATIONS["readOnlyHint"])
        self.assertTrue(self.svc.call("list_facets", {})["data"]["domains"])


if __name__ == "__main__":
    unittest.main()
