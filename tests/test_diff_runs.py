import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import diff_runs  # noqa: E402


def write_run(d, services, institutions, date):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    (d / "services.json").write_text(json.dumps(services), encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({"run_date": date}), encoding="utf-8")
    with open(d / "institutions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["id", "name"])
        w.writeheader()
        w.writerows({"id": i, "name": n} for i, n in institutions)


def svc(i, name, inst=1, **kw):
    return {"id": i, "name": name, "institution_id": inst, "steps": ["a"], **kw}


class DiffRuns(unittest.TestCase):
    def run_diff(self, old_s, new_s, old_i=((1, "Primaria"),), new_i=((1, "Primaria"),)):
        with tempfile.TemporaryDirectory() as t:
            write_run(Path(t) / "o", old_s, old_i, "2026-01-01")
            write_run(Path(t) / "n", new_s, new_i, "2026-02-01")
            return diff_runs.compare(str(Path(t) / "o"), str(Path(t) / "n"))

    def test_added_removed_changed(self):
        r = self.run_diff([svc(1, "A"), svc(2, "B"), svc(3, "C")],
                          [svc(1, "A"), svc(3, "C", steps=["a", "b"]), svc(4, "D")])
        s = r["services"]
        self.assertEqual(s["added"], [4])
        self.assertEqual(s["removed"], [2])
        self.assertEqual(s["changed"], {"3": ["steps"]})
        self.assertEqual(r["old_run_date"], "2026-01-01")

    def test_renumbered(self):
        r = self.run_diff([svc(1, "Eliberare Pașaport")], [svc(9, "eliberare pasaport")])
        st = r["services"]["stability"]
        self.assertEqual(st["renumbered"]["pairs"], [{"old_id": 1, "new_id": 9}])
        self.assertEqual(st["same_id_other_identity"]["count"], 0)

    def test_same_id_other_identity(self):
        r = self.run_diff([svc(1, "A")], [svc(1, "Z")],
                          old_i=((1, "Primaria X"),), new_i=((1, "Primaria Y"),))
        self.assertEqual(r["services"]["stability"]["same_id_other_identity"]["ids"], [1])
        self.assertEqual(r["institutions"]["stability"]["same_id_other_identity"]["ids"], [1])

    def test_same_id_other_institution(self):
        r = self.run_diff([svc(1, "A", inst=1)], [svc(1, "A", inst=2)])
        self.assertEqual(r["services"]["stability"]["same_id_other_identity"]["ids"], [1])

    def test_no_change(self):
        r = self.run_diff([svc(1, "A")], [svc(1, "A")])
        self.assertEqual(r["services"]["counts"]["changed"], 0)


if __name__ == "__main__":
    unittest.main()
