import datetime as dt
from decimal import Decimal

import pytest

from core import finance as f
from core.money import ZERO, round_money, round_rate, round_to


# ---------------------------------------------------------------- growth
def test_future_value_zero_rate_is_p_plus_cn():
    assert f.future_value("500", "300", 0, 120) == Decimal("36500")
    assert f.monthly_rate("0") == 0


def test_future_value_zero_months_is_principal():
    assert f.future_value("500", "300", f.monthly_rate("0.1"), 0) == Decimal("500")


def test_future_value_rejects_float_and_bad_months():
    with pytest.raises(TypeError):
        f.future_value(500.0, "300", 0, 12)
    with pytest.raises(ValueError):
        f.future_value("500", "300", 0, -1)


def test_real_return():
    assert round_rate(f.real_return("0.10", "0.06")) == Decimal("0.0377358491")


def test_required_monthly_saving_round_trip():
    r = f.monthly_rate("0.06")
    c = f.required_monthly_saving("20000", "500", r, 24)
    assert round_money(f.future_value("500", c, r, 24)) == Decimal("20000.00")


def test_required_monthly_saving_zero_rate():
    assert f.required_monthly_saving("20000", "500", 0, 24) == Decimal("812.5")


def test_required_monthly_saving_already_enough():
    assert f.required_monthly_saving("1000", "5000", f.monthly_rate("0.1"), 12) == ZERO


def test_opportunity_cost_horizons_increase():
    m = f.monthly_equivalent("10", "daily")
    values = [f.opportunity_cost(m, "0.10", y) for y in (5, 10, 20)]
    assert values == sorted(values)
    assert round_money(values[1]) == Decimal("60791.92")


@pytest.mark.parametrize(
    "amount, freq, expected",
    [("10", "daily", "304.17"), ("70", "weekly", "303.33"), ("149", "monthly", "149.00"), ("1499", "yearly", "124.92")],
)
def test_monthly_equivalent(amount, freq, expected):
    assert round_money(f.monthly_equivalent(amount, freq)) == Decimal(expected)


# ---------------------------------------------------------------- budgeting
def test_savings_rate_without_income_is_none():
    assert f.savings_rate("0", "100") is None


def test_months_covered_without_spending_is_none():
    assert f.months_covered("500", "0") is None


def test_safe_to_spend_per_day():
    assert f.safe_to_spend_per_day("1500", "150", "300", 15) == Decimal("70")
    assert f.safe_to_spend_per_day("100", "0", "0", 0) == Decimal("100")  # due today: 1 day
    assert f.safe_to_spend_per_day("100", "50", "100", 5) == Decimal("-10")  # honest, not clamped


# ---------------------------------------------------------------- loans
def test_emi_textbook_case():
    assert round_money(f.emi("1000", "0.01", 12)) == Decimal("88.85")


def test_emi_zero_rate():
    assert f.emi("12000", 0, 12) == Decimal("1000")


@pytest.mark.parametrize("principal, annual, months", [("1000", "0.1268250301", 12), ("15000", "0.36", 6), ("999.99", "0.18", 7), ("5000", "0", 3)])
def test_amortization_ends_at_exactly_zero(principal, annual, months):
    r = f.monthly_rate(annual)
    rows = f.amortization_schedule(principal, r, months)
    assert len(rows) == months
    assert rows[-1].balance == Decimal("0.00")
    assert sum(row.principal for row in rows) == round_money(principal)
    for row in rows:
        assert row.payment == row.interest + row.principal
        assert row.payment == round_money(row.payment)  # every posted amount is whole paise
    # only the last payment may differ from the rounded EMI
    assert {row.payment for row in rows[:-1]} <= {round_money(f.emi(principal, r, months))}


# ---------------------------------------------------------------- XIRR
def test_xirr_one_year_ten_percent():
    flows = [(dt.date(2025, 1, 1), "-1000"), (dt.date(2026, 1, 1), "1100")]
    assert round_rate(f.xirr(flows)) == Decimal("0.1000000000")


def test_xirr_bisection_fallback_gives_same_answer():
    flows = [(dt.date(2025, 1, 1), "-1000"), (dt.date(2026, 1, 1), "1100")]
    assert round_rate(f.xirr(flows, max_newton_iterations=0)) == Decimal("0.1000000000")


def test_xirr_monthly_sip_has_zero_npv():
    flows = [(dt.date(2025, m, 5), "-500") for m in range(1, 13)] + [(dt.date(2026, 1, 5), "6400")]
    rate = f.xirr(flows)
    start = flows[0][0]
    npv = sum(Decimal(a) / (1 + rate) ** (Decimal((d - start).days) / 365) for d, a in flows)
    assert abs(npv) < Decimal("1e-6")
    assert Decimal("0.10") < rate < Decimal("0.15")


def test_xirr_reports_no_solution_instead_of_guessing():
    with pytest.raises(f.XirrError):
        f.xirr([(dt.date(2025, 1, 1), "-100"), (dt.date(2026, 1, 1), "-50")])
    # -100, +250, -170 a year apart has no real IRR (negative discriminant)
    no_root = [(dt.date(2025, 1, 1), "-100"), (dt.date(2026, 1, 1), "250"), (dt.date(2027, 1, 1), "-170")]
    with pytest.raises(f.XirrError):
        f.xirr(no_root)


# ---------------------------------------------------------------- valuation
def test_intrinsic_value_hand_worked():
    # explicit: 10*1.1/1.1 = 10 ; terminal: 10*1.1*1.05/(0.10-0.05)/1.1 = 210 ; IV = 220
    assert f.intrinsic_value("10", "0.10", "0.10", 1, "0.05") == Decimal("220")
    assert f.margin_of_safety("220", "176") == Decimal("0.2")


def test_intrinsic_value_requires_d_greater_than_gt():
    with pytest.raises(ValueError):
        f.intrinsic_value("10", "0.1", "0.05", 5, "0.05")
    with pytest.raises(ValueError):
        f.intrinsic_value("10", "0.1", "0.04", 5, "0.05")


def test_doubling_time_needs_positive_return():
    with pytest.raises(ValueError):
        f.doubling_time("0")
    assert round_to(f.doubling_time("0.10"), 4) == Decimal("7.2725")
