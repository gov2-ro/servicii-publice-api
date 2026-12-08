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
import search_roepas  # noqa: E402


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
        self.assertEqual(n, 270)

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
        self.assertEqual(search.query_terms("cum îmi fac pașaport", "prefix5"), ["pasap"])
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

    def test_phrase_boost_and_synonym_put_id_card_first(self):
        top = self.top("carte de identitate", 2)
        self.assertEqual(set(top), {281, 282})
        self.assertFalse({1289, 1291, 1293} & set(top))  # boat documents; they name the same words and may follow at rank 3

    def test_synonym_adds_alternative(self):
        self.assertIn(259, self.top("vreau să înmatriculez o mașină second hand"))
        with_syn = self.top("vreau să înmatriculez o mașină second hand")
        without = self.top("vreau să înmatriculez o mașină second hand", synonyms=False)
        self.assertLess(with_syn.index(259), without.index(259) if 259 in without else 99)
        self.assertIn(259, self.top("înmatriculare autoturism second hand"))  # "hand" is a stop word, not a prefix of handicap
        self.assertLessEqual(len(search.SYNONYMS), 40)

    def test_group_key_and_grouping(self):
        self.assertEqual(search.group_key("Autorizatie integrata de mediu Suceava 5"), search.group_key("Autorizatie integrata de mediu - Cluj"))
        rows = search.find_services("autorizatie de mediu", limit=10, conn=self.conn)
        keys = [search.group_key(r["name"]) for r in rows]
        self.assertEqual(len(keys), len(set(keys)))  # one result for each group
        multi = [r for r in rows if r["variants"] > 1]
        self.assertTrue(multi)
        for r in rows:
            self.assertEqual(r["variant_ids"][0], r["id"])
            self.assertLessEqual(len(r["variant_ids"]), 10)
            self.assertLessEqual(len(r["variant_ids"]), r["variants"])
        flat = search.find_services("autorizatie de mediu", limit=10, conn=self.conn, group=False)
        self.assertNotIn("variants", flat[0])

    def test_confidence(self):
        self.assertEqual(search.find_services("cum obtin cetatenia romana", conn=self.conn)[0]["confidence"], "high")
        self.assertEqual(search.find_services("declaratie de avere", conn=self.conn)[0]["confidence"], "low")  # not in CNSP
        self.assertEqual(search.find_services("impozit pe clădire și teren", conn=self.conn)[0]["confidence"], "low")  # local service
        groups = search.query_groups("declaratie de avere", "prefix5")
        self.assertEqual(search.confidence(groups, {"name": "Declaratie fiscala"}), "low")
        self.assertEqual(search.confidence(groups, {"name": "Declaratie de avere"}), "high")
        self.assertEqual(search.confidence([], {"name": "x"}), "low")

    def test_confidence_rules(self):
        groups = search.query_groups("pasaport", "prefix5")
        row = {"name": "Eliberare pasaport"}
        self.assertEqual(search.confidence(groups, row, gap=0.1), "low")   # one word, no clear lead
        self.assertEqual(search.confidence(groups, row, gap=5), "high")
        self.assertEqual(search.confidence(groups, {"name": "Taxa", "short_description": "pasaport"}), "low")  # word not in the name
        self.assertEqual(search.find_services("pasaport", conn=self.conn)[0]["confidence"], "low")  # 288 and 291 are close
        self.assertEqual(search.find_services("programare la dentist", conn=self.conn)[0]["confidence"], "low")

    def test_word_forms(self):
        self.assertEqual(search.query_groups("copil", "prefix5")[0], [("copil",), ("copii",)])
        self.assertEqual(search.query_groups("carte", "prefix5")[0], [("carte",), ("carti",)])
        self.assertIn(2498, self.top("alocatie copii"))
        self.assertTrue(search.word_hit("casa", "casa") and not search.word_hit("casatorie", "casa"))

    def test_passport_question_finds_service_291(self):
        self.assertIn(291, self.top("cum îmi fac pașaport", 3))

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

    def test_confidence_and_scope_note(self):
        low = self.svc.call("find_services", {"query": "declaratie de avere"})["data"]
        self.assertEqual(low["confidence"], "low")
        self.assertIn("primărie", low["scope_note"])
        high = self.svc.call("find_services", {"query": "carte de identitate"})["data"]
        self.assertEqual(high["confidence"], "high")
        self.assertNotIn("scope_note", high)
        self.assertIn("find_local_services", low["scope_note"])
        self.assertIn("find_local_services", high["local_note"])
        self.assertIn("variants", high["results"][0])
        self.assertIn("primărie", mcp_server.INSTRUCTIONS)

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

    def test_seven_tools_read_only(self):
        self.assertEqual(len(mcp_server.TOOL_SPECS), 7)
        self.assertTrue(mcp_server.ANNOTATIONS["readOnlyHint"])
        self.assertTrue(self.svc.call("list_facets", {})["data"]["domains"])


