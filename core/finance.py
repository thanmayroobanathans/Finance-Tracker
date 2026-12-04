"""Finance maths for PFMS. Pure functions, Decimal only, no rounding inside.

Every function runs in ``MONEY_CONTEXT`` (40 digits, ROUND_HALF_UP) and returns
full-precision Decimals. Callers round with ``round_money`` / ``round_rate`` only
when posting or displaying. The one exception is ``amortization_schedule``, whose
rows are posted payments and are therefore rounded to paise.

Conventions
* Rates are fractions: 10% a year is Decimal("0.10").
* Annual rates are *effective* annual rates. Monthly rate r = (1+R)^(1/12) - 1, never R/12.
* Deposits are made at the end of each month (ordinary annuity).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Sequence

from .money import ONE, ZERO, D, round_money, with_money_context

TWELVE = Decimal(12)
DAYS_PER_YEAR = Decimal(365)


# --------------------------------------------------------------------------- rates
@with_money_context
def monthly_rate(annual_rate) -> Decimal:
    """Effective annual rate R -> effective monthly rate r = (1+R)^(1/12) - 1."""
    R = D(annual_rate)
    if R <= -1:
        raise ValueError("annual rate must be greater than -100%")
    if R == 0:
        return ZERO
    return (ONE + R) ** (ONE / TWELVE) - ONE


@with_money_context
def real_return(annual_rate, inflation) -> Decimal:
    """Real (inflation-adjusted) return: (1+R)/(1+i) - 1."""
    R, i = D(annual_rate), D(inflation)
    if i <= -1:
        raise ValueError("inflation must be greater than -100%")
    return (ONE + R) / (ONE + i) - ONE


@with_money_context
def doubling_time(annual_rate) -> Decimal:
    """Exact years to double: ln 2 / ln(1+R)."""
    R = D(annual_rate)
    if R <= 0:
        raise ValueError("money never doubles at a zero or negative return")
    return Decimal(2).ln() / (ONE + R).ln()


# --------------------------------------------------------------------------- growth
def _check_months(n) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("number of months must be a non-negative int")
    return n


@with_money_context
def future_value(principal, monthly_deposit, r, n: int) -> Decimal:
    """FV = P(1+r)^n + C((1+r)^n - 1)/r ; when r = 0, FV = P + Cn.

    P: amount today; C: deposit at the end of each month; r: monthly rate; n: months.
    """
    P, C, r = D(principal), D(monthly_deposit), D(r)
    n = _check_months(n)
    if r == 0:
        return P + C * n
    if r <= -1:
        raise ValueError("monthly rate must be greater than -100%")
    growth = (ONE + r) ** n
    return P * growth + C * (growth - ONE) / r


@with_money_context
def real_value(amount, inflation, years) -> Decimal:
    """Value in today's money: FV / (1+i)^years."""
    i = D(inflation)
    if i <= -1:
        raise ValueError("inflation must be greater than -100%")
    return D(amount) / (ONE + i) ** D(years)


@with_money_context
def required_monthly_saving(target, principal, r, n: int) -> Decimal:
    """C = (Target - P(1+r)^n) r / ((1+r)^n - 1); when r = 0, C = (Target - P)/n.

    Returns 0 when the amount already saved will reach the target on its own.
    """
    T, P, r = D(target), D(principal), D(r)
    n = _check_months(n)
    if n == 0:
        raise ValueError("the goal date must be at least one month away")
    if r == 0:
        needed = (T - P) / n
    else:
        growth = (ONE + r) ** n
        needed = (T - P * growth) * r / (growth - ONE)
    return max(needed, ZERO)


@with_money_context
def opportunity_cost(monthly_amount, annual_rate, years: int) -> Decimal:
    """What a monthly amount would grow to if invested instead (deposits at month end)."""
    return future_value(ZERO, monthly_amount, monthly_rate(annual_rate), _check_months(years * 12))


