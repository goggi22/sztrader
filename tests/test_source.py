import io
import os
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from sztrader.app import number
from sztrader.source import OfficialSource, SourceError, fingerprint, lot_fingerprint, variant_key


class StubSource(OfficialSource):
    def __init__(self, responses, observations=None, **kwargs):
        super().__init__(threading.Event(), **kwargs)
        self.responses = iter(responses)
        self.observations = iter(observations) if observations is not None else None

    def _get(self, path, params):
        observed = next(self.observations) if self.observations is not None else datetime.now(timezone.utc)
        return next(self.responses), observed


def lot_row(**extra):
    now = datetime.now(timezone.utc)
    result = dict(itemId="test", amount=10, buyoutPrice=500,
                  startTime=now.isoformat(), endTime=(now + timedelta(hours=2)).isoformat(),
                  additional={"level": 3})
    result.update(extra)
    return result


def sale_row(**extra):
    result = dict(amount=10, price=1000, time=datetime.now(timezone.utc).isoformat(), additional={"level": 3})
    result.update(extra)
    return result


class SourceTests(unittest.TestCase):
    def source(self, lot=None, sale=None):
        return StubSource([{"total": 1, "lots": [lot or lot_row()]},
                           {"total": 1, "prices": [sale or sale_row()]}])

    def test_stack_total_is_not_multiplied(self):
        snapshot = self.source().fetch("RU", "test", "Test", "lot")
        self.assertEqual(snapshot.lots[0].buyout_price, 500)
        self.assertEqual(snapshot.sales[0].total_price, 1000)
        self.assertTrue(snapshot.complete)

    def test_explicit_per_unit_mode_converts_totals(self):
        snapshot = self.source().fetch("RU", "test", "Test", "unit")
        self.assertEqual(snapshot.lots[0].buyout_price, 5000)
        self.assertEqual(snapshot.sales[0].total_price, 10000)

    def test_unverified_units_block_paper_buying(self):
        snapshot = self.source().fetch("RU", "test", "Test", "unverified")
        self.assertFalse(snapshot.complete)
        self.assertIn("не подтверждена", snapshot.note)

    def test_lot_and_history_units_can_differ(self):
        snapshot = self.source().fetch("RU", "test", "Test", "lot", history_price_mode="unit")
        self.assertEqual(snapshot.lots[0].buyout_price, 500)
        self.assertEqual(snapshot.sales[0].total_price, 10000)

    def test_unverified_history_blocks_otherwise_verified_lots(self):
        snapshot = self.source().fetch("RU", "test", "Test", "lot", history_price_mode="unverified")
        self.assertFalse(snapshot.complete)

    def test_additional_metadata_is_exact_not_discarded(self):
        snapshot = self.source(sale=sale_row(additional={"level": 4})).fetch("RU", "test", "Test", "lot")
        self.assertNotEqual(snapshot.lots[0].variant, snapshot.sales[0].variant)

    def test_repeated_page_is_incomplete(self):
        page = {"total": 400, "lots": [lot_row(startPrice=i) for i in range(200)]}
        source = StubSource([page, page])
        _, _, complete, note = source._pages("RU", "test", "lots")
        self.assertFalse(complete)
        self.assertIn("повторяет", note)

    def test_missing_rows_are_incomplete(self):
        source = StubSource([{"total": 500, "lots": [lot_row()]}])
        self.assertFalse(source._pages("RU", "test", "lots")[2])

    def test_different_item_in_response_is_rejected(self):
        with self.assertRaises(SourceError):
            self.source(lot=lot_row(itemId="other")).fetch("RU", "test", "Test", "lot")

    def test_negative_prices_and_string_quantities_are_rejected(self):
        for row in (lot_row(buyoutPrice=-1), lot_row(amount="10"), lot_row(amount=True)):
            with self.subTest(row=row), self.assertRaises(SourceError):
                self.source(lot=row).fetch("RU", "test", "Test", "lot")

    def test_fingerprints_have_stable_key_order(self):
        self.assertEqual(variant_key({"a": 1, "b": 2}), variant_key({"b": 2, "a": 1}))
        self.assertNotEqual(fingerprint({"level": 1}), fingerprint({"level": 2}))


    def test_bid_updates_do_not_change_fetched_lot_identity(self):
        row = lot_row()
        original = self.source(lot=row).fetch("RU", "test", "Test", "lot").lots[0]
        for bid in (100, 200):
            with self.subTest(bid=bid):
                updated = self.source(lot=dict(row, currentPrice=bid)).fetch("RU", "test", "Test", "lot").lots[0]
                self.assertEqual(original.lot_id, updated.lot_id)

    def test_lot_identity_uses_immutable_fields(self):
        row = lot_row()
        for key, value in {
            "itemId": "other", "amount": 11, "buyoutPrice": 501,
            "startTime": "2026-01-01T00:00:00Z", "endTime": "2027-01-01T00:00:00Z",
            "additional": {"level": 4},
        }.items():
            with self.subTest(field=key):
                self.assertNotEqual(lot_fingerprint(row), lot_fingerprint(dict(row, **{key: value})))

    def test_lot_identity_ignores_optional_bid_fields(self):
        row = lot_row()
        self.assertEqual(lot_fingerprint(row), lot_fingerprint(dict(row, startPrice=100, currentPrice=200)))

    def test_snapshot_uses_oldest_lots_or_history_observation(self):
        fresh = datetime.now(timezone.utc) - timedelta(minutes=1)
        stale = fresh - timedelta(hours=12)
        for observations in ((fresh, stale), (stale, fresh)):
            with self.subTest(observations=observations):
                source = StubSource([{"total": 1, "lots": [lot_row()]},
                                     {"total": 1, "prices": [sale_row()]}], observations=observations)
                snapshot = source.fetch("RU", "test", "Test", "lot")
                self.assertEqual(snapshot.observed_at, stale)

    def test_cross_page_overlap_is_incomplete_for_lots_and_history(self):
        now = datetime.now(timezone.utc)
        for kind, key in (("lots", "lots"), ("history", "prices")):
            with self.subTest(kind=kind):
                rows = [lot_row(startTime=(now - timedelta(seconds=i)).isoformat()) if kind == "lots"
                        else sale_row(time=(now - timedelta(seconds=i)).isoformat()) for i in range(400)]
                source = StubSource([{"total": 400, key: rows[:200]},
                                     {"total": 400, key: rows[199:399]}])
                entries, _, complete, note = source._pages("RU", "test", kind)
                self.assertFalse(complete)
                self.assertIn("пересекаются", note)
                self.assertEqual(entries, rows[:200])

    def test_bid_change_on_overlapping_page_is_still_incomplete(self):
        now = datetime.now(timezone.utc)
        rows = [lot_row(startTime=(now - timedelta(seconds=i)).isoformat()) for i in range(200)]
        repeated = dict(rows[-1], currentPrice=200)
        source = StubSource([{"total": 201, "lots": rows}, {"total": 201, "lots": [repeated]},
                             {"total": 1, "prices": [sale_row()]}])
        snapshot = source.fetch("RU", "test", "Test", "lot")
        self.assertFalse(snapshot.complete)
        self.assertIn("пересекаются", snapshot.note)
        self.assertEqual(len(snapshot.lots), 200)

    def test_disjoint_pages_remain_complete_for_lots_and_history(self):
        now = datetime.now(timezone.utc)
        for kind, key in (("lots", "lots"), ("history", "prices")):
            with self.subTest(kind=kind):
                rows = [lot_row(startTime=(now - timedelta(seconds=i)).isoformat()) if kind == "lots"
                        else sale_row(time=(now - timedelta(seconds=i)).isoformat()) for i in range(201)]
                source = StubSource([{"total": 201, key: rows[:200]}, {"total": 201, key: rows[200:]}])
                entries, _, complete, note = source._pages("RU", "test", kind)
                self.assertTrue(complete)
                self.assertEqual(note, "")
                self.assertEqual(entries, rows)


class AuthTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "STALZONE_TOKEN": "environment-token", "STALZONE_CLIENT_ID": "environment-client",
            "STALZONE_CLIENT_SECRET": "environment-secret",
        }, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def request_headers(self, **credentials):
        response = io.BytesIO(b"{}")
        response.headers = {}
        opener = Mock(return_value=response)
        source = OfficialSource(threading.Event(), opener=opener, **credentials)
        source._get("/RU/auction/test/lots", {})
        request = opener.call_args.args[0]
        return {key.lower(): value for key, value in request.header_items()}

    def test_explicit_client_pair_overrides_environment_bearer(self):
        headers = self.request_headers(client_id="explicit-client", client_secret="explicit-secret")
        self.assertEqual(headers["client-id"], "explicit-client")
        self.assertEqual(headers["client-secret"], "explicit-secret")
        self.assertNotIn("authorization", headers)

    def test_explicit_bearer_overrides_environment_credentials(self):
        headers = self.request_headers(token="explicit-token")
        self.assertEqual(headers["authorization"], "Bearer explicit-token")
        self.assertNotIn("client-id", headers)
        self.assertNotIn("client-secret", headers)

    def test_partial_explicit_auth_never_uses_environment_credentials(self):
        for credentials in ({"client_id": "explicit-client"}, {"client_secret": "explicit-secret"}):
            with self.subTest(credentials=tuple(credentials)):
                opener = Mock()
                source = OfficialSource(threading.Event(), opener=opener, **credentials)
                self.assertEqual(source.token, "")
                self.assertEqual(source.client_id, credentials.get("client_id", ""))
                self.assertEqual(source.client_secret, credentials.get("client_secret", ""))
                with self.assertRaisesRegex(SourceError, "нужен"):
                    source._get("/RU/auction/test/lots", {})
                opener.assert_not_called()

    def test_environment_bearer_is_used_without_explicit_auth(self):
        headers = self.request_headers()
        self.assertEqual(headers["authorization"], "Bearer environment-token")

    def test_environment_client_pair_is_used_without_explicit_auth(self):
        os.environ.pop("STALZONE_TOKEN")
        headers = self.request_headers()
        self.assertEqual(headers["client-id"], "environment-client")
        self.assertEqual(headers["client-secret"], "environment-secret")
        self.assertNotIn("authorization", headers)


class NumberTests(unittest.TestCase):
    def test_nonfinite_inputs_raise_value_error(self):
        for value in ("nan", "NaN", "Infinity", "+inf", "-inf", "1e309", float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                number(value)

    def test_finite_localized_numbers_still_parse(self):
        for value, expected in (("1 234,5", 1234.5), ("1\u00a0234,5", 1234.5),
                                ("-0,25", -.25), ("1e3", 1000.0), (0, 0.0)):
            with self.subTest(value=value):
                self.assertEqual(number(value), expected)


if __name__ == "__main__":
    unittest.main()
