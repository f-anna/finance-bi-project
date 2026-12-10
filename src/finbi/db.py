"""Database connection helpers."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import Engine, create_engine, text

from finbi.config import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(get_settings().sqlalchemy_url, pool_pre_ping=True)


def check_connection() -> list[str]:
    """Return the layer schemas present in the database (used as a smoke test)."""
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "select schema_name from information_schema.schemata "
                "where schema_name in ('raw','stage','dwh','mart') order by schema_name"
            )
        )
        return [r[0] for r in rows]


if __name__ == "__main__":
    print("schemas:", check_connection())