# --------------------------------------------------------------------------- habits
FREQUENCY_TO_MONTHLY = {
    "daily": Decimal(365) / TWELVE,
    "weekly": Decimal(52) / TWELVE,
    "monthly": ONE,
    "yearly": ONE / TWELVE,
}


@with_money_context
def monthly_equivalent(amount, frequency: str = "daily") -> Decimal:
    """Daily x 365 / 12, weekly x 52 / 12, monthly x 1, yearly / 12. Unrounded."""
    try:
        factor = FREQUENCY_TO_MONTHLY[frequency]
    except KeyError:
        raise ValueError(f"unknown frequency {frequency!r}") from None
    if frequency == "daily":  # keep the spec's exact form: daily x 365 / 12
        return D(amount) * 365 / TWELVE
    return D(amount) * factor


# --------------------------------------------------------------------------- budgeting
@with_money_context
def monthly_surplus(income, spending) -> Decimal:
    return D(income) - D(spending)


@with_money_context
def savings_rate(income, spending) -> Decimal | None:
    """(income - spending) / income as a fraction. None when there was no income."""
    income = D(income)
    if income == 0:
        return None
    return (income - D(spending)) / income


@with_money_context
def emergency_target(avg_monthly_spending, months: int = 3) -> Decimal:
    return D(avg_monthly_spending) * months


@with_money_context
def months_covered(reserve, avg_monthly_spending) -> Decimal | None:
    """Reserve / average monthly spending. None when there is no spending to cover."""
    spending = D(avg_monthly_spending)
    if spending <= 0:
        return None
    return D(reserve) / spending


@with_money_context
def safe_to_spend_per_day(balance, savings, planned_bills, days_left: int) -> Decimal:
    """(balance - savings - planned bills) / days left until the next expected inflow.

    days_left is counted including today and is at least 1. A negative result is
    returned as is: it means planned bills and savings already exceed the balance.
    """
    if isinstance(days_left, bool) or not isinstance(days_left, int):
        raise TypeError("days_left must be an int")
    days = max(days_left, 1)
    return (D(balance) - D(savings) - D(planned_bills)) / days


# --------------------------------------------------------------------------- loans
@with_money_context
def emi(principal, r, n: int) -> Decimal:
    """EMI = L r (1+r)^n / ((1+r)^n - 1); when r = 0, EMI = L / n. Unrounded."""
    L, r = D(principal), D(r)
    n = _check_months(n)
    if n == 0:
        raise ValueError("loan term must be at least one month")
    if r == 0:
        return L / n
    growth = (ONE + r) ** n
    return L * r * growth / (growth - ONE)


@dataclass(frozen=True)
class AmortizationRow:
    month: int
    payment: Decimal
    interest: Decimal
    principal: Decimal
    balance: Decimal


@with_money_context
def amortization_schedule(principal, r, n: int) -> list[AmortizationRow]:
    """Month-by-month schedule, rounded to paise because these are posted payments.

    Each month: interest = round(balance x r); principal = EMI - interest.
    The last payment absorbs all rounding so the final balance is exactly 0.00.
    """
    L = round_money(principal)
    r = D(r)
    payment = round_money(emi(L, r, n))
    balance = L
    rows: list[AmortizationRow] = []
    for month in range(1, n + 1):
        interest = round_money(balance * r)
        if month == n:
            principal_part = balance
            pay = principal_part + interest
        else:
            principal_part = payment - interest
            pay = payment
        balance = balance - principal_part
        rows.append(AmortizationRow(month, pay, interest, principal_part, balance))
    assert rows[-1].balance == ZERO
    return rows


# --------------------------------------------------------------------------- XIRR
class XirrError(ValueError):
    """Raised when no IRR exists or the solver did not converge. Never a guess."""


