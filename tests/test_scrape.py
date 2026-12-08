import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import scrape  # noqa: E402


class TestSplitJoined(unittest.TestCase):
    def test_fees_and_acts(self):
        self.assertEqual(scrape.split_joined("Valoarea taxei: 49.00 RON20.00 RON Reglementare: OUG. 152/2020OMAI 202/2007"),
                         "Valoarea taxei: 49.00 RON; 20.00 RON Reglementare: OUG. 152/2020; OMAI 202/2007")

    def test_plain_text_unchanged(self):
        for t in ("Acest serviciu este gratuit.", "Valoarea taxei: 1.00 RON", "Legea nr. 16/1996 actualizată"):
            self.assertEqual(scrape.split_joined(t), t)


if __name__ == "__main__":
    unittest.main()
