import copy
import unittest
from unittest.mock import patch

import sztrader.winclient as client

from sztrader.auction_ocr import (
    AuctionLayout, find_auction_layout, has_unassigned_prices, merge_auction_rows,
    parse_auction_rows, parse_money, restore_coordinates,
)
from sztrader.winclient import ClientError, Frame, _validate_recognition


def word(text, x, y, width=None, height=12):
    return {"text": text, "x": x, "y": y, "width": width or max(6, len(text) * 6), "height": height}


def line(*words):
    return {"text": " ".join(item["text"] for item in words), "words": list(words)}


def auction():
    return {"text": "аукцион цена выкупа", "lines": [
        line(word("Предмет", 100, 30), word("Время", 190, 30)),
        line(word("Цена", 300, 30), word("ставки", 340, 30), word("Цена", 430, 30), word("выкупа", 470, 30)),
        line(word("Очищенное", 110, 55), word("вещество", 176, 55), word("07270", 236, 55)),
        line(word("Осталось", 110, 74), word("47", 170, 74), word("ч", 190, 74)),
        line(word("18", 430, 64), word("ООО", 452, 64), word("рублей", 480, 64)),
        line(word("Мультиметр", 110, 97)),
        line(word("Осталось", 110, 116), word("11", 170, 116), word("ч", 190, 116)),
        line(word("119", 430, 106), word("000", 458, 106), word("рублей", 486, 106)),
        line(word("12", 300, 106), word("000", 322, 106), word("рублей", 350, 106)),
        line(word("Счёт:", 430, 200), word("917", 470, 200), word("916", 495, 200), word("руб.", 520, 200)),
    ]}


class MoneyReaderTests(unittest.TestCase):
    def test_integer_prices_and_ocr_zero_variants(self):
        for text, expected in [("18 ООО рублей", 18000), ("9О0 916 руб.", 900916),
                               ("2 100 Ooo рублей", 2100000), ("0 ₽", 0),
                               ("119000 рублей", 119000), ("33\u202f000\u00a0000 рублей", 33000000)]:
            with self.subTest(text=text):
                self.assertEqual(parse_money(text), expected)

    def test_partial_or_malformed_money_is_not_accepted(self):
        for text in ["ООО рублей", "1 00 руб.", "1000 000 рублей", "-100 руб.", "+100 руб.",
                     "1,5 руб.", "1.000 руб.", "100 рублей 200 рублей", "100 рублей мусор",
                     "18 OOO", "100", "12Б 000 рублей", "1 0000 рублей", "9" * 16 + " руб.", ""]:
            with self.subTest(text=text):
                self.assertIsNone(parse_money(text))


