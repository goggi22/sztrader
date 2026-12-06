"""Pure, conservative resale decisions; all monetary inputs are stack totals.

``Sale`` represents an actual completed SOLD trade, never an asking price. The
source adapter must establish that status. Currency is integer game currency;
unit estimates use Decimal, and proceeds are rounded down once per stack.
Aware timestamps are normalized to UTC. No market data or budgets are mutated.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
from math import inf


__all__ = ["Sale", "Lot", "Policy", "Decision", "evaluate"]

_ZERO = Decimal(0)
_ONE = Decimal(1)
_DEMAND_SHARE = Decimal("0.2")
_PRICE_QUANTILE = Decimal("0.35")
_DOWNTURN_RATIO = Decimal("0.85")


@dataclass(frozen=True)
class Sale:
    sale_id: str
    item_id: str
    quantity: int
    total_price: int
    sold_at: datetime
    variant: str = ""


@dataclass(frozen=True)
class Lot:
    lot_id: str
    item_id: str
    name: str
    quantity: int
    buyout_price: int
    end_time: datetime
    variant: str = ""
    additional: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Policy:
    balance: int = 1_000_000
    reserve_fraction: float = 0.25
    max_trade_fraction: float = 0.1
    max_item_fraction: float = 0.25
    fee_fraction: float = 0.05
    slippage_fraction: float = 0.03
    min_roi: float = 0.15
    min_profit: int = 1_000
    min_sales: int = 8
    min_daily_sales: float = 2.0
    history_days: int = 7
    max_history_age_hours: float = 24.0
    max_volatility: float = 0.35
    max_exit_days: float = 2.0
    max_lot_age_seconds: float = 120.0

    def __post_init__(self) -> None:
        for name, minimum in (
            ("balance", 1),
            ("min_profit", 0),
            ("min_sales", 8),
            ("history_days", 1),
        ):
            value = getattr(self, name)
            if not _integer(value) or value < minimum:
                raise ValueError(f"{name}: требуется целое число не меньше {minimum}.")

        bounds = {
            "reserve_fraction": (False, True),
            "max_trade_fraction": (True, False),
            "max_item_fraction": (True, False),
            "fee_fraction": (False, True),
            "slippage_fraction": (False, True),
        }
        for name, (positive, below_one) in bounds.items():
            value = _number(getattr(self, name), name)
            if value < 0 or (positive and value == 0):
                raise ValueError(f"{name}: доля вне допустимого диапазона.")
            if value > 1 or (below_one and value == 1):
                raise ValueError(f"{name}: доля вне допустимого диапазона.")

        if _number(self.fee_fraction) + _number(self.slippage_fraction) >= 1:
            raise ValueError("Сумма комиссии и проскальзывания должна быть меньше 1.")

        for name in ("min_roi", "max_volatility"):
            if _number(getattr(self, name), name) < 0:
                raise ValueError(f"{name}: требуется неотрицательное число.")
        for name in (
            "min_daily_sales",
            "max_history_age_hours",
            "max_exit_days",
            "max_lot_age_seconds",
        ):
            if _number(getattr(self, name), name) <= 0:
                raise ValueError(f"{name}: требуется положительное число.")


@dataclass(frozen=True)
class Decision:
    eligible: bool
    reasons: tuple[str, ...]
    fair_unit_price: float
    target_unit_price: int
    net_profit: int
    roi: float
    daily_sales: float
    exit_days: float
    volatility: float
    score: float
    sample_count: int


@dataclass(frozen=True)
class _Trade:
    sale_id: str
    quantity: int
    unit_price: Decimal
    sold_at: datetime


def _integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value: object, name: str = "значение") -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"{name}: требуется конечное число.")
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(f"{name}: требуется конечное число.") from error
    if not result.is_finite():
        raise ValueError(f"{name}: требуется конечное число.")
    return result


def _utc(value: object) -> datetime | None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        return None
    return value.astimezone(UTC)


def _days(duration: timedelta) -> Decimal:
    microseconds = (
        (duration.days * 86_400 + duration.seconds) * 1_000_000
        + duration.microseconds
    )
    return Decimal(microseconds) / Decimal(86_400_000_000)


def _quantile(values: list[Decimal], fraction: Decimal) -> Decimal:
    ordered = sorted(values)
    position = Decimal(len(ordered) - 1) * fraction
    index = int(position)
    remainder = position - index
    if index == len(ordered) - 1:
        return ordered[index]
    return ordered[index] + (ordered[index + 1] - ordered[index]) * remainder


def _empty(reasons: list[str]) -> Decision:
    return Decision(False, tuple(reasons), 0.0, 0, 0, 0.0, 0.0, inf, 0.0, 0.0, 0)


def _history(lot: Lot, sales: list[Sale], policy: Policy, now: datetime) -> list[_Trade]:
    cutoff = now - timedelta(days=policy.history_days)
    distinct: dict[str, _Trade] = {}
    conflicts: set[str] = set()
    for sale in sales:
        if not isinstance(sale, Sale):
            continue
        sold_at = _utc(sale.sold_at)
        if (
            sale.item_id != lot.item_id
            or sale.variant != lot.variant
            or not isinstance(sale.sale_id, str)
            or not sale.sale_id.strip()
            or not _integer(sale.quantity)
            or sale.quantity <= 0
            or not _integer(sale.total_price)
            or sale.total_price <= 0
            or sold_at is None
            or not cutoff <= sold_at <= now
        ):
            continue
        trade = _Trade(
            sale.sale_id,
            sale.quantity,
            Decimal(sale.total_price) / sale.quantity,
            sold_at,
        )
        if trade.sale_id in conflicts:
            continue
        previous = distinct.get(trade.sale_id)
        if previous is not None and previous != trade:
            # Ambiguous identities must not select prices by input ordering.
            del distinct[trade.sale_id]
            conflicts.add(trade.sale_id)
        else:
            distinct[trade.sale_id] = trade
    return sorted(distinct.values(), key=lambda trade: (trade.sold_at, trade.sale_id))


def _remove_high_outliers(trades: list[_Trade]) -> list[_Trade]:
    prices = [trade.unit_price for trade in trades]
    median = _quantile(prices, Decimal("0.5"))
    mad = _quantile([abs(price - median) for price in prices], Decimal("0.5"))
    upper = median + max(median * Decimal("0.5"), mad * 6)
    # Low prints remain visible: they can be the first evidence of a downturn.
    return [trade for trade in trades if trade.unit_price <= upper]


def _price_estimate(trades: list[_Trade], now: datetime) -> tuple[Decimal, Decimal, bool]:
    prices = [trade.unit_price for trade in trades]
    median = _quantile(prices, Decimal("0.5"))
    mad = _quantile([abs(price - median) for price in prices], Decimal("0.5"))
    volatility = mad * Decimal("1.4826") / median
    fair = _quantile(prices, _PRICE_QUANTILE)

    boundary = now - timedelta(days=1)
    recent = [trade for trade in trades if trade.sold_at >= boundary]
    previous = [trade for trade in trades if trade.sold_at < boundary]
    if recent:
        fair = min(fair, _quantile([trade.unit_price for trade in recent], _PRICE_QUANTILE))

    if len(recent) < 3 or len(previous) < 3:
        midpoint = len(trades) // 2
        if (
            midpoint >= 3
            and len(trades) - midpoint >= 3
            and trades[midpoint - 1].sold_at < trades[midpoint].sold_at
        ):
            previous, recent = trades[:midpoint], trades[midpoint:]

    downturn = False
    if len(recent) >= 3 and len(previous) >= 3:
        recent_prices = [trade.unit_price for trade in recent]
        previous_prices = [trade.unit_price for trade in previous]
        recent_median = _quantile(recent_prices, Decimal("0.5"))
        previous_median = _quantile(previous_prices, Decimal("0.5"))
        fair = min(fair, _quantile(recent_prices, _PRICE_QUANTILE))
        downturn = recent_median < previous_median * _DOWNTURN_RATIO
    return fair, volatility, downturn


def _target_price(fair: Decimal, competing_unit_prices: list[float] | None) -> int:
    target = int(fair.to_integral_value(rounding=ROUND_FLOOR))
    for price in competing_unit_prices or ():
        try:
            competitor = _number(price)
        except ValueError:
            continue
        if competitor > 0:
            undercut = int(competitor.to_integral_value(rounding=ROUND_CEILING)) - 1
            target = min(target, undercut)
    return max(0, target)


def _budget_reasons(
    lot: Lot, policy: Policy, available_balance: int, item_exposure: int
) -> list[str]:
    reasons = []
    cost = Decimal(lot.buyout_price)
    balance = Decimal(policy.balance)
    if cost > balance * _number(policy.max_trade_fraction):
        reasons.append("Стоимость лота превышает лимит одной сделки.")
    if cost + item_exposure > balance * _number(policy.max_item_fraction):
        reasons.append("Превышен лимит вложений в один предмет.")
    if cost > available_balance:
        reasons.append("Недостаточно доступных средств для покупки.")
    if available_balance - cost < balance * _number(policy.reserve_fraction):
        reasons.append("После покупки нарушается обязательный денежный резерв.")
    return reasons


def evaluate(
    lot: Lot,
    sales: list[Sale],
    policy: Policy,
    *,
    now: datetime,
    observed_at: datetime,
    available_balance: int | None = None,
    item_exposure: int = 0,
    competing_unit_prices: list[float] | None = None,
) -> Decision:
    """Evaluate one lot without spending money or reserving a budget.

    ``available_balance`` is uncommitted cash after earlier selections;
    ``item_exposure`` includes owned and selected inventory of this item across variants.
    Both risk caps and the cash reserve use the configured total ``balance``.
    Sale identities must be stable. Conflicting duplicate identities are excluded.

    Eight clean distinct trades are the minimum (Policy may require more). A
    35th-percentile per-trade price is capped by recent prices; a median fall of
    more than 15% vetoes a purchase. Volatility is scaled MAD / median. Daily
    quantity uses at least a full day and caps each trade at 3x median quantity.
    Only 20% of that demand is assumed accessible to the proposed stack. Rival
    prices lower the target; they cannot supply unknown competing quantities.
    """
    current = _utc(now)
    observation = _utc(observed_at)
    end = _utc(lot.end_time)
    invalid = []
    if current is None:
        invalid.append("Текущее время должно содержать часовой пояс.")
    if observation is None:
        invalid.append("Время наблюдения лота должно содержать часовой пояс.")
    if end is None:
        invalid.append("Время завершения лота должно содержать часовой пояс.")
    if not isinstance(lot.item_id, str) or not lot.item_id.strip():
        invalid.append("Не указан идентификатор предмета.")
    if not isinstance(lot.variant, str):
        invalid.append("Вариант предмета должен быть строкой.")
    if not _integer(lot.quantity) or lot.quantity <= 0:
        invalid.append("Количество предметов в лоте должно быть положительным целым числом.")
    if not _integer(lot.buyout_price) or lot.buyout_price <= 0:
        invalid.append("У лота отсутствует положительная цена выкупа.")
    cash = policy.balance if available_balance is None else available_balance
    if not _integer(cash) or cash < 0:
        invalid.append("Доступный баланс должен быть неотрицательным целым числом.")
    if not _integer(item_exposure) or item_exposure < 0:
        invalid.append("Вложения в предмет должны быть неотрицательным целым числом.")
    if invalid:
        return _empty(invalid)

    reasons = []
    if end <= current:
        reasons.append("Лот уже завершён.")
    observation_age_seconds = _days(current - observation) * 86_400
    if observation_age_seconds < 0:
        reasons.append("Наблюдение лота датировано будущим.")
    elif observation_age_seconds > _number(policy.max_lot_age_seconds):
        reasons.append("Данные лота устарели.")
    reasons.extend(_budget_reasons(lot, policy, cash, item_exposure))

    history = _history(lot, sales, policy, current)
    trades = _remove_high_outliers(history) if history else []
    count = len(trades)
    if count < policy.min_sales:
        reasons.append(
            f"Недостаточно подтверждённых продаж: {count}, требуется {policy.min_sales}."
        )
    if not trades:
        return _empty(reasons)

    age_hours = _days(current - trades[-1].sold_at) * 24
    if age_hours > _number(policy.max_history_age_hours):
        reasons.append("История продаж устарела.")
    fair, volatility, downturn = _price_estimate(trades, current)
    if downturn:
        reasons.append("Наблюдается снижение цены: свежие продажи дешевле предыдущих.")
    if volatility > _number(policy.max_volatility):
        reasons.append("Слишком высокая волатильность цен.")

    quantity_cap = _quantile(
        [Decimal(trade.quantity) for trade in trades], Decimal("0.5")
    ) * 3
    quantity = sum((min(Decimal(trade.quantity), quantity_cap) for trade in trades), _ZERO)
    # Even an excluded high-price print cannot shorten the known observation span.
    observed_days = max(_ONE, _days(current - history[0].sold_at))
    daily_sales = quantity / observed_days
    exit_days = Decimal(lot.quantity) / (daily_sales * _DEMAND_SHARE)
    if daily_sales < _number(policy.min_daily_sales):
        reasons.append("Недостаточная ликвидность: мало проданных предметов в сутки.")
    if exit_days > _number(policy.max_exit_days):
        reasons.append("Расчётный срок перепродажи превышает лимит.")

    target = _target_price(fair, competing_unit_prices)
    if target <= 0:
        reasons.append("Расчётная цена не оставляет положительной цены перепродажи.")
    gross = Decimal(target) * lot.quantity
    net_fraction = _ONE - _number(policy.fee_fraction) - _number(policy.slippage_fraction)
    proceeds = int((gross * net_fraction).to_integral_value(rounding=ROUND_FLOOR))
    profit = proceeds - lot.buyout_price
    roi = Decimal(profit) / lot.buyout_price
    if profit < policy.min_profit:
        reasons.append("Расчётная прибыль ниже минимальной.")
    if roi < _number(policy.min_roi):
        reasons.append("Расчётная доходность ниже минимальной.")

    score = _ZERO
    if not reasons:
        score = (
            Decimal(profit)
            * min(roi, _ONE)
            / max(exit_days, Decimal("0.25"))
            / (_ONE + volatility)
        )
    return Decision(
        eligible=not reasons,
        reasons=tuple(reasons),
        fair_unit_price=float(fair),
        target_unit_price=target,
        net_profit=profit,
        roi=float(roi),
        daily_sales=float(daily_sales),
        exit_days=float(exit_days),
        volatility=float(volatility),
        score=float(score),
        sample_count=count,
    )
