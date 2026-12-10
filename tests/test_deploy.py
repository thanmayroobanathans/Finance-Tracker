"""Hosting pieces: DATABASE_URL parsing and sign-up."""
import pytest
from django.urls import reverse

from config.dburl import database_from_url
from core import models as m


def test_neon_pooled_url():
    db = database_from_url(
        "postgresql://alice:p%40ss@ep-cool-name-123-pooler.ap-southeast-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert db["HOST"] == "ep-cool-name-123-pooler.ap-southeast-1.aws.neon.tech"
    assert (db["NAME"], db["USER"], db["PASSWORD"], db["PORT"]) == ("neondb", "alice", "p@ss", "5432")
    assert db["OPTIONS"] == {"sslmode": "require", "channel_binding": "require", "prepare_threshold": None}
    assert db["DISABLE_SERVER_SIDE_CURSORS"] is True and db["CONN_MAX_AGE"] == 0


def test_direct_url_keeps_prepared_statements():
    db = database_from_url("postgres://u:p@db.example.com:6543/x")
    assert db["PORT"] == "6543" and "prepare_threshold" not in db["OPTIONS"]


def test_rejects_other_schemes():
    with pytest.raises(ValueError):
        database_from_url("mysql://u:p@h/x")


def _signup(client, name, pw="a-long-owner-password-1", **extra):
    return client.post(reverse("signup"), {"username": name, "password1": pw, "password2": pw, **extra})


@pytest.mark.django_db
def test_first_signup_becomes_owner_then_others_are_ordinary(client):
    assert "create your account" in client.get(reverse("login")).content.decode()
    assert client.get(reverse("setup_owner"))["Location"] == reverse("signup")   # old address still works
    response = _signup(client, "me")
    assert response.status_code == 302 and response["Location"] == reverse("begin")
    owner = m.User.objects.get(username="me")
    assert owner.is_superuser and owner.is_staff and owner.password.startswith("argon2")
    assert m.Category.objects.filter(user=owner).exists()
    client.logout()
    assert "Create an account" in client.get(reverse("login")).content.decode()
    assert _signup(client, "friend", "another-long-password-2")["Location"] == reverse("begin")
    friend = m.User.objects.get(username="friend")
    assert not friend.is_staff and not friend.is_superuser
    assert m.Account.objects.filter(user=friend).exists()
    assert not m.Transaction.objects.filter(user=friend).exists()


@pytest.mark.django_db
def test_signup_rejects_duplicates_and_weak_passwords(client):
    _signup(client, "me")
    client.logout()
    r = _signup(client, "ME", "another-long-password-2")
    assert r.status_code == 200 and "already exists" in r.content.decode() and m.User.objects.count() == 1
    r = _signup(client, "someone", "password")
    assert r.status_code == 200 and not m.User.objects.filter(username="someone").exists()


@pytest.mark.django_db
def test_signup_closed_mode_and_invite_code(client, settings):
    _signup(client, "me")
    client.logout()
    settings.SIGNUP_MODE = "closed"
    assert client.get(reverse("signup")).status_code == 403
    _signup(client, "intruder", "another-long-password-2")
    assert not m.User.objects.filter(username="intruder").exists()
    assert "Create an account" not in client.get(reverse("login")).content.decode()
    settings.SIGNUP_MODE, settings.SIGNUP_CODE = "open", "peacock-17"
    r = _signup(client, "guest", "another-long-password-2", code="wrong")
    assert "invite code is not right" in r.content.decode() and not m.User.objects.filter(username="guest").exists()
    _signup(client, "guest", "another-long-password-2", code="peacock-17")
    assert m.User.objects.filter(username="guest").exists()


@pytest.mark.django_db
def test_signup_hourly_cap(client, settings):
    _signup(client, "me")
    client.logout()
    settings.SIGNUP_PER_HOUR = 2
    _signup(client, "two", "another-long-password-2")
    client.logout()
    r = _signup(client, "three", "another-long-password-3")
    assert r.status_code == 429 and not m.User.objects.filter(username="three").exists()


@pytest.mark.django_db
def test_signed_in_user_is_sent_home(client):
    _signup(client, "me")
    assert client.get(reverse("signup"))["Location"] == reverse("sanctuary")


def test_missing_secret_key_refuses_requests(client, settings):
    settings.SECRET_KEY_MISSING = True
    response = client.get(reverse("login"))
    assert response.status_code == 503
    assert b"PFMS_SECRET_KEY" in response.content


def test_vercel_build_without_secret_key_or_database():
    """Simulate Vercel's build: no PFMS_SECRET_KEY, no DATABASE_URL."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    env = {"PATH": os.environ.get("PATH", ""), "VERCEL": "1", "HOME": os.environ.get("HOME", "/tmp")}
    for args in (["vercel_build"], ["collectstatic", "--noinput", "--dry-run"]):
        result = subprocess.run([sys.executable, "manage.py", *args], cwd=root, env=env,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
