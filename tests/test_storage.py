import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from sztrader.storage import Journal


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.journal = Journal(Path(self.tmp.name) / "journal.sqlite3")
        self.lot = SimpleNamespace(lot_id="a", item_id="x", name="Test", quantity=2,
                                   buyout_price=100, variant="")
        self.decision = SimpleNamespace(eligible=True, target_unit_price=80)

    def tearDown(self):
        self.journal.close()
        self.tmp.cleanup()

    def test_same_lot_never_spends_twice(self):
        self.assertTrue(self.journal.paper_buy("RU", self.lot, self.decision, 1000, .25))
        self.assertFalse(self.journal.paper_buy("RU", self.lot, self.decision, 1000, .25))
        self.assertEqual(self.journal.portfolio("RU"), (100, {"x": 100}))

    def test_reserve_is_checked_against_portfolio(self):
        self.assertTrue(self.journal.paper_buy("RU", self.lot, self.decision, 200, .25))
        self.lot.lot_id = "b"
        self.assertFalse(self.journal.paper_buy("RU", self.lot, self.decision, 200, .25))
        self.assertEqual(len(self.journal.positions("RU")), 1)

    def test_regions_have_separate_portfolios(self):
        self.journal.paper_buy("RU", self.lot, self.decision, 1000, .25)
        self.assertEqual(self.journal.portfolio("EU"), (0, {}))

    def test_rejected_decision_cannot_open_position(self):
        self.decision.eligible = False
        self.assertFalse(self.journal.paper_buy("RU", self.lot, self.decision, 1000, .25))


if __name__ == "__main__":
    unittest.main()
