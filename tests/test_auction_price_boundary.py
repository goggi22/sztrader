import copy
import unittest

from sztrader.auction_ocr import (
    AuctionLayout, find_auction_layout, has_unassigned_prices,
    merge_auction_rows, parse_auction_rows, restore_coordinates,
)


LAYOUT = AuctionLayout(920.5, 364.5, 1393, 804, 1145, 1255, 384)
BUYOUT_TEXT = "2 000 000 000 рублей"


def word(text, x, y, width, height=11):
    return {"text": text, "x": x, "y": y, "width": width, "height": height}


def line(*words):
    return {"text": " ".join(item["text"] for item in words), "words": list(words)}


def price_words():
    return [
        word("2", 1252, 510, 7),
        word("000", 1264, 510, 21),
        word("000", 1289, 510, 21),
        word("000", 1315, 510, 21),
        word("рублей", 1341, 509, 42, height=14),
    ]


def bid_words():
    return [
        word("12", 1151, 510, 14),
        word("000", 1170, 510, 21),
        word("рублей", 1195, 509, 42, height=14),
    ]


def auction(prices=None, bid=()):
    if prices is None:
        prices = price_words()
    return {"lines": [
        line(word("Предмет А", 936, 503, 82, height=13)),
        line(word("Осталось", 936, 520, 56)),
        line(*bid, *prices),
    ]}


