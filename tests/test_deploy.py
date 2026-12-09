"""Hosting pieces: DATABASE_URL parsing and the one-time owner setup page."""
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


@pytest.mark.django_db
def test_setup_page_creates_owner_once(client):
    assert "create your account" in client.get(reverse("login")).content.decode()
    response = client.post(reverse("setup_owner"), {
        "username": "me", "password1": "a-long-owner-password-1", "password2": "a-long-owner-password-1",
    })
    assert response.status_code == 302 and response["Location"] == reverse("begin")
    owner = m.User.objects.get(username="me")
    assert owner.is_superuser and owner.password.startswith("argon2")
    assert m.Category.objects.filter(user=owner).exists()
    client.logout()
    # closed for good
    assert client.get(reverse("setup_owner"))["Location"] == reverse("login")
    client.post(reverse("setup_owner"), {
        "username": "intruder", "password1": "a-long-owner-password-2", "password2": "a-long-owner-password-2",
    })
    assert not m.User.objects.filter(username="intruder").exists()
    assert "create your account" not in client.get(reverse("login")).content.decode()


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
