from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.core.exceptions import AppError


def money(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def number(value: Decimal) -> int | float:
    """250.00 -> 250 and 250.50 -> 250.5 in JSON."""
    return int(value) if value == value.to_integral_value() else float(value)


def order_total(items, total: float | None) -> Decimal:
    """Items with prices decide the total; otherwise the request must give it."""
    if all(i.price is not None for i in items):
        computed = sum((money(i.price) * i.quantity for i in items), Decimal("0"))
        if total is not None and money(total) != computed:
            raise AppError(422, "TOTAL_MISMATCH", f"total should be {computed}")
        return computed
    if total is None:
        raise AppError(422, "TOTAL_REQUIRED", "Give total, or a price on every item")
    return money(total)


def device_time(ts: datetime) -> datetime:
    ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    if ts > datetime.now(timezone.utc) + timedelta(seconds=60):
        raise AppError(422, "TIMESTAMP_IN_FUTURE", "timestamp is in the future")
    return ts
