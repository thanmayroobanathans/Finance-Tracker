"""Turn a postgres:// URL (as Vercel/Neon set it) into a Django DATABASES entry. No extra dependency."""
from urllib.parse import parse_qsl, unquote, urlparse


def database_from_url(url: str) -> dict:
    parts = urlparse(url)
    if parts.scheme not in ("postgres", "postgresql"):
        raise ValueError("DATABASE_URL must be a postgres:// URL")
    options = dict(parse_qsl(parts.query))
    host = parts.hostname or ""
    if "-pooler" in host or options.pop("pgbouncer", None) == "true":
        # Transaction-mode poolers cannot keep server-side prepared statements or cursors.
        options["prepare_threshold"] = None
        pooled = True
    else:
        pooled = False
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parts.path.lstrip("/")),
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": host,
        "PORT": str(parts.port or 5432),
        "OPTIONS": options,
        "CONN_MAX_AGE": 0,  # serverless: one short connection per request
        "DISABLE_SERVER_SIDE_CURSORS": pooled,
        "ATOMIC_REQUESTS": True,
    }
