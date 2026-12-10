"""Shared helpers for loading landing files into the raw schema.

Rules for every source:
- Raw keeps the source values as text (no type casting, no cleaning); empty cells become NULL.
- Every row gets metadata: source file, file SHA-256, batch id, row number, load time.
- One file = one database transaction: its rows, its rejected rows and its raw.load_log entry.
- A file whose content (SHA-256) was already loaded for the same source is skipped, so re-running is safe.
  A changed file (e.g. a re-exported year) has a new hash and is loaded again; stage deduplicates.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg import sql

from finbi.config import PROJECT_ROOT, get_settings

META_COLUMNS = ("_source_file", "_file_sha256", "_batch_id", "_row_number")


class IngestError(Exception):
    """A whole file cannot be loaded (unknown format, wrong folder, unknown user, API error...)."""


@dataclass(frozen=True)
class RawTable:
    name: str
    columns: tuple[str, ...]


@dataclass
class Parsed:
    rows: list[tuple[int, tuple[str | None, ...]]] = field(default_factory=list)  # (row number, values)
    rejects: list[tuple[int, str, str]] = field(default_factory=list)  # (row number, reason, masked line)


@dataclass(frozen=True)
class LoadResult:
    source: str
    file: str
    status: str  # loaded | skipped | failed
    rows: int = 0
    rejected: int = 0
    message: str = ""


# ---------------------------------------------------------------- privacy helpers
def normalise_account(value: str | None) -> str | None:
    """One form for a Hungarian account number, whether written as IBAN, 16 or 24 digits, with or without dashes."""
    if value is None or not value.strip():
        return None
    v = re.sub(r"[\s-]", "", value).upper()
    if re.fullmatch(r"HU\d{26}", v):
        v = v[4:]  # drop country code and check digits: the rest is the domestic account number
    if re.fullmatch(r"\d{16}", v):
        v += "0" * 8
    return v


class AccountHasher:
    """Keyed hash (HMAC-SHA256) of account numbers.

    A plain SHA-256 of an account number can be reversed by trying every number of a bank;
    with a secret key (HASH_KEY in .env) it cannot. Equal accounts still get equal hashes, so joins work.
    """

    def __init__(self, key: str):
        if not key:
            raise IngestError("HASH_KEY is not set in .env (see .env.example)")
        self._key = key.encode()

    def __call__(self, value: str | None) -> str | None:
        n = normalise_account(value)
        return None if n is None else hmac.new(self._key, n.encode(), hashlib.sha256).hexdigest()[:32]


_SENSITIVE = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[0-9A-Z]{4}){3,7}\b|\b\d{8}-\d{8}(?:-\d{8})?\b|\b\d{16,24}\b")


def mask_line(line: str) -> str:
    """Hide account numbers / IBANs before a rejected line is stored."""
    return _SENSITIVE.sub("***", line)


# ---------------------------------------------------------------- files
def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def known_users() -> set[str]:
    seed = PROJECT_ROOT / "dbt" / "finbi" / "seeds" / "users.csv"
    with seed.open(encoding="utf-8", newline="") as f:
        return {r["user_id"] for r in csv.DictReader(f)}


# ---------------------------------------------------------------- database
def connect() -> psycopg.Connection:
    return psycopg.connect(get_settings().psycopg_conninfo)


def ensure_tables(conn: psycopg.Connection, tables: list[RawTable], schema: str = "raw") -> None:
    s = sql.Identifier(schema)
    conn.execute(sql.SQL("create schema if not exists {}").format(s))
    conn.execute(sql.SQL("""
        create table if not exists {}.load_log (
            batch_id       uuid primary key,
            source         text not null,
            user_id        text,
            file_path      text not null,
            file_sha256    text not null,
            row_count      integer not null,
            rejected_count integer not null,
            loaded_at      timestamptz not null default now(),
            unique (source, file_sha256)
        )""").format(s))
    conn.execute(sql.SQL("""
        create table if not exists {}.rejected_rows (
            batch_id   uuid not null references {}.load_log (batch_id) on delete cascade,
            source     text not null,
            file_path  text not null,
            row_number integer,
            reason     text not null,
            raw_line   text
        )""").format(s, s))
    for t in tables:
        cols = [sql.SQL("{} text").format(sql.Identifier(c)) for c in t.columns]
        conn.execute(sql.SQL("""
            create table if not exists {}.{} (
                {},
                _source_file text not null,
                _file_sha256 text not null,
                _batch_id    uuid not null,
                _row_number  integer not null,
                _loaded_at   timestamptz not null default now()
            )""").format(s, sql.Identifier(t.name), sql.SQL(", ").join(cols)))
    conn.commit()


def already_loaded(conn: psycopg.Connection, source: str, sha: str, schema: str = "raw") -> bool:
    q = sql.SQL("select 1 from {}.load_log where source = %s and file_sha256 = %s").format(sql.Identifier(schema))
    return conn.execute(q, (source, sha)).fetchone() is not None


def full_refresh(conn: psycopg.Connection, sources: tuple[str, ...], tables: list[RawTable], schema: str = "raw") -> None:
    """Forget everything loaded from these sources (used after regenerating synthetic data)."""
    s = sql.Identifier(schema)
    with conn.transaction():
        for t in tables:
            conn.execute(sql.SQL("truncate {}.{}").format(s, sql.Identifier(t.name)))
        conn.execute(sql.SQL("delete from {}.load_log where source = any(%s)").format(s), (list(sources),))


def load_parsed(conn: psycopg.Connection, table: RawTable, source: str, path: Path, sha: str, parsed: Parsed,
                user_id: str | None = None, schema: str = "raw") -> LoadResult:
    rel = project_relative(path)
    s = sql.Identifier(schema)
    with conn.transaction():
        if already_loaded(conn, source, sha, schema):
            return LoadResult(source, rel, "skipped", message="already loaded")
        batch = uuid.uuid4()
        conn.execute(
            sql.SQL("insert into {}.load_log (batch_id, source, user_id, file_path, file_sha256, row_count, "
                    "rejected_count) values (%s, %s, %s, %s, %s, %s, %s)").format(s),
            (batch, source, user_id, rel, sha, len(parsed.rows), len(parsed.rejects)))
        cols = sql.SQL(", ").join(sql.Identifier(c) for c in (*table.columns, *META_COLUMNS))
        with conn.cursor().copy(sql.SQL("copy {}.{} ({}) from stdin").format(s, sql.Identifier(table.name), cols)) as cp:
            for n, values in parsed.rows:
                cp.write_row((*values, rel, sha, batch, n))
        if parsed.rejects:
            conn.cursor().executemany(
                sql.SQL("insert into {}.rejected_rows (batch_id, source, file_path, row_number, reason, raw_line) "
                        "values (%s, %s, %s, %s, %s, %s)").format(s),
                [(batch, source, rel, n, reason, line) for n, reason, line in parsed.rejects])
    return LoadResult(source, rel, "loaded", len(parsed.rows), len(parsed.rejects))