class AuctionRowsTests(unittest.TestCase):
    def test_headers_and_geometric_columns_keep_money_and_names_separate(self):
        result = auction()
        before = copy.deepcopy(result)
        rows = parse_auction_rows(result)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Очищенное вещество 07270")
        self.assertEqual(rows[0]["buyout"], 18000)
        self.assertIsNone(rows[0]["bid"])
        self.assertEqual(rows[1]["bid"], 12000)
        self.assertEqual(rows[1]["buyout"], 119000)
        self.assertEqual(rows[0]["raw_buyout"], "18 ООО рублей")
        self.assertTrue(rows[0]["warnings"])
        self.assertEqual(result, before)

    def test_line_and_word_order_do_not_change_row_association(self):
        result = auction()
        expected = parse_auction_rows(result)
        result["lines"].reverse()
        for item in result["lines"]:
            item["words"].reverse()
        self.assertEqual(parse_auction_rows(result), expected)

    def test_all_columns_may_share_an_ocr_line(self):
        result = auction()
        result["lines"] = [line(*(word for item in result["lines"] for word in item["words"]))]
        self.assertEqual([row["buyout"] for row in parse_auction_rows(result)], [18000, 119000])

    def test_missing_headers_or_timer_do_not_invent_rows(self):
        result = auction()
        result["lines"] = result["lines"][2:]
        self.assertIsNone(find_auction_layout(result))
        self.assertEqual(parse_auction_rows(result), [])
        result = auction()
        result["lines"].pop(3)
        rows = parse_auction_rows(result)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Мультиметр")
        self.assertEqual(rows[0]["buyout"], 119000)
        self.assertTrue(has_unassigned_prices(result, find_auction_layout(result), rows))

    def test_missing_name_does_not_borrow_previous_row(self):
        result = auction()
        result["lines"].pop(5)
        rows = parse_auction_rows(result)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["buyout"], 18000)
        self.assertEqual(rows[1]["name"], "")
        self.assertEqual(rows[1]["buyout"], 119000)
        self.assertIn("Название не прочитано", rows[1]["warnings"])

    def test_identical_items_remain_distinct_listings(self):
        result = auction()
        result["lines"][5] = copy.deepcopy(result["lines"][2])
        for item in result["lines"][5]["words"]:
            item["y"] += 42
        rows = parse_auction_rows(result)
        self.assertEqual(rows[0]["name"], rows[1]["name"])
        self.assertNotEqual(rows[0]["buyout"], rows[1]["buyout"])

    def test_name_digits_and_punctuation_are_preserved(self):
        result = auction()
        result["lines"][2] = line(word('Оружие-О2 «М» +10', 110, 55))
        self.assertEqual(parse_auction_rows(result)[0]["name"], 'Оружие-О2 «М» +10')

    def test_detached_edge_comma_is_removed_but_retained_in_raw_name(self):
        result = auction()
        result["lines"][5]["words"].append(word(",", 103, 99, width=2, height=4))
        row = parse_auction_rows(result)[1]
        self.assertEqual(row["name"], "Мультиметр")
        self.assertIn(",", row["raw_name"])

    def test_truncated_names_are_reported_without_completion(self):
        result = auction()
        result["lines"][5] = line(word("Бронескелет «Альбатрос-Перех..", 110, 97))
        row = parse_auction_rows(result)[1]
        self.assertTrue(row["name_truncated"])
        self.assertEqual(row["name"], "Бронескелет «Альбатрос-Перех..")

    def test_unreadable_and_zero_buyout_remain_unavailable(self):
        for text in ("---", "119 O0Б рублей", "0 рублей"):
            result = auction()
            result["lines"][4] = line(word(text, 430, 64))
            with self.subTest(text=text):
                self.assertIsNone(parse_auction_rows(result)[0]["buyout"])

    def test_duplicate_price_lines_are_not_joined_into_one_amount(self):
        result = auction()
        result["lines"].append(line(word("10 рублей", 430, 51, height=8)))
        self.assertIsNone(parse_auction_rows(result)[0]["buyout"])

    def test_duplicate_table_headers_are_ambiguous(self):
        result = auction()
        result["lines"].extend(copy.deepcopy(result["lines"][:2]))
        self.assertIsNone(find_auction_layout(result))

    def test_split_price_prefix_cannot_be_dropped_at_column_boundary(self):
        layout = AuctionLayout(0, 0, 800, 300, 400, 500, 0)
        for prefix_width in (8, 20):
            result = {"lines": [
                line(word("Предмет А", 100, 80, height=10)),
                line(word("Осталось", 100, 100, height=10)),
                line(word("12", 490, 90, width=prefix_width, height=10),
                     word("345", 520, 90, height=10), word("рублей", 550, 90, height=10)),
            ]}
            with self.subTest(prefix_width=prefix_width):
                row = parse_auction_rows(result, layout)[0]
                self.assertIsNone(row["buyout"])
                self.assertTrue(any("границу колонок" in item for item in row["warnings"]))

    def test_neighboring_timers_have_exclusive_row_bands(self):
        layout = AuctionLayout(0, 0, 800, 300, 400, 500, 0)
        result = {"lines": [
            line(word("Предмет А", 100, 100, height=10)),
            line(word("Осталось", 100, 120, height=20)),
            line(word("Предмет Б", 100, 144, height=10)),
            line(word("Осталось", 100, 160, height=20)),
            line(word("200", 520, 138, height=10), word("рублей", 550, 138, height=10)),
        ]}
        rows = parse_auction_rows(result, layout)
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["buyout"])
        self.assertEqual(rows[1]["buyout"], 200)
        self.assertEqual(rows[1]["name"], "Предмет Б")

    def test_price_word_crossing_right_edge_is_not_accepted(self):
        result = auction()
        layout = find_auction_layout(result)
        result["lines"][4]["words"][-1]["width"] = 200
        self.assertIsNone(parse_auction_rows(result, layout)[0]["buyout"])

    def test_nearby_numeric_prefix_is_not_hidden_by_bid_dashes(self):
        layout = AuctionLayout(0, 0, 800, 300, 400, 500, 0)
        result = {"lines": [
            line(word("Предмет А", 100, 80, height=10)),
            line(word("Осталось", 100, 100, height=10)),
            line(word("--", 410, 90, width=8, height=10), word("12", 490, 90, width=8, height=10),
                 word("345", 520, 90, height=10), word("руб", 550, 90, height=10)),
        ]}
        self.assertIsNone(parse_auction_rows(result, layout)[0]["buyout"])

    def test_name_column_cannot_supply_a_dropped_bid_prefix(self):
        layout = AuctionLayout(0, 0, 800, 300, 400, 500, 0)
        result = {"lines": [
            line(word("Предмет А", 100, 80, height=10)),
            line(word("Осталось", 100, 100, height=10)),
            line(word("12", 390, 90, width=8, height=10),
                 word("345", 420, 90, height=10), word("руб", 450, 90, height=10)),
        ]}
        self.assertIsNone(parse_auction_rows(result, layout)[0]["bid"])

    def test_vertical_boundary_does_not_discard_leading_digits(self):
        layout = AuctionLayout(0, 0, 800, 300, 400, 500, 0)
        result = {"lines": [
            line(word("Предмет А", 100, 80, height=10)),
            line(word("Осталось", 100, 100, height=10)),
            line(word("12", 520, 96, height=10),
                 word("345", 550, 90, height=10), word("руб", 580, 90, height=10)),
        ]}
        rows = parse_auction_rows(result, layout)
        self.assertIsNone(rows[0]["buyout"])
        self.assertTrue(rows[0]["warnings"])
        self.assertTrue(has_unassigned_prices(result, layout, rows))

    def test_empty_or_badly_shaped_input_has_no_rows(self):
        for result in (None, [], {}, {"lines": None}, {"lines": [None, {"words": [None, {}]}]}):
            with self.subTest(result=result):
                self.assertEqual(parse_auction_rows(result), [])

    def test_scaled_coordinates_are_restored_before_parsing(self):
        result = auction()
        enlarged = copy.deepcopy(result)
        for item in enlarged["lines"]:
            for token in item["words"]:
                token["x"] = (token["x"] - 90) * 3
                token["y"] = (token["y"] - 20) * 3
                token["width"] *= 3
                token["height"] *= 3
        restored = restore_coordinates(enlarged, 90, 20, 3)
        self.assertEqual(parse_auction_rows(restored), parse_auction_rows(result))


