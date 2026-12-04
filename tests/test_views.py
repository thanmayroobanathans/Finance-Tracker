"""The website: every page renders, quick add posts in one request, nothing leaks between users."""
import datetime as dt
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.urls import reverse

from core import ledger
from core import models as m

pytestmark = pytest.mark.django_db

PAGES = ["home", "quick_add", "money_in", "transfer", "transactions", "accounts", "friends", "habits", "settings"]


@pytest.fixture
def demo(client):
    call_command("seed_demo", password="seed-test-password-123")
    user = m.User.objects.get(username="demo")
    client.force_login(user)
    return user


@pytest.mark.parametrize("name", PAGES)
def test_pages_need_login(client, name):
    response = client.get(reverse(name))
    assert response.status_code == 302 and reverse("login") in response["Location"]


@pytest.mark.parametrize("name", PAGES)
def test_pages_render(client, demo, name):
    response = client.get(reverse(name))
    assert response.status_code == 200
    assert b'data-theme="system"' in response.content


def test_home_shows_the_five_numbers(client, demo):
    html = client.get(reverse("home")).content.decode()
    for label in ("Safe to spend today", "Savings rate this month", "Emergency reserve", "Friends (net)", "Net worth"):
        assert label in html
    assert "0.42 months" in html
    assert "₹500.00 of ₹3,600.00" in html
    assert "+₹400.00" in html
    assert "+ Add a spend" in html


def test_quick_add_is_one_request(client, demo):
    canteen = m.Category.objects.get(user=demo, name="Canteen")
    cash = m.Account.objects.get(user=demo, name="Cash")
    before = m.Transaction.objects.filter(user=demo).count()
    response = client.post(reverse("quick_add"), {"amount": "10", "category": canteen.pk, "paid_from": cash.pk})
    assert response.status_code == 302 and response["Location"] == reverse("home")
    assert m.Transaction.objects.filter(user=demo).count() == before + 1
    home = client.get(reverse("home")).content.decode()
    assert "₹10.00 Canteen from Cash." in home and "Undo" in home


def test_undo_voids_the_last_spend(client, demo):
    canteen = m.Category.objects.get(user=demo, name="Canteen")
    cash = m.Account.objects.get(user=demo, name="Cash")
    client.post(reverse("quick_add"), {"amount": "77", "category": canteen.pk, "paid_from": cash.pk})
    txn = m.Transaction.objects.filter(user=demo).order_by("-id").first()
    client.post(reverse("undo_last"))
    txn.refresh_from_db()
    assert txn.status == "void"


def test_big_spend_shows_opportunity_cost(client, demo):
    outings = m.Category.objects.get(user=demo, name="Outings")
    upi = m.Account.objects.get(user=demo, name="UPI")
    client.post(reverse("quick_add"), {"amount": "600", "category": outings.pk, "paid_from": upi.pk})
    html = client.get(reverse("home")).content.decode()
    assert "would grow to" in html and "in 10 years" in html


def test_quick_add_rejects_missing_amount(client, demo):
    canteen = m.Category.objects.get(user=demo, name="Canteen")
    response = client.post(reverse("quick_add"), {"amount": "", "category": canteen.pk})
    assert response.status_code == 200


def test_money_in_saves_first(client, demo):
    upi = m.Account.objects.get(user=demo, name="UPI")
    savings = m.Account.objects.get(user=demo, role="savings")
    before = ledger.balances(demo)[savings.id]
    response = client.post(reverse("money_in"), {
        "amount": "500", "source": "freelance", "into": upi.pk, "received_on": "2026-12-04",
        "next_expected_on": "2027-01-01", "savings_pct": "20",
    })
    assert response.status_code == 302
    assert ledger.balances(demo)[savings.id] - before == Decimal("100.00")


def test_cannot_open_another_users_transaction(client, demo, django_user_model):
    other = django_user_model.objects.create_user(username="ravi", password="another-long-password")
    client.force_login(other)
    client.get(reverse("home"))  # provisions ravi
    txn = m.Transaction.objects.filter(user=demo).first()
    assert client.get(reverse("transaction_edit", args=[txn.pk])).status_code == 404
    assert client.post(reverse("transaction_void", args=[txn.pk])).status_code == 404


def test_edit_and_history(client, demo):
    txn = m.Transaction.objects.filter(user=demo, kind="expense").first()
    snacks = m.Category.objects.get(user=demo, name="Snacks")
    cash = m.Account.objects.get(user=demo, name="Cash")
    response = client.post(reverse("transaction_edit", args=[txn.pk]), {
        "amount": "12.50", "category": snacks.pk, "paid_from": cash.pk, "occurred_on": txn.occurred_on.isoformat(),
        "description": "Vada",
    })
    assert response.status_code == 302
    page = client.get(reverse("transaction_edit", args=[txn.pk])).content.decode()
    assert "Edit history" in page and "₹12.50" in page


def test_split_and_settle(client, demo):
    upi = m.Account.objects.get(user=demo, name="UPI")
    outings = m.Category.objects.get(user=demo, name="Outings")
    client.post(reverse("friends"), {
        "description": "Movie", "total": "100", "friends": "Arun, Meena", "include_me": "on",
        "category": outings.pk, "paid_from": upi.pk, "occurred_on": dt.date.today().isoformat(),
    })
    split = m.Split.objects.get(user=demo, description="Movie")
    assert sorted(s.amount for s in split.shares.all()) == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
    assert split.shares.get(friend__isnull=True).amount == Decimal("33.33")  # I never take the extra paisa
    meena = m.Friend.objects.get(user=demo, name="Meena")
    client.post(reverse("settle"), {"friend": meena.pk, "amount": "33.33", "direction": "in", "account": upi.pk})
    html = client.get(reverse("friends")).content.decode()
    from core.dashboard import friend_balances
    balances = {f.name: v for f, v in friend_balances(demo)}
    assert balances["Meena"] == Decimal("0.00")
    assert balances["Arun"] == Decimal("233.34")


def test_settings_save_as_percent(client, demo):
    response = client.post(reverse("settings"), {
        "savings_pct": "15", "return_pct": "9.5", "inflation_pct": "6", "horizon_years": "10",
        "reserve_months": "3", "reserve_lookback_months": "3", "purchase_alert_threshold": "300",
        "min_sip_amount": "100", "theme": "dark",
    })
    assert response.status_code == 302
    s = m.UserSettings.objects.get(user=demo)
    assert (s.savings_share, s.expected_return, s.theme) == (Decimal("0.1500000000"), Decimal("0.0950000000"), "dark")
    assert b'data-theme="dark"' in client.get(reverse("home")).content


def test_new_superuser_gets_set_up_on_first_visit(client, django_user_model):
    admin = django_user_model.objects.create_superuser(username="me", password="a-long-test-password")
    client.force_login(admin)
    assert client.get(reverse("home")).status_code == 200
    assert m.Category.objects.filter(user=admin, is_quick_add=True).count() == 8
