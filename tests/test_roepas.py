import gzip
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import roepas  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"


def load(name):
    return roepas.parse_detail(gzip.decompress((FIX / name).read_bytes()).decode("utf-8"))


class ParseDetail(unittest.TestCase):
    def test_offline_procedure(self):
        o = load("roepas_offline.html.gz")
        self.assertEqual(len(o["documents"]), 4)
        self.assertEqual([d["required"] for d in o["documents"]], [True] * 4)
        self.assertEqual(len(o["forms"]), 2)
        self.assertTrue(o["forms"][0]["url"].endswith("/attachments/663a9fcd09c347f7996bc5c61c15bd74"))
        self.assertEqual(o["documents"][1]["url"], "")  # a scanned document has no download
        self.assertEqual(len(o["issued_documents"]), 1)
        self.assertEqual(o["time_limits"]["Timp de soluționare"], "30 Zile calendaristice")
        self.assertEqual(o["legal_acts"][0], {"kind": "Legea", "number": "18", "year": "1991",
                                              "title": "Legea fondului funciar, actualizata"})
        self.assertEqual(o["last_update"], "2022-04-06")
        self.assertEqual(o["apply_url"], "")
        self.assertEqual(o["pduro_id"], "9a079508-4055-4d4d-94e2-72229ede797c")
        self.assertEqual(o["contact"]["email"], "primarie@primaria-constanta.ro")

    def test_online_procedure(self):
        o = load("roepas_online.html.gz")
        self.assertIn("procedureId=171d5465-0650-44db-966c-2ae50018b77e", o["apply_url"])
        self.assertTrue(all(d["signed"] for d in o["documents"]))
        self.assertEqual(len(o["legal_acts"]), 2)
        self.assertNotIn("Termen notificare", o["time_limits"])  # empty value is dropped
        self.assertEqual(o["last_update"], "2026-09-15")


class Helpers(unittest.TestCase):
    def test_iso_date(self):
        self.assertEqual(roepas.iso_date("06 aprilie 2022"), "2022-04-06")
        self.assertEqual(roepas.iso_date("x"), "")

    def test_strip_inst(self):
        self.assertEqual(roepas.strip_inst("Eliberare X - Primaria Cluj", "Primaria Cluj"), "eliberare x")
        self.assertEqual(roepas.strip_inst("Eliberare X", "Primaria Cluj"), "eliberare x")


if __name__ == "__main__":
    unittest.main()


class TestMaskEmails(unittest.TestCase):
    def test_personal_masked_institution_kept(self):
        import roepas
        rec = {"contact": {"email": "ion.popescu@gmail.com"}, "description": "Scrieți la primaria@primaria-x.ro sau la maria_ionescu@yahoo.com.",
               "documents": [{"text": "registratura.x@gmail.com"}]}
        out = roepas.mask_emails(rec)
        self.assertEqual(out["contact"]["email"], roepas.EMAIL_MASK)
        self.assertIn("primaria@primaria-x.ro", out["description"])
        self.assertNotIn("maria_ionescu", out["description"])
        self.assertIn("registratura.x@gmail.com", out["documents"][0]["text"])  # not the name.surname shape: kept