@with_money_context
def xirr(
    cash_flows: Iterable[tuple[dt.date, object]],
    *,
    guess="0.1",
    tolerance="1e-12",
    max_newton_iterations: int = 50,
    max_bisection_iterations: int = 400,
) -> Decimal:
    """Annual IRR of dated cash flows (Actual/365), investor's view.

    Money you put in is negative, money you take out (or current value) is positive.
    Newton's method first; bisection if Newton fails; XirrError if neither works.
    """
    flows = [(d, D(a)) for d, a in cash_flows]
    if len(flows) < 2:
        raise XirrError("need at least two cash flows")
    if not any(a > 0 for _, a in flows) or not any(a < 0 for _, a in flows):
        raise XirrError("need at least one negative and one positive cash flow")
    start = min(d for d, _ in flows)
    timed = [(Decimal((d - start).days) / DAYS_PER_YEAR, a) for d, a in flows]
    tol = D(tolerance)

    def npv(rate: Decimal) -> Decimal:
        base = ONE + rate
        return sum((a / base**t for t, a in timed), ZERO)

    def d_npv(rate: Decimal) -> Decimal:
        base = ONE + rate
        return sum((-t * a / base ** (t + 1) for t, a in timed), ZERO)

    # Newton's method
    rate = D(guess)
    for _ in range(max_newton_iterations):
        if rate <= -1:
            break
        slope = d_npv(rate)
        if slope == 0:
            break
        new_rate = rate - npv(rate) / slope
        if new_rate <= -1:
            break
        if abs(new_rate - rate) < tol:
            return new_rate
        rate = new_rate

    # Bisection fallback
    lo, hi = Decimal("-0.999999999"), ONE
    f_lo, f_hi = npv(lo), npv(hi)
    while f_lo * f_hi > 0 and hi < Decimal("1e6"):
        hi *= 10
        f_hi = npv(hi)
    if f_lo * f_hi > 0:
        raise XirrError("no IRR found: NPV does not change sign between -99.9999999% and 1e8%")
    for _ in range(max_bisection_iterations):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if f_mid == 0 or (hi - lo) / 2 < tol:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    raise XirrError("XIRR did not converge")


# --------------------------------------------------------------------------- valuation (learning corner)
@with_money_context
def intrinsic_value(earnings, growth, discount, years: int, terminal_growth) -> Decimal:
    """Two-stage DCF.

    IV = sum_{t=1..N} E(1+g)^t / (1+d)^t  +  [E(1+g)^N (1+gT) / (d - gT)] / (1+d)^N
    Rejects input unless d > gT.
    """
    E, g, d, gT = D(earnings), D(growth), D(discount), D(terminal_growth)
    if isinstance(years, bool) or not isinstance(years, int) or years < 1:
        raise ValueError("years (N) must be an int of at least 1")
    if not d > gT:
        raise ValueError("discount rate d must be greater than terminal growth gT")
    if d <= -1 or g <= -1:
        raise ValueError("rates must be greater than -100%")
    explicit = sum((E * (ONE + g) ** t / (ONE + d) ** t for t in range(1, years + 1)), ZERO)
    terminal = E * (ONE + g) ** years * (ONE + gT) / (d - gT) / (ONE + d) ** years
    return explicit + terminal


@with_money_context
def margin_of_safety(intrinsic, price) -> Decimal:
    """(IV - price) / IV."""
    iv = D(intrinsic)
    if iv <= 0:
        raise ValueError("intrinsic value must be positive")
    return (iv - D(price)) / iv


__all__: Sequence[str] = [
    "AmortizationRow",
    "XirrError",
    "amortization_schedule",
    "doubling_time",
    "emergency_target",
    "emi",
    "future_value",
    "intrinsic_value",
    "margin_of_safety",
    "monthly_equivalent",
    "monthly_rate",
    "monthly_surplus",
    "months_covered",
    "opportunity_cost",
    "real_return",
    "real_value",
    "required_monthly_saving",
    "safe_to_spend_per_day",
    "savings_rate",
    "xirr",
]
