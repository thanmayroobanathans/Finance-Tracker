"""Finance additions for the Artha module. All maths is delegated to core.finance (already tested)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db.models import Sum

from core import dashboard, ledger, models as m
from core import finance as f
from core.money import ZERO, round_money

LESSONS = [
    ("Pay yourself first", "Save before you spend, not after. Decide your share when money arrives; live on the rest. A fixed share beats a good intention every time."),
    ("The reserve comes before returns", "Three months of spending in a boring account buys you calm. Without it, a single surprise turns an investment into a forced sale."),
    ("Compounding needs time, not talent", "₹300 a month at 10% for 40 years is far more than 4× the amount of ₹300 for 10 years. The early rupees do the heaviest lifting, so start small and start now."),
    ("Real returns, not headline returns", "If inflation runs at 6% and an account pays 6%, you stand still. The number that matters is return minus inflation."),
    ("Prefer simple, low-cost funds", "A broad index fund charges a fraction of what many actively managed funds do. Costs compound against you exactly as returns compound for you."),
    ("Circle of competence", "Invest only in what you can explain in two sentences. If you cannot, the price is someone else's opinion, not your analysis."),
    ("Margin of safety", "Buy only when the price is well below your honest estimate of value. The gap is protection for the errors you will certainly make."),
    ("Mr Market is a moody partner", "Prices swing with mood, not always with value. You may ignore him on bad days and use him on good ones. Never let him instruct you."),
    ("Avoid debt for wants", "Borrowing at 24% for a phone is a guaranteed 24% loss. Few investments beat it, so pay such debts off first."),
    ("Skill is the first asset", "At 18, your best investment is the ability to earn. A well-chosen course, project or internship can out-compound any fund for years."),
]


def category_spend(user, start: dt.date, end: dt.date):
    rows = (
        ledger.posted_lines(user)
        .filter(account__kind=m.AccountKind.EXPENSE, transaction__occurred_on__range=(start, end))
        .values("account__name").annotate(total=Sum("amount")).order_by("-total")
    )
    out = []
    for r in rows:
        name = r["account__name"].replace("Spending: ", "")
        out.append((name, r["total"] or ZERO))
    return out


def envelope_rows(user, on: dt.date):
    start, end = dashboard.month_start(on), dashboard.month_end(on)
    spent = dict(category_spend(user, start, end))
    budgets = m.Budget.objects.filter(user=user, period=m.BudgetPeriod.MONTH, starts_on=start, is_one_off=False).select_related("category")
    rows = []
    for b in budgets:
        s = spent.get(b.category.name, ZERO) if b.category else ZERO
        rows.append({"budget": b, "spent": s, "left": b.amount - s, "over": s > b.amount})
    return rows


def set_envelope(user, category: m.Category, amount, on: dt.date):
    start, end = dashboard.month_start(on), dashboard.month_end(on)
    amount = round_money(amount)
    obj, _ = m.Budget.objects.update_or_create(
        user=user, category=category, period=m.BudgetPeriod.MONTH, starts_on=start, is_one_off=False,
        defaults={"ends_on": end, "amount": amount},
    )
    return obj


def plan_split(income: Decimal, save_share: Decimal) -> dict:
    """Buffett-style: savings come off the top; the rest is split into needs and wants about 2:1."""
    income = Decimal(income)
    save = round_money(income * Decimal(save_share))
    rest = income - save
    needs = round_money(rest * Decimal("0.65"))
    return {"save": save, "needs": needs, "wants": rest - needs}


def projection(*, start_amount, monthly, annual_return, inflation, years):
    """Year-by-year balance, nominal and in today's money. Uses finance.future_value (tested)."""
    r = f.monthly_rate(annual_return)
    rows = []
    for y in range(0, years + 1):
        nominal = f.future_value(start_amount, monthly, r, y * 12)
        real = f.real_value(nominal, inflation, y)
        put_in = Decimal(start_amount) + Decimal(monthly) * y * 12
        rows.append({"year": y, "nominal": nominal, "real": real, "contributed": put_in})
    return rows
