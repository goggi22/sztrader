import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from sztrader import app as app_module
from sztrader.storage import Journal


class OcrStatusTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk недоступен: {exc}")
        self.addCleanup(self.destroy_root)
        self.root.withdraw()
        temporary = self.enterContext(tempfile.TemporaryDirectory(prefix="sztrader-ui-"))
        folder = Path(temporary)
        self.enterContext(patch.object(app_module, "SETTINGS", folder / "settings.json"))
        journal = Journal(folder / "journal.sqlite3")
        self.addCleanup(journal.close)
        self.enterContext(patch.object(app_module, "Journal", return_value=journal))
        self.app = app_module.TraderApp(self.root)

    def destroy_root(self):
        for timer in self.root.tk.call("after", "info"):
            self.root.after_cancel(timer)
        self.root.destroy()

    @staticmethod
    def recognition(warnings):
        return {
            "auction_visible": True,
            "displayed_balance": 1_000_000,
            "auction_rows": [],
            "ocr_warnings": warnings,
            "text": "Аукцион",
        }

    def test_ocr_warnings_remain_on_page_without_duplicating_footer(self):
        warnings = [
            "Есть цены, которые не удалось привязать к строке; список может быть неполным",
            "Увеличенный OCR недоступен: Windows OCR не ответил за 30 секунд",
        ]
        self.app._receive_game(self.recognition(warnings))

        for warning in warnings:
            self.assertIn(warning, self.app.ocr_status.get())
            self.assertNotIn(warning, self.app.status.get())
        self.assertIn("Аукцион распознан", self.app.status.get())
        self.assertIn("Баланс на экране: 1 000 000 ₽", self.app.status.get())
        self.assertIn("Названия и цены требуют сверки с игрой.", self.app.status.get())

    def test_without_warnings_page_and_footer_share_the_summary(self):
        self.app._receive_game(self.recognition([]))

        self.assertEqual(self.app.ocr_status.get(), self.app.status.get())
        self.assertEqual(self.app.ocr_count.get(), "0")
        self.assertEqual(self.app.ocr_raw.get("1.0", "end-1c"), "Аукцион")


if __name__ == "__main__":
    unittest.main()
