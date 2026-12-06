import math
import unittest
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone

from sztrader.strategy import Decision, Lot, Policy, Sale, evaluate


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 3, 12, tzinfo=UTC)
        self.policy = Policy()
        self.lot = Lot(
            "lot-1", "item-1", "Предмет", 5, 30_000,
            self.now + timedelta(hours=2),
        )
        self.sales = [
            Sale(
                f"sale-{index}", "item-1", 10, 100_000,
                self.now - timedelta(hours=(index + 1) * 4),
            )
            for index in range(16)
        ]

    def decide(self, lot=None, sales=None, policy=None, **kwargs):
        return evaluate(
            self.lot if lot is None else lot,
            self.sales if sales is None else sales,
            self.policy if policy is None else policy,
            now=kwargs.pop("now", self.now),
            observed_at=kwargs.pop("observed_at", self.now),
            **kwargs,
        )

    def assertRejected(self, decision, phrase):
        self.assertFalse(decision.eligible)
        self.assertTrue(
            any(phrase in reason for reason in decision.reasons),
            decision.reasons,
        )
        self.assertEqual(decision.score, 0.0)

    def test_baseline_is_eligible_and_returns_frozen_decision(self):
        decision = self.decide()
        self.assertIsInstance(decision, Decision)
        self.assertTrue(decision.eligible, decision.reasons)
        self.assertEqual(decision.reasons, ())
        self.assertEqual(decision.sample_count, 16)
        self.assertEqual(decision.fair_unit_price, 10_000.0)
        self.assertEqual(decision.target_unit_price, 10_000)
        self.assertGreater(decision.score, 0)
        with self.assertRaises(FrozenInstanceError):
            decision.eligible = False

    def test_dataclasses_are_frozen_and_additional_dicts_are_independent(self):
        with self.assertRaises(FrozenInstanceError):
            self.lot.quantity = 10
        with self.assertRaises(FrozenInstanceError):
            self.sales[0].quantity = 10
        with self.assertRaises(FrozenInstanceError):
            self.policy.balance = 10
        other = Lot("other", "item-1", "Другой", 1, 100, self.lot.end_time)
        self.lot.additional["source"] = "test"
        self.assertEqual(other.additional, {})

    def test_stack_total_is_not_treated_as_unit_price(self):
        decision = self.decide()
        self.assertEqual(decision.net_profit, 16_000)
        self.assertAlmostEqual(decision.roi, 16_000 / 30_000)
        self.assertAlmostEqual(decision.daily_sales, 160 / (64 / 24))

    def test_proceeds_round_down_once_for_whole_stack(self):
        sales = [replace(sale, total_price=10_010) for sale in self.sales]
        lot = replace(self.lot, quantity=3, buyout_price=2_100)
        policy = replace(self.policy, min_profit=0, min_roi=0)
        decision = self.decide(lot=lot, sales=sales, policy=policy)
        self.assertTrue(decision.eligible, decision.reasons)
        self.assertEqual(decision.target_unit_price, 1_001)
        self.assertEqual(decision.net_profit, 662)  # floor(3003 * .92) - 2100

    def test_no_sales_does_not_fabricate_profit_or_divide_by_zero(self):
        decision = self.decide(sales=[])
        self.assertRejected(decision, "Недостаточно подтверждённых продаж")
        self.assertEqual(decision.sample_count, 0)
        self.assertEqual(decision.net_profit, 0)
        self.assertEqual(decision.roi, 0)
        self.assertEqual(decision.daily_sales, 0)
        self.assertTrue(math.isinf(decision.exit_days))

    def test_minimum_eight_distinct_clean_sales(self):
        decision = self.decide(sales=self.sales[:7])
        self.assertRejected(decision, "требуется 8")
        self.assertEqual(decision.sample_count, 7)
        self.assertTrue(self.decide(sales=self.sales[:8]).eligible)

    def test_policy_can_require_more_sales(self):
        decision = self.decide(policy=replace(self.policy, min_sales=17))
        self.assertRejected(decision, "требуется 17")

    def test_duplicate_sale_ids_do_not_create_history(self):
        sales = self.sales[:7] * 4
        decision = self.decide(sales=sales)
        self.assertRejected(decision, "требуется 8")
        self.assertEqual(decision.sample_count, 7)

    def test_conflicting_duplicates_are_removed_order_independently(self):
        conflict = replace(self.sales[0], total_price=999_999)
        sales = self.sales[:8] + [conflict]
        first = self.decide(sales=sales)
        second = self.decide(sales=list(reversed(sales)))
        self.assertEqual(first, second)
        self.assertEqual(first.sample_count, 7)
        self.assertRejected(first, "требуется 8")

    def test_variant_and_item_must_match_exactly(self):
        lot = replace(self.lot, variant="+10")
        matching = [replace(sale, variant="+10") for sale in self.sales[:8]]
        mismatch = [
            replace(sale, sale_id=f"wrong-{index}", variant="+10 ", total_price=1)
            for index, sale in enumerate(self.sales)
        ]
        other_item = [replace(sale, item_id="different") for sale in self.sales]
        decision = self.decide(lot=lot, sales=matching + mismatch + other_item)
        self.assertTrue(decision.eligible, decision.reasons)
        self.assertEqual(decision.sample_count, 8)
        self.assertEqual(decision.fair_unit_price, 10_000)
        self.assertRejected(self.decide(lot=lot), "Недостаточно подтверждённых продаж")

    def test_future_sales_are_excluded_even_if_they_would_complete_sample(self):
        future = replace(self.sales[7], sold_at=self.now + timedelta(microseconds=1))
        decision = self.decide(sales=self.sales[:7] + [future])
        self.assertEqual(decision.sample_count, 7)
        self.assertRejected(decision, "требуется 8")

    def test_sales_outside_history_window_are_excluded(self):
        old = replace(self.sales[7], sold_at=self.now - timedelta(days=7, microseconds=1))
        decision = self.decide(sales=self.sales[:7] + [old])
        self.assertEqual(decision.sample_count, 7)
        self.assertRejected(decision, "требуется 8")

    def test_history_window_includes_exact_boundary(self):
        boundary = replace(self.sales[7], sold_at=self.now - timedelta(days=7))
        decision = self.decide(sales=self.sales[:7] + [boundary])
        self.assertEqual(decision.sample_count, 8)

    def test_nonpositive_noninteger_or_naive_sales_are_excluded(self):
        invalid = [
            replace(self.sales[7], quantity=0),
            replace(self.sales[7], quantity=-1),
            replace(self.sales[7], quantity=True),
            replace(self.sales[7], quantity=1.5),
            replace(self.sales[7], total_price=0),
            replace(self.sales[7], total_price=-1),
            replace(self.sales[7], total_price=1.5),
            replace(self.sales[7], total_price=True),
            replace(self.sales[7], sale_id=""),
            replace(self.sales[7], sold_at=self.now.replace(tzinfo=None)),
        ]
        for sale in invalid:
            with self.subTest(sale=sale):
                decision = self.decide(sales=self.sales[:7] + [sale])
                self.assertEqual(decision.sample_count, 7)
                self.assertRejected(decision, "требуется 8")

    def test_stale_history_rejected_even_with_enough_sales(self):
        sales = [replace(sale, sold_at=sale.sold_at - timedelta(days=2)) for sale in self.sales]
        decision = self.decide(sales=sales)
        self.assertEqual(decision.sample_count, 16)
        self.assertRejected(decision, "История продаж устарела")

    def test_stale_history_uses_latest_valid_matching_sale(self):
        sales = [replace(sale, sold_at=sale.sold_at - timedelta(days=2)) for sale in self.sales]
        bogus_fresh = replace(self.sales[0], sale_id="wrong-variant", variant="+15")
        decision = self.decide(sales=sales + [bogus_fresh])
        self.assertRejected(decision, "История продаж устарела")

    def test_huge_high_price_outlier_cannot_inflate_fair_value(self):
        outlier = replace(self.sales[0], sale_id="outlier", total_price=10**15)
        decision = self.decide(sales=self.sales + [outlier])
        self.assertTrue(decision.eligible, decision.reasons)
        self.assertEqual(decision.fair_unit_price, 10_000)
        self.assertEqual(decision.net_profit, 16_000)
        self.assertEqual(decision.sample_count, 16)
        self.assertEqual(decision.volatility, 0)

    def test_high_price_outlier_cannot_complete_minimum_sample(self):
        outlier = replace(self.sales[7], total_price=10**15)
        decision = self.decide(sales=self.sales[:7] + [outlier])
        self.assertEqual(decision.sample_count, 7)
        self.assertRejected(decision, "требуется 8")

    def test_outsize_sale_quantity_cannot_inflate_liquidity_without_bound(self):
        outlier = replace(
            self.sales[0], sale_id="quantity-outlier",
            quantity=10**12, total_price=10**16,
        )
        decision = self.decide(sales=self.sales + [outlier])
        self.assertAlmostEqual(decision.daily_sales, 190 / (64 / 24))
        self.assertLess(decision.daily_sales, 100)

    def test_decreasing_market_vetoes_an_otherwise_profitable_lot(self):
        recent = [
            replace(sale, total_price=70_000, sold_at=self.now - timedelta(hours=index + 1))
            for index, sale in enumerate(self.sales[:8])
        ]
        old = [
            replace(sale, sold_at=self.now - timedelta(hours=30 + index * 4))
            for index, sale in enumerate(self.sales[8:])
        ]
        decision = self.decide(
            lot=replace(self.lot, buyout_price=20_000), sales=old + recent,
        )
        self.assertGreater(decision.roi, self.policy.min_roi)
        self.assertLessEqual(decision.fair_unit_price, 7_000)
        self.assertRejected(decision, "снижение цены")

    def test_intraday_decreasing_trend_is_also_detected(self):
        sales = [
            replace(
                sale, total_price=70_000 if index < 4 else 100_000,
                sold_at=self.now - timedelta(hours=index + 1),
            )
            for index, sale in enumerate(self.sales[:8])
        ]
        decision = self.decide(sales=sales, lot=replace(self.lot, buyout_price=20_000))
        self.assertRejected(decision, "снижение цены")

    def test_single_new_low_print_caps_price_instead_of_being_discarded(self):
        old = [replace(sale, sold_at=sale.sold_at - timedelta(days=1)) for sale in self.sales]
        recent = Sale("latest-low", "item-1", 10, 50_000, self.now)
        decision = self.decide(sales=old + [recent])
        self.assertEqual(decision.fair_unit_price, 5_000)
        self.assertLess(decision.net_profit, 0)

    def test_mild_decline_lowers_target_without_hard_veto(self):
        sales = [
            replace(sale, total_price=90_000 if index < 6 else 100_000)
            for index, sale in enumerate(self.sales)
        ]
        decision = self.decide(sales=sales)
        self.assertTrue(decision.eligible, decision.reasons)
        self.assertEqual(decision.target_unit_price, 9_000)

    def test_volatility_limit_uses_robust_price_dispersion(self):
        sales = [
            replace(sale, total_price=60_000 if index % 2 else 100_000)
            for index, sale in enumerate(self.sales)
        ]
        decision = self.decide(sales=sales)
        self.assertGreater(decision.volatility, self.policy.max_volatility)
        self.assertRejected(decision, "волатильность")

    def test_quantity_liquidity_and_twenty_percent_exit_share(self):
        decision = self.decide()
        self.assertAlmostEqual(decision.daily_sales, 60)
        self.assertAlmostEqual(decision.exit_days, 5 / (60 * 0.2))

    def test_observation_window_is_at_least_a_day(self):
        sales = [replace(sale, sold_at=self.now - timedelta(minutes=1)) for sale in self.sales[:8]]
        decision = self.decide(sales=sales)
        self.assertEqual(decision.daily_sales, 80)
        self.assertEqual(decision.exit_days, 5 / 16)

    def test_slow_exit_and_low_daily_volume_reject(self):
        sales = [
            replace(
                sale, quantity=1, total_price=10_000,
                sold_at=self.now - timedelta(days=index),
            )
            for index, sale in enumerate(self.sales[:8])
        ]
        decision = self.decide(sales=sales)
        self.assertAlmostEqual(decision.daily_sales, 8 / 7)
        self.assertRejected(decision, "Недостаточная ликвидность")
        self.assertRejected(decision, "срок перепродажи")

    def test_competitors_lower_unit_target_without_inventing_supply_quantity(self):
        baseline = self.decide()
        decision = self.decide(competing_unit_prices=[12_000, 9_500.5, 9_900])
        self.assertTrue(decision.eligible, decision.reasons)
        self.assertEqual(decision.target_unit_price, 9_500)
        self.assertEqual(decision.net_profit, 13_700)
        self.assertEqual(decision.exit_days, baseline.exit_days)

    def test_integer_competitor_is_undercut_by_one(self):
        decision = self.decide(competing_unit_prices=[9_500])
        self.assertEqual(decision.target_unit_price, 9_499)

    def test_invalid_competitor_prices_are_ignored(self):
        decision = self.decide(competing_unit_prices=[0, -1, math.nan, math.inf, True])
        self.assertEqual(decision, self.decide())

    def test_unusable_competitor_price_leaves_no_valid_exit_price(self):
        decision = self.decide(competing_unit_prices=[0.5])
        self.assertEqual(decision.target_unit_price, 0)
        self.assertRejected(decision, "положительной цены перепродажи")

    def test_available_balance_aggregates_sequential_lot_selections(self):
        first = self.decide(available_balance=280_000)
        self.assertTrue(first.eligible, first.reasons)
        second = self.decide(available_balance=280_000 - self.lot.buyout_price)
        self.assertRejected(second, "денежный резерв")
        self.assertEqual(self.policy.balance, 1_000_000)

    def test_insufficient_available_cash_rejects_even_a_profitable_lot(self):
        decision = self.decide(available_balance=29_999)
        self.assertGreater(decision.net_profit, 0)
        self.assertRejected(decision, "Недостаточно доступных средств")

    def test_trade_cap_uses_configured_balance_even_when_cash_is_larger(self):
        decision = self.decide(
            lot=replace(self.lot, quantity=20, buyout_price=100_001),
            available_balance=2_000_000,
        )
        self.assertGreater(decision.roi, self.policy.min_roi)
        self.assertRejected(decision, "лимит одной сделки")

    def test_item_exposure_includes_already_owned_and_selected_inventory(self):
        self.assertTrue(self.decide(item_exposure=220_000).eligible)
        self.assertRejected(self.decide(item_exposure=220_001), "лимит вложений")

    def test_minimum_profit_and_exact_roi_threshold(self):
        exact_roi = self.decide(lot=replace(self.lot, buyout_price=40_000))
        self.assertTrue(exact_roi.eligible, exact_roi.reasons)
        self.assertEqual(exact_roi.roi, 0.15)
        below_roi = self.decide(lot=replace(self.lot, buyout_price=40_001))
        self.assertRejected(below_roi, "доходность ниже")
        policy = replace(self.policy, min_roi=0)
        exact_profit = self.decide(lot=replace(self.lot, buyout_price=45_000), policy=policy)
        self.assertTrue(exact_profit.eligible, exact_profit.reasons)
        below_profit = self.decide(lot=replace(self.lot, buyout_price=45_001), policy=policy)
        self.assertRejected(below_profit, "прибыль ниже")

    def test_stale_or_future_lot_observations_are_rejected(self):
        self.assertTrue(self.decide(observed_at=self.now - timedelta(seconds=120)).eligible)
        stale = self.decide(observed_at=self.now - timedelta(seconds=120, microseconds=1))
        self.assertRejected(stale, "Данные лота устарели")
        future = self.decide(observed_at=self.now + timedelta(microseconds=1))
        self.assertRejected(future, "датировано будущим")

    def test_expired_lot_rejected_at_exact_end_time(self):
        decision = self.decide(lot=replace(self.lot, end_time=self.now))
        self.assertRejected(decision, "Лот уже завершён")

    def test_missing_buyout_and_bad_quantity_are_safe_rejections(self):
        for price in (None, 0, -1, 0.5, True):
            with self.subTest(price=price):
                decision = self.decide(lot=replace(self.lot, buyout_price=price))
                self.assertRejected(decision, "цена выкупа")
                self.assertEqual(decision.roi, 0)
        for quantity in (0, -1, 1.5, True):
            with self.subTest(quantity=quantity):
                self.assertRejected(
                    self.decide(lot=replace(self.lot, quantity=quantity)),
                    "Количество предметов",
                )

    def test_naive_evaluation_times_reject_and_aware_offsets_normalize_to_utc(self):
        naive = self.now.replace(tzinfo=None)
        self.assertRejected(self.decide(now=naive), "часовой пояс")
        self.assertRejected(self.decide(observed_at=naive), "часовой пояс")
        self.assertRejected(self.decide(lot=replace(self.lot, end_time=naive)), "часовой пояс")
        moscow = timezone(timedelta(hours=3))
        sales = [replace(sale, sold_at=sale.sold_at.astimezone(moscow)) for sale in self.sales]
        equivalent = self.decide(
            sales=sales, now=self.now.astimezone(moscow),
            observed_at=self.now.astimezone(moscow),
        )
        self.assertEqual(equivalent, self.decide())

    def test_bad_budget_context_is_rejected(self):
        for kwargs in (
            {"available_balance": -1}, {"available_balance": True},
            {"available_balance": 1.5}, {"item_exposure": -1},
            {"item_exposure": True},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertFalse(self.decide(**kwargs).eligible)

    def test_evaluation_does_not_mutate_input_order_or_values(self):
        original = self.sales.copy()
        extra = self.lot.additional.copy()
        first = self.decide()
        second = self.decide(sales=list(reversed(self.sales)))
        self.assertEqual(first, second)
        self.assertEqual(self.sales, original)
        self.assertEqual(self.lot.additional, extra)


class PolicyValidationTests(unittest.TestCase):
    def test_invalid_policies_raise_value_error(self):
        invalid = (
            {"balance": 0}, {"balance": -1}, {"balance": True},
            {"balance": 1.5}, {"min_profit": -1}, {"min_profit": 0.5},
            {"min_sales": 7}, {"min_sales": 8.5}, {"history_days": 0},
            {"reserve_fraction": -0.1}, {"reserve_fraction": 1},
            {"max_trade_fraction": 0}, {"max_trade_fraction": 1.1},
            {"max_item_fraction": 0}, {"max_item_fraction": 1.1},
            {"fee_fraction": -0.1}, {"fee_fraction": 1},
            {"slippage_fraction": -0.1}, {"slippage_fraction": 1},
            {"fee_fraction": 0.5, "slippage_fraction": 0.5},
            {"min_roi": -1}, {"min_roi": math.inf},
            {"min_daily_sales": 0}, {"min_daily_sales": math.nan},
            {"max_history_age_hours": 0}, {"max_volatility": -1},
            {"max_exit_days": 0}, {"max_lot_age_seconds": 0},
            {"max_lot_age_seconds": math.inf}, {"max_volatility": math.nan},
            {"max_trade_fraction": "0.1"}, {"min_roi": True},
        )
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Policy(**kwargs)

    def test_valid_boundary_values(self):
        policy = Policy(
            reserve_fraction=0, max_trade_fraction=1, max_item_fraction=1,
            fee_fraction=0, slippage_fraction=0, min_profit=0,
            min_roi=0, max_volatility=0,
        )
        self.assertEqual(policy.balance, 1_000_000)


if __name__ == "__main__":
    unittest.main()
