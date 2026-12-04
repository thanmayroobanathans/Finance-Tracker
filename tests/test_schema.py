"""Database tests (PostgreSQL). Deferred constraints are checked on demand with
SET CONSTRAINTS ALL IMMEDIATE, because pytest-django wraps each test in a
transaction that never commits."""
import datetime as dt
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.models import Sum

from core import models as m

pytestmark = pytest.mark.django_db

REQUIRED_TABLES = {
    "users", "accounts", "categories", "transactions", "transaction_lines", "inflows", "budgets",
    "friends", "splits", "split_shares", "debts", "habits", "holdings", "goals",
    "networth_snapshots", "rules", "audit_log",
}


def check_deferred():
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(username="asha", password="a-long-test-password")


@pytest.fixture
def accounts(user):
    cash = m.Account.objects.create(user=user, name="Cash", kind="asset", role="cash")
    canteen = m.Account.objects.create(user=user, name="Spending: Canteen", kind="expense", role="expense")
    return cash, canteen


def new_txn(user, **kw):
    return m.Transaction.objects.create(user=user, occurred_on=dt.date(2026, 12, 4), kind="expense", **kw)


def test_required_tables_exist():
    assert REQUIRED_TABLES <= set(connection.introspection.table_names())


def test_money_column_is_bigint_paise():
    with connection.cursor() as cur:
        cols = {c.name: c for c in connection.introspection.get_table_description(cur, "transaction_lines")}
    assert "amount_paise" in cols and "amount" not in cols
    with connection.cursor() as cur:
        cur.execute(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_name='transaction_lines' AND column_name='amount_paise'"
        )
        assert cur.fetchone()[0] == "bigint"


def test_balanced_transaction_round_trips_exactly(user, accounts):
    cash, canteen = accounts
    t = new_txn(user, description="Canteen lunch")
    m.TransactionLine.objects.create(transaction=t, account=canteen, amount=Decimal("10.00"))
    m.TransactionLine.objects.create(transaction=t, account=cash, amount=Decimal("-10.00"))
    check_deferred()
    with connection.cursor() as cur:
        cur.execute("SELECT amount_paise FROM transaction_lines WHERE account_id=%s", [canteen.id])
        assert cur.fetchone()[0] == 1000
    line = m.TransactionLine.objects.get(account=canteen)
    assert line.amount == Decimal("10.00") and isinstance(line.amount, Decimal)
    assert m.TransactionLine.objects.filter(transaction=t).aggregate(s=Sum("amount"))["s"] == Decimal("0.00")
    assert m.TransactionLine.objects.filter(amount__gte=Decimal("9.99")).count() == 1


def test_unbalanced_transaction_is_rejected(user, accounts):
    cash, canteen = accounts
    t = new_txn(user)
    with pytest.raises(IntegrityError, match="Unbalanced"):
        with transaction.atomic():
            m.TransactionLine.objects.create(transaction=t, account=canteen, amount=Decimal("10.00"))
            m.TransactionLine.objects.create(transaction=t, account=cash, amount=Decimal("-9.99"))
            check_deferred()


def test_deleting_one_leg_is_rejected(user, accounts):
    cash, canteen = accounts
    t = new_txn(user)
    m.TransactionLine.objects.create(transaction=t, account=canteen, amount=Decimal("10.00"))
    m.TransactionLine.objects.create(transaction=t, account=cash, amount=Decimal("-10.00"))
    check_deferred()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            m.TransactionLine.objects.filter(account=cash).delete()
            check_deferred()


def test_account_of_another_user_is_rejected(user, accounts, django_user_model):
    cash, _ = accounts
    other = django_user_model.objects.create_user(username="ravi", password="another-long-password")
    their_food = m.Account.objects.create(user=other, name="Food", kind="expense", role="expense")
    t = new_txn(user)
    with pytest.raises(IntegrityError, match="another user"):
        with transaction.atomic():
            m.TransactionLine.objects.create(transaction=t, account=their_food, amount=Decimal("5.00"))
            m.TransactionLine.objects.create(transaction=t, account=cash, amount=Decimal("-5.00"))
            check_deferred()


def test_zero_line_is_rejected(user, accounts):
    cash, _ = accounts
    t = new_txn(user)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            m.TransactionLine.objects.create(transaction=t, account=cash, amount=Decimal("0.00"))


def test_float_and_sub_paisa_refused_on_save(user, accounts):
    cash, canteen = accounts
    t = new_txn(user)
    with pytest.raises(TypeError):
        m.TransactionLine.objects.create(transaction=t, account=canteen, amount=10.5)
    with pytest.raises(ValueError):
        m.TransactionLine.objects.create(transaction=t, account=canteen, amount=Decimal("10.005"))


def test_networth_snapshot_must_add_up(user):
    ok = dict(cash=Decimal("200.00"), savings=Decimal("500.00"), investments=Decimal("0.00"),
              owed_to_me=Decimal("50.00"), i_owe=Decimal("20.00"))
    m.NetworthSnapshot.objects.create(user=user, month=dt.date(2026, 11, 1), net_worth=Decimal("730.00"), **ok)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            m.NetworthSnapshot.objects.create(user=user, month=dt.date(2026, 12, 1), net_worth=Decimal("731.00"), **ok)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            m.NetworthSnapshot.objects.create(user=user, month=dt.date(2026, 12, 15), net_worth=Decimal("730.00"), **ok)


def test_one_my_share_per_split(user):
    s = m.Split.objects.create(user=user, description="Pizza", occurred_on=dt.date(2026, 12, 4), total=Decimal("300.00"))
    m.SplitShare.objects.create(split=s, friend=None, amount=Decimal("100.00"))
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            m.SplitShare.objects.create(split=s, friend=None, amount=Decimal("100.00"))


def test_seed_demo_trial_balance_and_settings():
    call_command("seed_demo", password="seed-test-password-123")
    u = m.User.objects.get(username="demo")
    check_deferred()
    assert u.password.startswith("argon2")
    total = m.TransactionLine.objects.filter(transaction__user=u).aggregate(s=Sum("amount"))["s"]
    assert total == Decimal("0.00")
    savings = m.Account.objects.get(user=u, role="savings")
    assert m.TransactionLine.objects.filter(account=savings).aggregate(s=Sum("amount"))["s"] == Decimal("500.00")
    quick = list(m.Category.objects.filter(user=u, kind="expense", is_quick_add=True).values_list("name", flat=True))
    assert quick == ["Canteen", "Snacks", "Travel", "Recharge", "Stationery", "Subscriptions", "Outings", "Other"]
    s = u.pfms_settings
    assert (s.expected_return, s.inflation, s.horizon_years) == (Decimal("0.1000000000"), Decimal("0.0600000000"), 10)
    assert m.Habit.objects.get(user=u, frequency="daily").amount == Decimal("10.00")


def test_seed_demo_reset_recreates():
    call_command("seed_demo", password="seed-test-password-123")
    first = m.Transaction.objects.filter(user__username="demo").count()
    call_command("seed_demo", password="seed-test-password-456", reset=True)
    check_deferred()
    assert m.User.objects.filter(username="demo").count() == 1
    assert m.Transaction.objects.filter(user__username="demo").count() == first
