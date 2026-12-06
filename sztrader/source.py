from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sztrader.strategy import Lot, Sale


class SourceError(Exception):
    pass


class Cancelled(SourceError):
    pass


def timestamp(value):
    result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("API timestamp has no timezone")
    return result.astimezone(timezone.utc)


def positive_int(value, *, zero=False):
    if isinstance(value, bool) or not isinstance(value, int) or value < (0 if zero else 1):
        raise ValueError("Invalid auction integer")
    return value


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def lot_fingerprint(row):
    """The API has no lot ID; identical immutable fields can still share a fingerprint."""
    identity = {key: row[key] for key in ("itemId", "startTime", "endTime", "amount", "buyoutPrice")}
    identity["additional"] = row.get("additional", {})
    return fingerprint(identity)


def variant_key(additional):
    if not isinstance(additional, dict):
        raise ValueError("Invalid additional metadata")
    return fingerprint(additional)


@dataclass(frozen=True)
class Snapshot:
    item_id: str
    name: str
    lots: list[Lot]
    sales: list[Sale]
    observed_at: datetime
    complete: bool
    note: str = ""


class OfficialSource:
    BASE = "https://eapi.stalzone.com"

    def __init__(self, stop: threading.Event, *, token="", client_id="", client_secret="",
                 request_interval=2.0, max_pages=10, opener=None):
        self.stop = stop
        if token or client_id or client_secret:
            self.token, self.client_id, self.client_secret = token, client_id, client_secret
        else:
            self.token = os.environ.get("STALZONE_TOKEN", "")
            self.client_id = os.environ.get("STALZONE_CLIENT_ID", "")
            self.client_secret = os.environ.get("STALZONE_CLIENT_SECRET", "")
        self.interval = max(1.5, request_interval)
        self.max_pages = max_pages
        self.next_request = 0.0
        self.opener = opener or urllib.request.urlopen

    def _wait(self, seconds):
        if self.stop.wait(max(0.0, seconds)):
            raise Cancelled("Сканирование остановлено")

    def _get(self, path, params):
        if not self.token and not (self.client_id and self.client_secret):
            raise SourceError("Для реальных данных нужен STALZONE_TOKEN либо Client ID + Client Secret")
        headers = {"Accept": "application/json", "User-Agent": "SZTrader/0.1"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        else:
            headers.update({"Client-Id": self.client_id, "Client-Secret": self.client_secret})
        url = self.BASE + path + "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers=headers)
        for attempt in range(3):
            self._wait(self.next_request - time.monotonic())
            self.next_request = time.monotonic() + self.interval
            try:
                with self.opener(request, timeout=20) as response:
                    data = response.read(8_000_001)
                    if len(data) > 8_000_000:
                        raise SourceError("Ответ API превышает лимит 8 МБ")
                    age = float(response.headers.get("Age", "0"))
                    if not math.isfinite(age) or age < 0:
                        raise SourceError("Некорректный возраст кеша API")
                    observed = datetime.now(timezone.utc) - timedelta(seconds=age)
                    payload = json.loads(data)
                    if not isinstance(payload, dict):
                        raise SourceError("Неожиданный формат ответа API")
                    return payload, observed
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    raise SourceError(f"HTTP {exc.code}: проверь доступ приложения к API") from None
                if exc.code == 404:
                    raise SourceError("Предмет или регион отсутствует в API") from None
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise SourceError(f"API вернул HTTP {exc.code}") from None
                retry = exc.headers.get("Retry-After", "")
                try:
                    delay = float(retry)
                except ValueError:
                    delay = 5 * (attempt + 1)
                if not math.isfinite(delay) or delay < 0 or delay > 30:
                    raise SourceError("API требует паузу: повтори сканирование позже") from None
                self._wait(delay)
            except (OSError, ValueError) as exc:
                raise SourceError(f"Не удалось прочитать API: {type(exc).__name__}") from None
        raise SourceError("API временно недоступен")

    def _pages(self, region, item_id, kind, cutoff=None):
        key = "lots" if kind == "lots" else "prices"
        path = f"/{urllib.parse.quote(region, safe='')}/auction/{urllib.parse.quote(item_id, safe='')}/{kind}"
        result, page_hashes, record_hashes = [], set(), set()
        observed = datetime.now(timezone.utc)
        initial_total = None
        for page in range(self.max_pages):
            params = {"offset": page * 200, "limit": 200, "additional": "true"}
            if kind == "lots":
                params.update(sort="buyout_price", order="asc")
            payload, page_observed = self._get(path, params)
            observed = min(observed, page_observed)
            entries = payload.get(key)
            total = payload.get("total")
            if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
                raise SourceError("Некорректная страница аукциона")
            positive_int(total, zero=True)
            if initial_total is None:
                initial_total = total
            elif total != initial_total:
                return result, observed, False, "Число записей изменилось при пагинации"
            page_hash = fingerprint(entries)
            if entries and page_hash in page_hashes:
                return result, observed, False, "API повторяет страницу: выборка неполная"
            current_hashes = {lot_fingerprint(entry) if kind == "lots" else fingerprint(entry)
                              for entry in entries}
            if record_hashes.intersection(current_hashes):
                return result, observed, False, "Страницы API пересекаются: выборка неполная"
            page_hashes.add(page_hash)
            record_hashes.update(current_hashes)
            result.extend(entries)
            if page * 200 + len(entries) >= total:
                return result, observed, True, ""
            if len(entries) < 200:
                return result, observed, False, "API вернул неполную страницу"
            if cutoff and entries and timestamp(entries[-1]["time"]) < cutoff:
                return result, observed, True, ""
        return result, observed, False, "Достигнут лимит страниц; покупать по этой выборке нельзя"

    def fetch(self, region, item_id, name, price_mode, history_days=7, history_price_mode=None):
        history_price_mode = price_mode if history_price_mode is None else history_price_mode
        if any(mode not in ("unverified", "lot", "unit") for mode in (price_mode, history_price_mode)):
            raise SourceError("Неизвестная единица цены")
        try:
            raw_lots, observed, lots_ok, lots_note = self._pages(region, item_id, "lots")
            raw_sales, sales_observed, sales_ok, sales_note = self._pages(
                region, item_id, "history", datetime.now(timezone.utc) - timedelta(days=history_days))
            observed = min(observed, sales_observed)
            lots = []
            for row in raw_lots:
                quantity = positive_int(row["amount"])
                buyout = positive_int(row["buyoutPrice"], zero=True)
                additional = row.get("additional", {})
                if row.get("itemId") != item_id:
                    raise ValueError("Mismatched itemId")
                total = buyout * quantity if price_mode == "unit" else buyout
                lots.append(Lot(lot_fingerprint(row), item_id, name, quantity, total,
                                timestamp(row["endTime"]), variant_key(additional), additional))
            sales = []
            for row in raw_sales:
                quantity = positive_int(row["amount"])
                price = positive_int(row["price"])
                total = price * quantity if history_price_mode == "unit" else price
                sales.append(Sale(fingerprint({"item_id": item_id, **row}), item_id,
                                  quantity, total, timestamp(row["time"]),
                                  variant_key(row.get("additional", {}))))
            note = "; ".join(s for s in (lots_note, sales_note) if s)
            verified_units = "unverified" not in (price_mode, history_price_mode)
            if not verified_units:
                note = (note + "; " if note else "") + "Единица цены не подтверждена: расчёт предварительный"
            return Snapshot(item_id, name, lots, sales, observed,
                            lots_ok and sales_ok and verified_units, note)
        except (KeyError, TypeError, ValueError, OverflowError):
            raise SourceError("Данные API не прошли проверку схемы") from None


def demo_snapshots():
    now = datetime.now(timezone.utc)
    output = []
    examples = [
        ("demo-med", "ДЕМО · Аптечки", 20, 12_000, 1_000, 210),
        ("demo-ammo", "ДЕМО · Патроны", 100, 18_000, 300, 210),
        ("demo-illiquid", "ДЕМО · Редкий сувенир", 1, 15_000, 40_000, 3),
        ("demo-overpriced", "ДЕМО · Дорогой лот", 10, 80_000, 1_000, 210),
    ]
    for item_id, name, quantity, cost, unit, count in examples:
        sales = [Sale(f"{item_id}-sale-{i}", item_id, 10,
                      int(unit * (1 + ((i % 7) - 3) / 100)) * 10,
                      now - timedelta(hours=i * (160 / max(1, count - 1)) + .1))
                 for i in range(count)]
        lot = Lot(item_id + "-lot", item_id, name, quantity, cost,
                  now + timedelta(hours=4))
        output.append(Snapshot(item_id, name, [lot], sales, now, True, "Синтетические данные"))
    return output
