"""Spec section 3: the user's starting numbers, reproduced exactly.

Money to 2 decimals, rates to 10 decimals, everything else to 4 decimals.
Rounding happens only here, at the display boundary.
"""
from decimal import Decimal

from core import finance as f
from core.money import round_money, round_rate, round_to
from core.starting_numbers import EXPECTED, STARTING as S

N_MONTHS = S.horizon_years * 12


def test_monthly_surplus():
    assert round_money(f.monthly_surplus(S.monthly_income, S.monthly_spending)) == EXPECTED["monthly_surplus"]


def test_savings_rate():
    rate = f.savings_rate(S.monthly_income, S.monthly_spending)
    assert round_to(rate * 100, 4) == EXPECTED["savings_rate_pct"]


def test_monthly_rate_from_annual_effective():
    assert round_rate(f.monthly_rate(S.expected_return)) == EXPECTED["monthly_rate"]


def test_monthly_rate_is_not_r_over_12():
    assert round_rate(f.monthly_rate(S.expected_return)) != round_rate(S.expected_return / 12)


def test_future_value_10_years():
    r = f.monthly_rate(S.expected_return)
    surplus = f.monthly_surplus(S.monthly_income, S.monthly_spending)
    fv = f.future_value(S.savings_today, surplus, r, N_MONTHS)
    assert round_money(fv) == EXPECTED["fv_10y"]


def test_future_value_in_todays_money():
    r = f.monthly_rate(S.expected_return)
    surplus = f.monthly_surplus(S.monthly_income, S.monthly_spending)
    fv = f.future_value(S.savings_today, surplus, r, N_MONTHS)
    assert round_money(f.real_value(fv, S.inflation, S.horizon_years)) == EXPECTED["fv_10y_real"]


def test_emergency_reserve():
    assert round_to(f.months_covered(S.savings_today, S.monthly_spending), 4) == EXPECTED["reserve_months_covered"]
    assert round_money(f.emergency_target(S.monthly_spending, S.reserve_months)) == EXPECTED["reserve_target"]


def test_doubling_time():
    assert round_to(f.doubling_time(S.expected_return), 4) == EXPECTED["doubling_years"]


def test_daily_habit_monthly():
    assert round_money(f.monthly_equivalent(S.daily_habit, "daily")) == EXPECTED["habit_monthly"]


def test_daily_habit_compounded_10_years():
    monthly = f.monthly_equivalent(S.daily_habit, "daily")
    assert round_money(f.opportunity_cost(monthly, S.expected_return, S.horizon_years)) == EXPECTED["habit_fv_10y"]


def test_habit_needs_full_precision_not_rounded_monthly():
    """Why 'keep full precision in intermediate steps' matters.

    Compounding the displayed 304.17 instead of 304.1666... gives 60792.59, not 60791.92.
    """
    rounded_first = f.opportunity_cost(Decimal("304.17"), S.expected_return, S.horizon_years)
    assert round_money(rounded_first) == Decimal("60792.59")
    assert round_money(rounded_first) != EXPECTED["habit_fv_10y"]
