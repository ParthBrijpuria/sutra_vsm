"""Money helpers. Amounts are rupees held as Decimal with two places (paise)."""

from decimal import Decimal, InvalidOperation

PAISE = Decimal("0.01")


def to_money(value) -> Decimal:
    """Parse an amount in rupees from an int, str or Decimal.

    Floats are rejected: they can't represent paise exactly (0.1 + 0.2 != 0.3).
    """
    if isinstance(value, (bool, float)) or not isinstance(value, (int, str, Decimal)):
        raise TypeError(f"amount must be int, str or Decimal, not {type(value).__name__}")
    try:
        d = Decimal(value.strip()) if isinstance(value, str) else Decimal(value)
    except InvalidOperation:
        raise ValueError(f"not an amount: {value!r}") from None
    if not d.is_finite():
        raise ValueError(f"not an amount: {value!r}")
    if d != d.quantize(PAISE):
        raise ValueError(f"more than two decimal places: {value!r}")
    return d.quantize(PAISE)


def format_inr(amount) -> str:
    return f"₹{to_money(amount):,.2f}"