class RecognitionMergeTests(unittest.TestCase):
    def test_conflicting_prices_are_cleared_and_names_are_shown_as_alternatives(self):
        original = parse_auction_rows(auction())
        enhanced = copy.deepcopy(original)
        enhanced[0]["buyout"] = 180000
        enhanced[0]["name"] = "Другое название"
        merged = merge_auction_rows(original, enhanced)
        self.assertIsNone(merged[0]["buyout"])
        self.assertEqual(merged[0]["name"], original[0]["name"])
        self.assertEqual(merged[0]["name_alternative"], "Другое название")
        self.assertEqual(original[0]["buyout"], 18000)
        self.assertEqual(merged[0]["original_prices"]["buyout"], 18000)
        self.assertEqual(merged[0]["enhanced_prices"]["buyout"], 180000)
        self.assertEqual(merged[0]["price_status"]["buyout"], "conflicting")

    def test_corrected_and_digit_only_prices_agree(self):
        original = parse_auction_rows(auction())
        enhanced = copy.deepcopy(original)
        enhanced[0]["raw_buyout"] = "18 000 рублей"
        self.assertEqual(merge_auction_rows(original, enhanced)[0]["buyout"], 18000)

    def test_missing_price_can_be_recovered_with_a_warning(self):
        original = parse_auction_rows(auction())
        enhanced = copy.deepcopy(original)
        original[0]["buyout"] = None
        original[0]["warnings"] = ["Цена выкупа не прочитана"]
        row = merge_auction_rows(original, enhanced)[0]
        self.assertEqual(row["buyout"], 18000)
        self.assertNotIn("Цена выкупа не прочитана", row["warnings"])
        self.assertTrue(row["warnings"])

    def test_rows_do_not_merge_across_different_positions(self):
        original = parse_auction_rows(auction())
        enhanced = copy.deepcopy(original[:1])
        enhanced[0]["y"] += 300
        merged = merge_auction_rows(original, enhanced)
        self.assertEqual(len(merged), 3)
        self.assertTrue(all(row["warnings"] for row in merged))

    def test_pass_matching_must_be_mutually_unique(self):
        original = parse_auction_rows(auction())
        original[0].update(y=100, height=10, buyout=None)
        original[1].update(y=110, height=10)
        enhanced = copy.deepcopy(original[1:])
        enhanced[0]["y"] = 106
        merged = merge_auction_rows(original, enhanced)
        self.assertEqual(len(merged), 3)
        self.assertIsNone(merged[0]["buyout"])
        self.assertTrue(all(row["warnings"] for row in merged))

    def test_original_only_price_retains_its_provenance(self):
        original = parse_auction_rows(auction())
        enhanced = copy.deepcopy(original)
        enhanced[0]["buyout"] = None
        enhanced[0]["warnings"] = ["Цена выкупа не прочитана"]
        row = merge_auction_rows(original, enhanced)[0]
        self.assertEqual(row["buyout"], 18000)
        self.assertEqual(row["price_status"]["buyout"], "original_only")
        self.assertTrue(any("только исходным" in item for item in row["warnings"]))

    def test_missing_name_can_be_recovered_without_inventing_original(self):
        original = parse_auction_rows(auction())
        enhanced = copy.deepcopy(original)
        original[0].update(name="", raw_name="")
        row = merge_auction_rows(original, enhanced)[0]
        self.assertEqual(row["name"], enhanced[0]["name"])
        self.assertEqual(row["raw_name"], "")


