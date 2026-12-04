"""Money and rate primitives for PFMS.

Rules (from the spec, section 1):
* No binary floating point anywhere near money. Floats are rejected with TypeError.
* Money is stored as integer paise; in Python it is a ``decimal.Decimal`` of rupees.
* All arithmetic runs in an explicit decimal context with ROUND_HALF_UP.
* Full precision is kept in intermediate steps. Rounding to 2 decimals happens only
  when a value is posted (``round_money`` / ``to_paise``) or displayed (``fmt_inr``).
"""
from __future__ import annotations

import functools
from decimal import (
    ROUND_HALF_UP,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)

# 40 significant digits is far more than any rupee amount needs, so intermediate
# results (rates raised to the 240th power, long sums) never lose meaningful precision.
MONEY_CONTEXT = Context(
    prec=40,
    rounding=ROUND_HALF_UP,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)

ZERO = Decimal("0")
ONE = Decimal("1")
PAISA = Decimal("0.01")
CURRENCY = "INR"


def money_context():
    """Context manager: ``with money_context(): ...``"""
    return localcontext(MONEY_CONTEXT)


def with_money_context(fn):
    """Decorator that runs a function inside MONEY_CONTEXT."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with localcontext(MONEY_CONTEXT):
            return fn(*args, **kwargs)

    return wrapper


def D(value) -> Decimal:
    """Convert to Decimal, refusing floats.

    Accepts Decimal, int, or a string such as "1,500.00" or "₹10".
    """
    if isinstance(value, bool):
        raise TypeError("bool is not a money or rate value")
    if isinstance(value, float):
        raise TypeError(
            "float is not allowed for money or rates; pass a str or Decimal, e.g. D('10.50')"
        )
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("₹", "").replace("INR", "").strip()
        try:
            with localcontext(MONEY_CONTEXT):
                result = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {value!r}") from exc
    else:
        raise TypeError(f"cannot convert {type(value).__name__} to Decimal")
    if not result.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    return result


def round_to(value, places: int) -> Decimal:
    """Round half-up to ``places`` decimals."""
    with localcontext(MONEY_CONTEXT):
        return D(value).quantize(ONE.scaleb(-places), rounding=ROUND_HALF_UP)


def round_money(value) -> Decimal:
    """Round half-up to whole paise. Use only at posting or display time."""
    return round_to(value, 2)


def round_rate(value, places: int = 10) -> Decimal:
    """Round a rate (a fraction such as 0.0079741404) half-up; 10 places by default."""
    return round_to(value, places)


def to_paise(value) -> int:
    """Rupees (Decimal/str/int) -> integer paise.

    Strict: a value with sub-paisa precision raises ValueError instead of being
    rounded silently. Round explicitly with ``round_money`` when posting.
    """
    amount = D(value)
    with localcontext(MONEY_CONTEXT):
        quantized = amount.quantize(PAISA)
        if quantized != amount:
            raise ValueError(
                f"{amount} has more than 2 decimal places; round it with round_money() when posting"
            )
        return int(quantized.scaleb(2))


def from_paise(paise: int) -> Decimal:
    """Integer paise -> Decimal rupees with exactly 2 decimals."""
    if isinstance(paise, bool) or not isinstance(paise, int):
        raise TypeError("paise must be an int")
    return Decimal(paise).scaleb(-2)


def _group_indian(digits: str) -> str:
    """'12345678' -> '1,23,45,678' (Indian lakh/crore grouping)."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def fmt_inr(value, symbol: bool = True) -> str:
    """Display format: '₹1,23,456.78', '-₹10.00'. Rounds half-up to paise."""
    amount = round_money(value)
    sign = "-" if amount < 0 else ""
    whole, frac = f"{abs(amount):.2f}".split(".")
    return f"{sign}{'₹' if symbol else ''}{_group_indian(whole)}.{frac}"


def fmt_pct(fraction, places: int = 4) -> str:
    """0.2 -> '20.0000%'."""
    with localcontext(MONEY_CONTEXT):
        return f"{round_to(D(fraction) * 100, places)}%"
