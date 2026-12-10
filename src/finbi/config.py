"""Central configuration, read from environment variables / the project's .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

DBT_PROJECT_DIR = PROJECT_ROOT / "dbt" / "finbi"


def _env(name: str, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if value is None:
        raise RuntimeError(f"Missing environment variable {name} (see .env.example)")
    return value


@dataclass(frozen=True)
class Settings:
    pg_host: str = field(default_factory=lambda: _env("PG_HOST", "localhost"))
    pg_port: int = field(default_factory=lambda: int(_env("PG_PORT", "5432")))
    pg_database: str = field(default_factory=lambda: _env("PG_DATABASE", "finbi"))
    pg_user: str = field(default_factory=lambda: _env("PG_USER", "finbi"))
    pg_password: str = field(default_factory=lambda: _env("PG_PASSWORD"))
    landing_dir: Path = field(default_factory=lambda: PROJECT_ROOT / _env("LANDING_DIR", "data/landing"))
    mnb_currencies: tuple[str, ...] = field(
        default_factory=lambda: tuple(c.strip().upper() for c in _env("MNB_CURRENCIES", "EUR").split(","))
    )
    history_start: date = field(default_factory=lambda: date.fromisoformat(_env("HISTORY_START", "2023-01-01")))
    hash_key: str = field(default_factory=lambda: os.getenv("HASH_KEY", ""))
    mnb_url: str = field(default_factory=lambda: _env("MNB_URL", "http://www.mnb.hu/arfolyamok.asmx"))

    @property
    def sqlalchemy_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.pg_user}:{self.pg_password}"
            f"@{self.pg_host}:{self.pg_port}/{self.pg_database}"
        )

    @property
    def psycopg_conninfo(self) -> str:
        return (
            f"host={self.pg_host} port={self.pg_port} dbname={self.pg_database} "
            f"user={self.pg_user} password={self.pg_password}"
        )


def get_settings() -> Settings:
    return Settings()