class ImageAndSchemaTests(unittest.TestCase):
    def test_enhancement_repeats_pixels_and_rows_without_changing_source(self):
        frame = Frame(2, 1, bytes((0, 0, 255, 0, 0, 0, 0, 0)))
        enlarged = frame.enhance_text(2)
        self.assertEqual((enlarged.width, enlarged.height), (4, 2))
        expected_row = bytes((0, 0, 0, 255)) * 2 + bytes((255, 255, 255, 255)) * 2
        self.assertEqual(enlarged.pixels, expected_row * 2)
        self.assertEqual(len(frame.pixels), 8)

    def test_invalid_or_oversized_scaling_is_rejected(self):
        for scale in (0, 5, 1.5, True):
            with self.subTest(scale=scale), self.assertRaises(ClientError):
                Frame(1, 1, b"\0" * 4).enhance_text(scale)
        with self.assertRaises(ClientError):
            Frame(1000, 1, b"\0" * 4000).enhance_text(3)

    def test_payload_schema_rejects_invalid_shapes(self):
        for result in (None, [], {"text": None, "lines": []}, {"text": "", "lines": [None]},
                       {"text": "", "lines": [{"text": "", "words": [None]}]}):
            with self.subTest(result=result), self.assertRaises(ClientError):
                _validate_recognition(result)

    def test_nonfinite_negative_or_boolean_coordinates_are_rejected(self):
        for value in (float("nan"), float("inf"), -1, True):
            result = {"text": "", "lines": [line(word("x", value, 0))]}
            with self.subTest(value=value), self.assertRaises(ClientError):
                _validate_recognition(result)

    def test_empty_and_normal_recognition_are_valid(self):
        for result in ({"text": "", "lines": []}, auction()):
            self.assertIs(_validate_recognition(result), result)


