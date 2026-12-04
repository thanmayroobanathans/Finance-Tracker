"""Numbers for the first screen and the habits page. Read-only; full precision until display."""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Min, Sum

from . import finance as f
from . import ledger
from . import models as m
from .money import ZERO, D, with_money_context


def month_start(d: dt.date) -> dt.date:
    return d.replace(day=1)


def month_end(d: dt.date) -> dt.date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def add_months(d: dt.date, k: int) -> dt.date:
    index = d.year * 12 + (d.month - 1) + k
    return dt.date(index // 12, index % 12 + 1, 1)


def first_activity(user) -> dt.date | None:
    return (
        m.Transaction.objects.filter(user=user, status=m.TransactionStatus.POSTED)
        .exclude(kind=m.TransactionKind.OPENING)
        .aggregate(d=Min("occurred_on"))["d"]
    )


@with_money_context
def avg_monthly_spending(user, today: dt.date, lookback: int) -> tuple[Decimal | None, int]:
    """Average spending over the last ``lookback`` complete months that have any history.

    Returns (average, months used). (None, 0) when there is no complete month yet.
    """
    first = first_activity(user)
    if first is None:
        return None, 0
    this_month = month_start(today)
    months = [add_months(this_month, -k) for k in range(1, lookback + 1)]
    months = [mo for mo in months if mo >= month_start(first)]
    if not months:
        return None, 0
    total = sum((ledger.spending_between(user, mo, month_end(mo)) for mo in months), ZERO)
    return total / len(months), len(months)


def next_inflow_date(user, today: dt.date) -> tuple[dt.date, bool]:
    """(date, is_estimate). Uses the latest inflow's expected next date, else the 1st of next month."""
    latest = (
        m.Inflow.objects.filter(user=user, transaction__status=m.TransactionStatus.POSTED)
        .order_by("-received_on", "-id")
        .first()
    )
    if latest and latest.next_expected_on and latest.next_expected_on > today:
        return latest.next_expected_on, False
    return add_months(today, 1), True


@dataclass
class HomeNumbers:
    today: dt.date
    spendable: Decimal
    planned_bills: Decimal
    pending_savings: Decimal
    next_inflow_on: dt.date
    next_inflow_estimated: bool
    days_left: int
    safe_per_day: Decimal
    spent_today: Decimal
    month_in: Decimal
    month_spent: Decimal
    month_savings_rate: Decimal | None
    reserve: Decimal
    avg_spending: Decimal | None
    avg_months_used: int
    months_covered: Decimal | None
    reserve_target: Decimal | None
    reserve_funded: bool
    net_iou: Decimal
    net_worth: Decimal

    @property
    def spendable_start_of_day(self) -> Decimal:
        return self.spendable + self.spent_today

    @property
    def safe_left_today(self) -> Decimal:
        return self.safe_per_day - self.spent_today


@with_money_context
def home_numbers(user, today: dt.date) -> HomeNumbers:
    settings = user.pfms_settings
    bal = ledger.balances(user)
    accounts = {a.id: a for a in m.Account.objects.filter(user=user)}

    def by_roles(*roles):
        return sum((v for k, v in bal.items() if accounts[k].role in roles), ZERO)

    spendable = by_roles(*ledger.SPENDABLE_ROLES)
    planned_bills = ZERO  # bills arrive with budgets (Stage 3)
    pending_savings = ZERO  # the savings share is moved out the moment money arrives
    next_on, estimated = next_inflow_date(user, today)
    days_left = max((next_on - today).days, 1)
    spent_today_total = ledger.spending_between(user, today, today)
    # Safe-to-spend is fixed at the start of the day, so today's spending is added back.
    safe = f.safe_to_spend_per_day(spendable + spent_today_total, pending_savings, planned_bills, days_left)

    start = month_start(today)
    month_in = ledger.income_between(user, start, today)
    month_spent = ledger.spending_between(user, start, today)

    reserve = by_roles(m.AccountRole.SAVINGS)
    avg, used = avg_monthly_spending(user, today, settings.reserve_lookback_months)
    covered = f.months_covered(reserve, avg) if avg is not None else None
    target = f.emergency_target(avg, settings.reserve_months) if avg is not None else None

    net_worth = sum(
        (v for k, v in bal.items() if accounts[k].kind in (m.AccountKind.ASSET, m.AccountKind.LIABILITY)), ZERO
    )
    return HomeNumbers(
        today=today, spendable=spendable, planned_bills=planned_bills, pending_savings=pending_savings,
        next_inflow_on=next_on, next_inflow_estimated=estimated, days_left=days_left,
        safe_per_day=safe, spent_today=spent_today_total,
        month_in=month_in, month_spent=month_spent, month_savings_rate=f.savings_rate(month_in, month_spent),
        reserve=reserve, avg_spending=avg, avg_months_used=used, months_covered=covered,
        reserve_target=target, reserve_funded=target is not None and reserve >= target,
        net_iou=by_roles(m.AccountRole.FRIENDS), net_worth=net_worth,
    )


# --------------------------------------------------------------------------- habits and purchases
HORIZONS = (5, 10, 20)


@with_money_context
def growth_table(monthly_amount=None, lump_sum=None, *, annual_return, inflation):
    """For each horizon: (years, nominal, in today's money)."""
    r = f.monthly_rate(annual_return)
    rows = []
    for years in HORIZONS:
        if lump_sum is not None:
            nominal = f.future_value(lump_sum, ZERO, r, years * 12)
        else:
            nominal = f.future_value(ZERO, monthly_amount, r, years * 12)
        rows.append((years, nominal, f.real_value(nominal, inflation, years)))
    return rows


@with_money_context
def habit_rows(user):
    s = user.pfms_settings
    rows = []
    for habit in m.Habit.objects.filter(user=user, is_active=True):
        monthly = f.monthly_equivalent(habit.amount, habit.frequency)
        rows.append({
            "habit": habit,
            "monthly": monthly,
            "yearly": monthly * 12,
            "growth": growth_table(monthly, annual_return=s.expected_return, inflation=s.inflation),
        })
    return rows


def friend_balances(user):
    """Per friend: what they owe me (positive) or I owe them (negative), from splits and settlements."""
    posted = m.TransactionStatus.POSTED
    owed = dict(
        m.SplitShare.objects.filter(
            split__user=user, split__paid_by__isnull=True, friend__isnull=False,
            split__transaction__status=posted,
        ).values_list("friend_id").annotate(t=Sum("amount"))
    )
    i_owe = dict(
        m.SplitShare.objects.filter(
            split__user=user, split__paid_by__isnull=False, friend__isnull=True,
            split__transaction__status=posted,
        ).values_list("split__paid_by_id").annotate(t=Sum("amount"))
    )
    settled = dict(
        m.Settlement.objects.filter(user=user, transaction__status=posted)
        .values_list("friend_id").annotate(t=Sum("amount"))
    )
    result = []
    for friend in m.Friend.objects.filter(user=user, is_archived=False):
        net = D(owed.get(friend.id, ZERO)) - D(i_owe.get(friend.id, ZERO)) - D(settled.get(friend.id, ZERO))
        result.append((friend, net))
    return result