class TestRoepas(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.svc = mcp_server.Service(cls.path)

    def test_places_of_a_group(self):
        d = self.svc.call("find_local_services", {"query": "certificat de urbanism", "limit": 5})["data"]
        for r in d["results"]:
            self.assertGreaterEqual(r["places"], 1)
            self.assertLessEqual(r["places"], r["variants"])
        self.assertTrue(any(r["variants"] > 1 for r in d["results"]))

    def test_tables_and_test_rows(self):
        n = self.conn.execute("SELECT count(*) FROM roepas_procedures").fetchone()[0]
        self.assertEqual(n, 6079)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM roepas_fts").fetchone()[0], n)
        self.assertEqual(self.conn.execute("SELECT is_test FROM roepas_procedures WHERE id = 13829369").fetchone()[0], 1)
        rows, _ = search_roepas.find_local_services("Test OOTS diploma absolvire", conn=self.conn)
        self.assertNotIn(13829369, [r["id"] for r in rows])

    def test_find_local_services_source_and_place_in_query(self):
        r = self.svc.call("find_local_services", {"query": "autorizație taxi Constanța", "limit": 5})
        self.assertEqual(r["status"], "ok")
        self.assertIn("roepas.ro", r["source"])
        d = r["data"]
        self.assertEqual(d["place_filter"]["city_or_county"], "constanta")
        self.assertTrue(d["results"])
        for x in d["results"]:
            self.assertEqual(x["county"], "Constanta")
            self.assertIn("ROePAS", x["source"])
            self.assertTrue(x["url"].startswith("https://roepas.ro/"))

    def test_place_filter_arguments(self):
        r = self.svc.call("find_local_services", {"query": "certificat de atestare fiscală", "city": "Lugoj"})["data"]
        self.assertEqual({x["city"] for x in r["results"]}, {"Lugoj"})
        r = self.svc.call("find_local_services", {"query": "certificat de urbanism", "county": "Arad"})["data"]
        self.assertTrue(r["results"])
        self.assertEqual({x["county"] for x in r["results"]}, {"Arad"})
        self.assertEqual(self.svc.call("find_local_services", {"query": "certificat de urbanism", "county": "Nicăieri"})["data"]["count"], 0)

    def test_place_not_unique_or_no_hit_is_not_a_filter(self):
        rows, info = search_roepas.find_local_services("certificat de urbanism Arad Cluj", conn=self.conn)
        self.assertIsNone(info["place"])
        self.assertTrue(rows)
        rows, info = search_roepas.find_local_services("cetățean român certificat de urbanism", conn=self.conn)
        self.assertIsNone(info["place"])  # "român" is not the city Roman

    def test_grouping_and_confidence(self):
        r = self.svc.call("find_local_services", {"query": "indemnizație creștere copil"})["data"]
        self.assertEqual(r["confidence"], "high")
        self.assertTrue(any(x["variants"] > 1 for x in r["results"]))
        keys = [search_roepas.strip_place({"name": x["name"], "institution_name": x["institution_name"], "city": x["city"], "county": x["county"]})
                for x in r["results"]]
        self.assertEqual(len(keys), len(set(keys)))

    def test_variant_penalty(self):
        # the issue of the urbanism certificate beats its extension; an explicit "prelungire" still finds the extension
        rows, _ = search_roepas.find_local_services("certificat de urbanism Sector 3", conn=self.conn)
        self.assertIn(11294022, rows[0]["variant_ids"])
        rows, _ = search_roepas.find_local_services("prelungire certificat de urbanism Sector 3", conn=self.conn)
        self.assertIn(11356205, rows[0]["variant_ids"])
        self.assertGreater(search.variant_penalty("certificat de urbanism", "Prelungire certificat de urbanism"), 0)
        self.assertEqual(search.variant_penalty("prelungire certificat", "Prelungirea certificatului"), 0)
        self.assertEqual(search.variant_penalty("schimb domiciliul", "Modificarea domiciliului"), 0)   # "schimb" asks for a "modificare"
        self.assertEqual(search.variant_penalty("certificat", "Eliberare certificat"), 0)

    def test_context_word_name_change(self):
        # "divorț" is no word of the right names; the long legal text that names it must not lead
        rows, _ = search_roepas.find_local_services("schimbare nume divorț", conn=self.conn)
        self.assertNotEqual(rows[0]["id"], 11397620)
        self.assertIn("nume", rows[0]["name"].lower())

    def test_sectorul_is_place(self):
        _, info = search_roepas.find_local_services("certificat de urbanism în Sectorul 3, ce acte?", conn=self.conn)
        self.assertEqual(info["place"]["city_or_county"], "sector 3")

    def test_payment_note_and_low_confidence(self):
        d = self.svc.call("find_local_services", {"query": "Cum plătesc taxele locale în Lugoj?"})["data"]
        self.assertEqual(d["confidence"], "low")
        self.assertIn("ghiseul.ro", d["payment_note"])
        self.assertNotIn("blocked", d["payment_note"])  # no crawler status for users (Opus review)
        d = self.svc.call("find_services", {"query": "plata impozit online"})["data"]
        self.assertIn("ghiseul.ro", d["payment_note"])
        self.assertNotIn("payment_note", self.svc.call("find_services", {"query": "pașaport"})["data"])
        self.assertNotIn("payment_note", self.svc.call("find_local_services", {"query": "certificat de urbanism", "city": "Arad"})["data"])
        self.assertFalse(search.payment_intent("plătesc online"))     # no tax word
        self.assertFalse(search.payment_intent("declarație impozit"))  # no pay word

    def test_payment_platform_equals_register(self):
        import csv
        with (ROOT / "data" / "platforms.csv").open(encoding="utf-8") as f:
            row = next(r for r in csv.DictReader(f) if r["host"] == "ghiseul.ro")
        p = search.PAYMENT_PLATFORM
        self.assertEqual((p["host"], p["url"], p["status"]), (row["host"], row["url"], row["profile_status"]))

    def test_place_note_when_no_place(self):
        d = self.svc.call("find_local_services", {"query": "certificat de urbanism"})["data"]
        self.assertIn("city", d["place_note"])
        d = self.svc.call("find_local_services", {"query": "certificat de urbanism", "city": "Arad"})["data"]
        self.assertNotIn("place_note", d)

    def test_get_procedure(self):
        d = self.svc.call("get_procedure", {"id": 11083730})["data"]
        self.assertEqual(d["city"], "Lugoj")
        self.assertTrue(d["documents"] and d["forms"][0]["url"].startswith("https://"))
        self.assertNotIn("url", d["documents"][0])
        self.assertIn("Timp de soluționare", d["time_limits"])
        self.assertIn("ROePAS", d["source"])
        self.assertIsNone(d["cnsp_id"])
        r = self.svc.call("get_procedure", {"id": 13836275})["data"]
        self.assertEqual(r["cnsp_id"], 322)
        self.assertEqual(r["cnsp_service"]["id"], 322)
        self.assertIn("serviciipublice.gov.ro", r["cnsp_service"]["url"])

    def test_get_procedure_edge_cases(self):
        r = self.svc.call("get_procedure", {"id": 11103289})["data"]
        self.assertFalse(r["detail_available"])
        self.assertIn("warning", r)
        self.assertEqual(self.svc.call("get_procedure", {"id": 13829369})["status"], "error")  # test row
        self.assertEqual(self.svc.call("get_procedure", {"id": 1})["status"], "error")
        self.assertEqual(self.svc.call("get_procedure", {})["status"], "error")

    def test_text_cut(self):
        out = mcp_server._cut({"a": "x" * 5000, "b": [{"c": "y"}] * 500})
        self.assertEqual(len(out["a"]), mcp_server.MAX_FIELD_CHARS + 1)
        self.assertEqual(len(out["b"]), mcp_server.MAX_LIST_ITEMS)

    def test_instructions_name_both_sources(self):
        text = self.svc.instructions()
        self.assertIn("ROePAS", text)
        self.assertIn("find_local_services", text)
        self.assertIn(self.svc.meta["roepas_run_date"], text)


if __name__ == "__main__":
    unittest.main()
