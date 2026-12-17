"""Fail closed: D5 schema and service candidates only on ephemeral PG16 CI."""
import os

DB = "iamina_d5_12_ci"
URL = "postgresql://postgres:postgres@127.0.0.1:5432/" + DB


def require_isolated_dev(connection):
    if (
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine"
        or os.environ.get("VERCEL")
        or os.environ.get("DATABASE_URL") != URL
        or connection.vendor != "postgresql"
        or connection.settings_dict.get("HOST") != "127.0.0.1"
        or connection.settings_dict.get("NAME") != DB
        or str(connection.settings_dict.get("PORT")) != "5432"
    ):
        raise RuntimeError("isolated DEV required")
    if not 160000 <= connection.pg_version < 170000:
        raise RuntimeError("PG16 required")
