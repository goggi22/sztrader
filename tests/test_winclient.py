import struct
import tempfile
import unittest
from pathlib import Path

from sztrader.winclient import ClientError, Frame, extract_balance


class WindowReaderTests(unittest.TestCase):
    def test_exact_balance_does_not_consume_lot_prices(self):
        self.assertEqual(extract_balance("Цена 85000000 рублей. Счёт: 917 916 руб."), 917916)

    def test_ambiguous_balance_is_unavailable(self):
        self.assertIsNone(extract_balance("Счет: 10 руб. Счёт: 20 руб."))

    def test_ocr_letters_are_not_guessed_into_money(self):
        self.assertIsNone(extract_balance("Счет: 9О0 916 руб."))

    def test_narrow_spaces_in_balance(self):
        self.assertEqual(extract_balance("Счет: 1\u202f000\u00a0000 руб."), 1000000)

    def test_frame_crop_uses_each_original_row(self):
        frame = Frame(3, 2, b"AAAA" + b"BBBB" + b"CCCC" + b"DDDD" + b"EEEE" + b"FFFF")
        crop = frame.crop(1, 0, 3, 2)
        self.assertEqual((crop.width, crop.height), (2, 2))
        self.assertEqual(crop.pixels, b"BBBBCCCCEEEEFFFF")

    def test_crop_rejects_outside_window(self):
        with self.assertRaises(ClientError):
            Frame(1, 1, b"AAAA").crop(-1, 0, 1, 1)

    def test_bitmap_is_top_down_bgra(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.bmp"
            Frame(1, 2, b"A" * 8).save_bmp(path)
            payload = path.read_bytes()
            self.assertEqual(payload[:2], b"BM")
            self.assertEqual(struct.unpack_from("<ii", payload, 18), (1, -2))
            self.assertEqual(payload[54:], b"A" * 8)


if __name__ == "__main__":
    unittest.main()
