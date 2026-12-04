"""Seed a demo user built on the spec's starting numbers.

    python manage.py seed_demo                  # user 'demo', random password printed once
    python manage.py seed_demo --password ...   # choose the password
    python manage.py seed_demo --reset          # delete the demo user first, then re-seed
    python manage.py seed_demo --today 2026-12-04

History it creates (dates relative to today):
* Last month: 1500.00 pocket money in, 10% (150.00) saved first, 1200.00 spent.
  So last month's savings rate is 20.0000%.
* This month: another 1500.00 in, 150.00 saved, a few days of spending, and a
  pizza bill split three ways that friends owe you 400.00 for.
* Savings today: 200.00 opening + 150.00 + 150.00 = 500.00, which covers
  500 / 1200 = 0.4167 months against a 3-month target of 3600.00.
"""
import datetime as dt
import secrets
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from core import ledger
from core import models as m
from core.dashboard import add_months, month_start
from core.provision import provision_user
from core.starting_numbers import STARTING

# (category, amount, paid from, how many days starting on day 2) -> totals 1200.00
LAST_MONTH_SPENDING = [
    ("Canteen", "25.00", "UPI", 16),       # 400.00
    ("Snacks", "10.00", "Cash", 20),       # 200.00
    ("Travel", "40.00", "Cash", 3),        # 120.00
    ("Recharge", "199.00", "UPI", 1),      # 199.00
    ("Subscriptions", "59.00", "UPI", 1),  #  59.00
    ("Stationery", "42.00", "Cash", 1),    #  42.00
    ("Outings", "180.00", "UPI", 1),       # 180.00
]


class Command(BaseCommand):
    help = "Create a demo user with the spec's starting numbers and a month of history."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo")
        parser.add_argument("--password", default=None)
        parser.add_argument("--reset", action="store_true", help="Delete this user first")
        parser.add_argument("--today", type=dt.date.fromisoformat, default=None, help="YYYY-MM-DD")

    @transaction.atomic
    def handle(self, *args, username, password, reset, today, **options):
        User = get_user_model()
        if reset:
            User.objects.filter(username=username).delete()
        if User.objects.filter(username=username).exists():
            self.stdout.write(f"User '{username}' already exists; use --reset to recreate it.")
            return

        today = today or dt.date.today()
        generated = password is None
        password = password or secrets.token_urlsafe(12)
        user = User.objects.create_user(username=username, password=password)
        provision_user(
            user,
            savings_share=Decimal("0.10"),
            expected_return=STARTING.expected_return,
            inflation=STARTING.inflation,
            horizon_years=STARTING.horizon_years,
            reserve_months=STARTING.reserve_months,
        )
        self._history(user, today)

        assert ledger.trial_balance(user) == 0, "trial balance does not net to zero"
        self.stdout.write(self.style.SUCCESS(f"Seeded user '{username}'."))
        if generated:
            self.stdout.write(f"Password (shown once): {password}")

    def _history(self, user, today):
        acct = {a.name: a for a in m.Account.objects.filter(user=user)}
        cat = {c.name: c for c in m.Category.objects.filter(user=user, kind=m.CategoryKind.EXPENSE)}
        this_month = month_start(today)
        last_month = add_months(this_month, -1)
        next_month = add_months(this_month, 1)

        def spend(day, category, amount, paid_from):
            ledger.record_expense(user, amount=amount, category=cat[category], paid_from=acct[paid_from],
                                  occurred_on=day, source=m.TransactionSource.SEED)

        # Savings brought in before you started using the app.
        ledger.post(
            user, occurred_on=last_month, kind=m.TransactionKind.OPENING, description="Opening balance: savings",
            source=m.TransactionSource.SEED,
            lines=[(acct["Savings"], Decimal("200.00")), (acct["Opening balances"], Decimal("-200.00"))],
        )

        # Last month
        ledger.record_inflow(user, amount=STARTING.monthly_income, source=m.InflowSource.POCKET_MONEY,
                             into=acct["UPI"], received_on=last_month, next_expected_on=this_month)
        ledger.transfer(user, amount="400.00", from_account=acct["UPI"], to_account=acct["Cash"],
                        occurred_on=last_month + dt.timedelta(days=1), note="ATM")
        for category, amount, paid_from, days in LAST_MONTH_SPENDING:
            for k in range(days):
                spend(last_month + dt.timedelta(days=1 + k), category, amount, paid_from)

        # This month, up to today
        ledger.record_inflow(user, amount=STARTING.monthly_income, source=m.InflowSource.POCKET_MONEY,
                             into=acct["UPI"], received_on=this_month, next_expected_on=next_month)
        ledger.transfer(user, amount="300.00", from_account=acct["UPI"], to_account=acct["Cash"],
                        occurred_on=this_month, note="ATM")
        for k in range(min(today.day, 12)):
            day = this_month + dt.timedelta(days=k)
            spend(day, "Canteen", "25.00", "UPI")
            spend(day, "Snacks", "10.00", "Cash")
        arun, _ = m.Friend.objects.get_or_create(user=user, name="Arun")
        divya, _ = m.Friend.objects.get_or_create(user=user, name="Divya")
        ledger.record_split(
            user, description="Pizza night", total="600.00", my_share="200.00",
            friends_shares={arun: "200.00", divya: "200.00"}, paid_from=acct["UPI"], category=cat["Outings"],
            occurred_on=max(this_month, today - dt.timedelta(days=1)),
        )

        m.Habit.objects.create(user=user, name="Chai and snacks", amount=STARTING.daily_habit,
                               frequency=m.HabitFrequency.DAILY, category=cat["Snacks"])
        m.Habit.objects.create(user=user, name="Music app", kind=m.HabitKind.SUBSCRIPTION, amount=Decimal("59.00"),
                               frequency=m.HabitFrequency.MONTHLY, category=cat["Subscriptions"])