class InspectionPipelineTests(unittest.TestCase):
    def test_second_pass_uses_the_same_frame_and_original_coordinates(self):
        raw = auction()
        layout = find_auction_layout(raw)
        enlarged = copy.deepcopy(raw)
        for item in enlarged["lines"]:
            for token in item["words"]:
                token["x"] = (token["x"] - int(layout.left)) * 3
                token["y"] = (token["y"] - int(layout.top)) * 3
                token["width"] *= 3
                token["height"] *= 3
        frame = Frame(800, 400, b"\0" * (800 * 400 * 4))
        with patch.object(client, "capture_game", return_value=frame) as capture:
            with patch.object(client, "recognize", side_effect=[raw, enlarged]) as recognize:
                result = client.inspect_game()
        capture.assert_called_once_with()
        self.assertEqual(recognize.call_count, 2)
        self.assertTrue(result["enhanced_ocr"])
        self.assertEqual([row["buyout"] for row in result["auction_rows"]], [18000, 119000])
        self.assertEqual(result["auction_rows"][0]["name_alternative"], "")

    def test_long_buyout_is_reconciled_before_comparing_both_passes(self):
        raw = auction()
        raw["lines"][4] = line(
            word("2", 400, 64, width=7), word("000", 412, 64, width=21),
            word("000", 437, 64, width=21), word("000", 462, 64, width=21),
            word("рублей", 487, 64, width=42),
        )
        layout = find_auction_layout(raw)
        enlarged = copy.deepcopy(raw)
        for item in enlarged["lines"]:
            for token in item["words"]:
                token["x"] = (token["x"] - int(layout.left)) * 3
                token["y"] = (token["y"] - int(layout.top)) * 3
                token["width"] *= 3
                token["height"] *= 3
        frame = Frame(800, 400, b"\0" * (800 * 400 * 4))
        with patch.object(client, "capture_game", return_value=frame):
            with patch.object(client, "recognize", side_effect=[raw, enlarged]):
                result = client.inspect_game()
        row = result["auction_rows"][0]
        self.assertEqual(row["buyout"], 2_000_000_000)
        self.assertIsNone(row["bid"])
        self.assertEqual(row["raw_bid"], "")
        self.assertEqual(row["price_status"]["buyout"], "agreed")
        for field in ("original_prices", "enhanced_prices"):
            self.assertEqual(row[field]["buyout"], 2_000_000_000)
            self.assertEqual(row[field]["raw_buyout"], "2 000 000 000 рублей")

    def test_failed_second_pass_preserves_first_pass_and_reports_fallback(self):
        frame = Frame(800, 400, b"\0" * (800 * 400 * 4))
        with patch.object(client, "capture_game", return_value=frame):
            with patch.object(client, "recognize", side_effect=[auction(), ClientError("timeout")]):
                result = client.inspect_game()
        self.assertFalse(result["enhanced_ocr"])
        self.assertEqual(len(result["auction_rows"]), 2)
        self.assertIn("timeout", result["ocr_warnings"][0])

    def test_unrecognized_table_does_not_request_extra_ocr(self):
        frame = Frame(1, 1, b"\0" * 4)
        with patch.object(client, "capture_game", return_value=frame):
            with patch.object(client, "recognize", return_value={"text": "", "lines": []}) as recognize:
                result = client.inspect_game()
        recognize.assert_called_once_with(frame)
        self.assertEqual(result["auction_rows"], [])
        self.assertFalse(result["auction_visible"])


if __name__ == "__main__":
    unittest.main()