class AuctionPriceBoundaryTests(unittest.TestCase):
    def read_row(self, result):
        rows = parse_auction_rows(result, LAYOUT)
        self.assertEqual(len(rows), 1)
        return rows[0]

    def assert_buyout_rejected(self, result):
        row = self.read_row(result)
        self.assertIsNone(row["buyout"])
        self.assertIn("Цена выкупа не прочитана", row["warnings"])
        return row

    def test_small_header_overlap_keeps_complete_two_billion_buyout(self):
        result = auction()
        before = copy.deepcopy(result)
        row = self.read_row(result)
        self.assertEqual(row["buyout"], 2_000_000_000)
        self.assertIsNone(row["bid"])
        self.assertEqual(row["raw_bid"], "")
        self.assertEqual(row["raw_buyout"], BUYOUT_TEXT)
        self.assertEqual(row["raw_buyout"].split().count("2"), 1)
        self.assertNotIn("Цена ставки не прочитана", row["warnings"])
        self.assertEqual(result, before)

    def test_header_detection_recovers_the_same_small_overlap(self):
        result = auction()
        result["lines"][:0] = [
            line(word("Предмет", 925, 369, 62, height=15)),
            line(word("Цена", 1151, 369, 35, height=15),
                 word("ставки", 1192, 372, 47, height=9),
                 word("Цена", 1271, 369, 35, height=15),
                 word("выкупа", 1312, 372, 51, height=12)),
        ]
        result["lines"].append(line(word("Счёт:", 1229, 804, 44, height=14)))
        self.assertEqual(find_auction_layout(result), LAYOUT)
        rows = parse_auction_rows(result)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["buyout"], 2_000_000_000)
        self.assertIsNone(rows[0]["bid"])

    def test_separate_complete_bid_is_preserved(self):
        row = self.read_row(auction(bid=bid_words()))
        self.assertEqual(row["bid"], 12_000)
        self.assertEqual(row["raw_bid"], "12 000 рублей")
        self.assertEqual(row["buyout"], 2_000_000_000)
        self.assertEqual(row["raw_buyout"], BUYOUT_TEXT)

    def test_bid_dashes_do_not_prevent_small_overlap_recovery(self):
        for dash in ("---", "—"):
            with self.subTest(dash=dash):
                row = self.read_row(auction(bid=[word(dash, 1190, 510, 14)]))
                self.assertEqual(row["buyout"], 2_000_000_000)
                self.assertIsNone(row["bid"])
                self.assertEqual(row["raw_bid"], dash)
                self.assertEqual(row["raw_buyout"], BUYOUT_TEXT)

    def test_overlap_tolerance_includes_each_exact_limit(self):
        for x, width, height in ((1252, 8, 10), (1253, 4, 11)):
            with self.subTest(x=x, width=width, height=height):
                prices = price_words()
                prices[0].update(x=x, width=width, height=height)
                self.assertEqual(self.read_row(auction(prices))["buyout"], 2_000_000_000)

    def test_overlap_must_obey_both_height_and_width_limits(self):
        for x, width, height in ((1251, 10, 11), (1252, 4, 11), (1245, 20, 11)):
            with self.subTest(x=x, width=width, height=height):
                prices = price_words()
                prices[0].update(x=x, width=width, height=height)
                self.assert_buyout_rejected(auction(prices))

    def test_distant_or_overlapping_fragment_cannot_prefix_buyout(self):
        for x in (1258, 1271, 1295):
            with self.subTest(x=x):
                prices = [
                    word("2", 1252, 510, 7),
                    word("100", x, 510, 21),
                    word("000", 1320, 510, 21),
                    word("рублей", 1346, 509, 42, height=14),
                ]
                self.assert_buyout_rejected(auction(prices))

    def test_adjacent_prefix_gap_must_obey_both_token_heights(self):
        for first_height, next_height in ((11, 11), (10, 12), (12, 10)):
            for excess in (0, 0.1):
                with self.subTest(first_height=first_height, next_height=next_height, excess=excess):
                    prices = price_words()
                    prices[0]["height"] = first_height
                    prices[1]["height"] = next_height
                    prices[1]["x"] = 1259 + min(first_height, next_height) + excess
                    for token in prices[2:]:
                        token["x"] += prices[1]["x"] - 1264
                    row = self.read_row(auction(prices))
                    if excess:
                        self.assertIsNone(row["buyout"])
                    else:
                        self.assertEqual(row["buyout"], 2_000_000_000)

    def test_two_crossing_tokens_remain_ambiguous(self):
        prices = price_words()
        prices[1]["x"] = 1254
        row = self.assert_buyout_rejected(auction(prices))
        self.assertEqual(row["raw_buyout"], BUYOUT_TEXT)

    def test_ambiguous_left_bid_blocks_recovery(self):
        for text in ("12", "12 000", "ошибка", "рублей"):
            with self.subTest(text=text):
                row = self.assert_buyout_rejected(auction(bid=[word(text, 1160, 510, 65)]))
                self.assertIsNone(row["bid"])

    def test_shift_cannot_cut_through_the_bid_currency_token(self):
        bid = bid_words()
        bid[-1]["x"] = 1211
        self.assert_buyout_rejected(auction(bid=bid))

    def test_bid_outer_left_boundary_is_not_relaxed(self):
        bid = bid_words()
        bid[0]["x"] = 1143
        row = self.assert_buyout_rejected(auction(bid=bid))
        self.assertIsNone(row["bid"])

    def test_name_column_cannot_supply_a_dropped_bid_prefix_after_recovery(self):
        result = auction(bid=bid_words())
        result["lines"].append(line(word("1", 1138, 510, 4)))
        row = self.read_row(result)
        self.assertIsNone(row["bid"])
        self.assertEqual(row["raw_bid"], "12 000 рублей")
        self.assertTrue(any("границу колонок" in warning for warning in row["warnings"]))

    def test_buyout_outer_right_boundary_is_not_relaxed(self):
        prices = price_words()
        prices[-1]["width"] = 53
        self.assert_buyout_rejected(auction(prices))

    def test_buyout_lower_row_overflow_is_not_relaxed(self):
        prices = price_words()
        prices[0]["y"] = 517
        result = auction(prices)
        row = self.assert_buyout_rejected(result)
        self.assertTrue(has_unassigned_prices(result, LAYOUT, [row]))

    def test_buyout_upper_row_overflow_is_not_relaxed(self):
        prices = price_words()
        for token in prices:
            token["y"] = 493
        prices[0]["y"] = 491
        prices[-1]["y"] = 492
        self.assert_buyout_rejected(auction(prices))

    def test_bid_row_overflow_blocks_boundary_recovery(self):
        bid = bid_words()
        bid[0]["y"] = 517
        self.assert_buyout_rejected(auction(bid=bid))

    def test_detached_prefix_cannot_be_dropped_even_with_bid_dashes(self):
        for bid in ([], [word("---", 1190, 510, 14)]):
            with self.subTest(bid=bool(bid)):
                prices = price_words()
                prices[0]["x"] = 1245
                prices[1]["text"] = "100"
                row = self.assert_buyout_rejected(auction(prices, bid=bid))
                self.assertEqual(row["raw_buyout"], "100 000 000 рублей")

    def test_complete_valid_buyout_is_required_for_recovery(self):
        for problem in ("missing_currency", "malformed_group", "duplicate_currency"):
            with self.subTest(problem=problem):
                prices = price_words()
                if problem == "missing_currency":
                    prices.pop()
                elif problem == "malformed_group":
                    prices[1]["text"] = "00"
                else:
                    prices[-1]["text"] = "рублей рублей"
                self.assert_buyout_rejected(auction(prices))

    def test_duplicate_price_line_is_not_rescued_by_boundary_recovery(self):
        result = auction()
        result["lines"].append(line(word("10 рублей", 1300, 499, 70)))
        self.assert_buyout_rejected(result)

    def test_corrected_zero_groups_retain_their_warning(self):
        prices = price_words()
        prices[1]["text"] = "ООО"
        row = self.read_row(auction(prices))
        self.assertEqual(row["buyout"], 2_000_000_000)
        self.assertEqual(row["raw_buyout"], "2 ООО 000 000 рублей")
        self.assertIn("Буквы О/O заменены на 0 только в денежном поле", row["warnings"])

    def test_boundary_recovery_is_local_to_its_row(self):
        result = auction()
        following = auction()
        following["lines"][0]["words"][0]["text"] = "Предмет Б"
        for item in following["lines"]:
            for token in item["words"]:
                token["y"] += 37
        following_prices = following["lines"][-1]["words"]
        following_prices[0].update(x=1250, width=4)
        following_prices[1]["text"] = "100"
        result["lines"].extend(following["lines"])
        before = copy.deepcopy(result)
        rows = parse_auction_rows(result, LAYOUT)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["buyout"], 2_000_000_000)
        self.assertIsNone(rows[1]["buyout"])
        self.assertEqual(rows[1]["raw_buyout"], "100 000 000 рублей")
        self.assertEqual(LAYOUT.buyout_left, 1255)
        self.assertEqual(result, before)

    def test_line_order_and_grouping_do_not_change_price_ownership(self):
        result = auction(bid=bid_words())
        expected = parse_auction_rows(result, LAYOUT)
        result["lines"].reverse()
        for item in result["lines"]:
            item["words"].reverse()
        self.assertEqual(parse_auction_rows(result, LAYOUT), expected)
        result["lines"] = [line(*(token for item in result["lines"] for token in item["words"]))]
        self.assertEqual(parse_auction_rows(result, LAYOUT), expected)

    def test_restored_scaled_coordinates_keep_price_ownership(self):
        result = auction(bid=bid_words())
        enlarged = copy.deepcopy(result)
        for item in enlarged["lines"]:
            for token in item["words"]:
                token["x"] = (token["x"] - 900) * 3
                token["y"] = (token["y"] - 360) * 3
                token["width"] *= 3
                token["height"] *= 3
        before = copy.deepcopy(enlarged)
        restored = restore_coordinates(enlarged, 900, 360, 3)
        self.assertEqual(parse_auction_rows(restored, LAYOUT), parse_auction_rows(result, LAYOUT))
        self.assertEqual(enlarged, before)

    def test_conflicting_recovered_prices_are_still_cleared_when_merged(self):
        original = parse_auction_rows(auction(), LAYOUT)
        enhanced_prices = price_words()
        enhanced_prices[0]["text"] = "3"
        enhanced = parse_auction_rows(auction(enhanced_prices), LAYOUT)
        self.assertEqual(original[0]["buyout"], 2_000_000_000)
        self.assertEqual(enhanced[0]["buyout"], 3_000_000_000)
        merged = merge_auction_rows(original, enhanced)
        self.assertEqual(len(merged), 1)
        self.assertIsNone(merged[0]["buyout"])
        self.assertEqual(merged[0]["price_status"]["buyout"], "conflicting")


if __name__ == "__main__":
    unittest.main()
