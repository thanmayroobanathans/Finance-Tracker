"""Ledger service and dashboard numbers, including the seeded starting numbers."""
import datetime as dt
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import connection

from core import dashboard, ledger
from core import models as m
from core.dashboard import add_months, month_end, month_start
from core.money import round_money, round_to
from core.provision import provision_user

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 12, 4)


def check_deferred():
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.fixture
def user(django_user_model):
    u = django_user_model.objects.create_user(username="asha", password="a-long-test-password")
    provision_user(u)
    return u


def acct(user, name):
    return m.Account.objects.get(user=user, name=name)


def cat(user, name):
    return m.Category.objects.get(user=user, name=name)


def test_expense_moves_money_and_balances(user):
    t = ledger.record_expense(user, amount="10", category=cat(user, "Canteen"), paid_from=acct(user, "Cash"),
                              occurred_on=TODAY)
    check_deferred()
    bal = ledger.balances(user)
    assert bal[acct(user, "Cash").id] == Decimal("-10.00")
    assert bal[cat(user, "Canteen").account_id] == Decimal("10.00")
    assert ledger.trial_balance(user) == 0
    assert t.lines.count() == 2


def test_amount_rounded_half_up_at_posting(user):
    ledger.record_expense(user, amount="10.005", category=cat(user, "Snacks"), paid_from=acct(user, "Cash"),
                          occurred_on=TODAY)
    assert ledger.spending_between(user, TODAY, TODAY) == Decimal("10.01")


def test_refuses_zero_negative_and_float(user):
    for bad in ("0", "-5"):
        with pytest.raises(ledger.LedgerError):
            ledger.record_expense(user, amount=bad, category=cat(user, "Snacks"), paid_from=acct(user, "Cash"))
    with pytest.raises(TypeError):
        ledger.record_expense(user, amount=5.5, category=cat(user, "Snacks"), paid_from=acct(user, "Cash"))


def test_post_refuses_unbalanced_and_foreign_accounts(user, django_user_model):
    with pytest.raises(ledger.LedgerError):
        ledger.post(user, occurred_on=TODAY, kind="adjustment",
                    lines=[(acct(user, "Cash"), "10"), (acct(user, "UPI"), "-9.99")])
    other = django_user_model.objects.create_user(username="ravi", password="another-long-password")
    provision_user(other)
    with pytest.raises(ledger.LedgerError):
        ledger.post(user, occurred_on=TODAY, kind="transfer",
                    lines=[(acct(other, "Cash"), "10"), (acct(user, "UPI"), "-10")])


def test_inflow_pays_yourself_first(user):
    result = ledger.record_inflow(user, amount="1500", source=m.InflowSource.STIPEND, into=acct(user, "UPI"),
                                  received_on=TODAY, savings_share=Decimal("0.10"))
    check_deferred()
    bal = ledger.balances(user)
    assert result.saved == Decimal("150.00")
    assert bal[acct(user, "UPI").id] == Decimal("1350.00")
    assert bal[acct(user, "Savings").id] == Decimal("150.00")
    assert ledger.income_between(user, TODAY, TODAY) == Decimal("1500.00")
    assert result.inflow.savings_amount == Decimal("150.00")


def test_inflow_savings_share_rounds_to_paise(user):
    result = ledger.record_inflow(user, amount="333", source=m.InflowSource.GIFT, into=acct(user, "Cash"),
                                  received_on=TODAY, savings_share=Decimal("0.125"))
    assert result.saved == Decimal("41.63")  # 41.625 half-up


def test_void_removes_from_balances_and_is_audited(user):
    t = ledger.record_expense(user, amount="50", category=cat(user, "Outings"), paid_from=acct(user, "UPI"),
                              occurred_on=TODAY)
    ledger.void(user, t, reason="typo")
    assert ledger.spending_between(user, TODAY, TODAY) == 0
    log = m.AuditLog.objects.get(transaction_ref=t.pk)
    assert log.action == "void" and log.before["status"] == "posted" and log.after["status"] == "void"
    with pytest.raises(ledger.LedgerError):
        ledger.void(user, t)


