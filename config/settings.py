"""Django settings for PFMS. Local-first: no third-party services are contacted.

Configuration comes from environment variables (see .env.example). Nothing here
needs a paid service.
"""
import json
import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .dburl import database_from_url

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


DEBUG = env("PFMS_DEBUG", "0") == "1"
ON_VERCEL = env("VERCEL") == "1"

SECRET_KEY = env("PFMS_SECRET_KEY")
SECRET_KEY_MISSING = False
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-set-PFMS_SECRET_KEY"  # noqa: S105
    elif ON_VERCEL:
        # Build steps (collectstatic, migrate) never use the key, so the build can finish.
        # Every web request is refused with a clear message until the key is set
        # (core.middleware.RequireSecretKey), because a throwaway key would break sign-in.
        SECRET_KEY = secrets.token_urlsafe(50)
        SECRET_KEY_MISSING = True
    else:
        raise ImproperlyConfigured("Set PFMS_SECRET_KEY (or PFMS_DEBUG=1 for local development).")

ALLOWED_HOSTS = [h.strip() for h in env("PFMS_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = []
if ON_VERCEL:
    ALLOWED_HOSTS += [".vercel.app"]
    for name in ("VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL", "VERCEL_BRANCH_URL"):
        if env(name):
            ALLOWED_HOSTS.append(env(name))
            CSRF_TRUSTED_ORIGINS.append(f"https://{env(name)}")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "sanctum",
]

MIDDLEWARE = [
    "core.middleware.RequireSecretKey",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context.pfms",
                "sanctum.context.sanctum",
            ],
        },
    },
]

# PostgreSQL only: the double-entry guarantee is a PostgreSQL constraint trigger.
# On Vercel, the Neon integration sets DATABASE_URL; locally the PFMS_DB_* variables are used.
DATABASE_URL = env("DATABASE_URL") or env("POSTGRES_URL")
if DATABASE_URL:
    DATABASES = {"default": database_from_url(DATABASE_URL)}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("PFMS_DB_NAME", "pfms"),
            "USER": env("PFMS_DB_USER", "pfms"),
            "PASSWORD": env("PFMS_DB_PASSWORD", ""),
            "HOST": env("PFMS_DB_HOST", "localhost"),
            "PORT": env("PFMS_DB_PORT", "5432"),
            "ATOMIC_REQUESTS": True,
        }
    }

AUTH_USER_MODEL = "core.User"

# Argon2 first; the others only let Django verify and upgrade older hashes.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "sanctuary"
LOGOUT_REDIRECT_URL = "welcome"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30  # stay signed in on your phone for 30 days
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if ON_VERCEL and not DEBUG:
    # Vercel terminates HTTPS and forwards the request; only send cookies over HTTPS.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365

# Origins of the official VTOP portal that the in-browser capture may send data from (comma-separated).
# Sign-up: "open" (anyone may create an account; each account's data is separate) or "closed" (only the
# first account on a fresh install). PFMS_SIGNUP_CODE, if set, must be entered to sign up (an invite code).
SIGNUP_MODE = env("PFMS_SIGNUP", "open").strip().lower()
SIGNUP_CODE = env("PFMS_SIGNUP_CODE", "").strip()
SIGNUP_PER_HOUR = int(env("PFMS_SIGNUP_PER_HOUR", "30"))  # site-wide cap; works on serverless (counted in the database)

# Account recovery without email: set PFMS_RECOVERY_CODE (16+ characters) in the host's environment to unlock
# /recover/, which shows usernames and sets a new password. Only someone who controls the hosting can set it.
RECOVERY_CODE = env("PFMS_RECOVERY_CODE", "").strip()
RECOVERY_MIN_LENGTH = 16

VTOP_ORIGINS = [o.strip() for o in env("PFMS_VTOP_ORIGINS", "https://vtop.vit.ac.in").split(",") if o.strip()]
VTOP_LOGIN_URL = env("PFMS_VTOP_URL", "https://vtop.vit.ac.in/vtop/")
VTOP_BASE = env("PFMS_VTOP_BASE", "https://vtop.vit.ac.in").rstrip("/")
# Optional override of the data-page addresses used by the on-device companion (vtop_pull), as JSON (see sanctum/vtop/portal.py).
try:
    VTOP_PAGES = json.loads(env("PFMS_VTOP_PAGES", "") or "null")
except ValueError:
    VTOP_PAGES = None