def test_voiding_inflow_also_voids_its_saving(user):
    result = ledger.record_inflow(user, amount="1000", source=m.InflowSource.GIFT, into=acct(user, "UPI"),
                                  received_on=TODAY, savings_share=Decimal("0.2"))
    ledger.void(user, result.inflow.transaction)
    result.inflow.savings_transaction.refresh_from_db()
    assert result.inflow.savings_transaction.status == "void"
    assert ledger.balances(user).get(acct(user, "Savings").id, 0) == 0


def test_edit_expense_writes_before_and_after(user):
    t = ledger.record_expense(user, amount="30", category=cat(user, "Canteen"), paid_from=acct(user, "Cash"),
                              occurred_on=TODAY)
    ledger.edit_expense(user, t, amount="35", category=cat(user, "Snacks"), paid_from=acct(user, "UPI"),
                        occurred_on=TODAY, description="Samosa")
    check_deferred()
    log = m.AuditLog.objects.get(transaction_ref=t.pk, action="edit")
    assert {"account": "Spending: Canteen", "amount": "30.00"} in log.before["lines"]
    assert {"account": "Spending: Snacks", "amount": "35.00"} in log.after["lines"]
    assert ledger.trial_balance(user) == 0


def test_split_records_my_share_and_iou(user):
    arun = m.Friend.objects.create(user=user, name="Arun")
    ledger.record_split(user, description="Pizza", total="600", my_share="200", friends_shares={arun: "400"},
                        paid_from=acct(user, "UPI"), category=cat(user, "Outings"), occurred_on=TODAY)
    check_deferred()
    assert ledger.spending_between(user, TODAY, TODAY) == Decimal("200.00")
    assert ledger.balances(user)[acct(user, "Friends (owed by/to)").id] == Decimal("400.00")
    assert dashboard.friend_balances(user) == [(arun, Decimal("400.00"))]
    with pytest.raises(ledger.LedgerError):
        ledger.record_split(user, description="x", total="100", my_share="50", friends_shares={arun: "40"},
                            paid_from=acct(user, "UPI"), category=cat(user, "Outings"))


def test_month_helpers():
    assert add_months(dt.date(2026, 12, 4), 1) == dt.date(2027, 1, 1)
    assert add_months(dt.date(2026, 1, 31), -1) == dt.date(2025, 12, 1)
    assert month_end(dt.date(2028, 2, 3)) == dt.date(2028, 2, 29)


# ---------------------------------------------------------------- the seeded starting numbers on screen
@pytest.fixture
def demo():
    call_command("seed_demo", password="seed-test-password-123", today=TODAY)
    return m.User.objects.get(username="demo")


def test_seed_reproduces_starting_numbers(demo):
    check_deferred()
    last = add_months(month_start(TODAY), -1)
    month_in = ledger.income_between(demo, last, month_end(last))
    month_spent = ledger.spending_between(demo, last, month_end(last))
    assert (month_in, month_spent) == (Decimal("1500.00"), Decimal("1200.00"))
    assert round_to((month_in - month_spent) / month_in * 100, 4) == Decimal("20.0000")

    n = dashboard.home_numbers(demo, TODAY)
    assert n.reserve == Decimal("500.00")
    assert n.avg_spending == Decimal("1200.00") and n.avg_months_used == 1
    assert round_to(n.months_covered, 4) == Decimal("0.4167")
    assert round_money(n.reserve_target) == Decimal("3600.00")
    assert not n.reserve_funded
    assert n.net_iou == Decimal("400.00")
    assert ledger.trial_balance(demo) == 0


def test_home_numbers_safe_to_spend(demo):
    n = dashboard.home_numbers(demo, TODAY)
    # next pocket money expected on 1 Jan; from 4 Dec that is 28 days
    assert n.next_inflow_on == dt.date(2027, 1, 1) and not n.next_inflow_estimated
    assert n.days_left == 28
    assert round_money(n.safe_per_day) == round_money(n.spendable_start_of_day / 28) == Decimal("28.39")
    assert n.spent_today == Decimal("35.00")  # canteen 25 + snacks 10
    assert n.net_worth == n.spendable + n.reserve + n.net_iou


def test_habit_rows_match_spec(demo):
    rows = {r["habit"].name: r for r in dashboard.habit_rows(demo)}
    chai = rows["Chai and snacks"]
    assert round_money(chai["monthly"]) == Decimal("304.17")
    ten_years = next(nominal for years, nominal, _ in chai["growth"] if years == 10)
    assert round_money(ten_years) == Decimal("60791.92")
