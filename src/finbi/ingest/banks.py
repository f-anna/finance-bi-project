"""Job 1 – bank exports (Erste, Revolut) from data/landing/<bank>/<user_id>/*.csv into raw.

The format is detected from the header, not from the file name. Only whitelisted columns are kept,
and account numbers are stored as keyed hashes only.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import psycopg

from finbi.config import Settings
from finbi.ingest.common import (
    AccountHasher,
    IngestError,
    LoadResult,
    Parsed,
    RawTable,
    already_loaded,
    file_sha256,
    known_users,
    load_parsed,
    mask_line,
    project_relative,
)

# export header -> raw column (None = dropped at ingest)
ERSTE_COLUMNS: dict[str, str | None] = {
    "Felhasználónév": "account_name",
    "Számlaszám": "account_no_hash",
    "Könyvelés dátuma": "booking_date",
    "Összeg": "amount",
    "Devizanem": "currency",
    "Partner név": "partner_name",
    "Partner IBAN száma": "partner_iban_hash",
    "Partner számlaszáma": "partner_account_hash",
    "Partner bankkódja": None,  # always empty in the export
    "Tranzakcióazonosító": "transaction_id",
    "Közlemény": "memo",
    "Tranzakció dátuma és ideje": "transaction_datetime",
    "Kategória": "category",
    "Cím": "address",
    "Tranzakció típusa": "transaction_type",
}
ERSTE_HASHED = {"Számlaszám", "Partner IBAN száma", "Partner számlaszáma"}

REVOLUT_COLUMNS: dict[str, str] = {
    "Típus": "type",
    "Termék": "product",
    "Kezdés dátuma": "started_at",
    "Teljesítés dátuma": "completed_at",
    "Leírás": "description",
    "Összeg": "amount",
    "Díj": "fee",
    "Pénznem": "currency",
    "State": "state",
    "Egyenleg": "balance",
}

ERSTE_TABLE = RawTable("erste_transactions", ("user_id", *(c for c in ERSTE_COLUMNS.values() if c)))
REVOLUT_TABLE = RawTable("revolut_transactions", ("user_id", *REVOLUT_COLUMNS.values()))
TABLES = {"erste": ERSTE_TABLE, "revolut": REVOLUT_TABLE}

_MOJIBAKE = re.compile("[ÃÅ][\u0080-¿]")


def repair_mojibake(text: str) -> str:
    """Revolut's export is UTF-8 that was decoded as Latin-1 and saved again ("TÃ\xadpus"). Undo it."""
    if not _MOJIBAKE.search(text):
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text  # mixed content: leave it for stage to flag


def decode_export(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return repair_mojibake(data.decode("utf-8-sig"))


def detect_bank(header: list[str]) -> str:
    cols = set(header)
    if set(ERSTE_COLUMNS) <= cols:
        return "erste"
    if set(REVOLUT_COLUMNS) <= cols:
        return "revolut"
    raise IngestError(f"unknown export format, header: {header[:6]}...")


def parse_bank_export(data: bytes, user_id: str, hasher: AccountHasher) -> tuple[str, Parsed]:
    reader = csv.reader(io.StringIO(decode_export(data), newline=""))
    try:
        header = [h.strip().lstrip("﻿") for h in next(reader)]
    except StopIteration:
        raise IngestError("empty file") from None
    bank = detect_bank(header)
    wanted = ERSTE_COLUMNS if bank == "erste" else REVOLUT_COLUMNS
    idx = {h: i for i, h in enumerate(header)}
    parsed = Parsed()
    for row in reader:
        n = reader.line_num
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            parsed.rejects.append((n, f"expected {len(header)} fields, got {len(row)}", mask_line(",".join(row))))
            continue
        values: list[str | None] = [user_id]
        for col, target in wanted.items():
            if target is None:
                continue
            v = row[idx[col]]
            if bank == "erste" and col in ERSTE_HASHED:
                values.append(hasher(v))
            else:
                values.append(v if v.strip() else None)
        parsed.rows.append((n, tuple(values)))
    return bank, parsed


def discover(landing: Path) -> list[tuple[str, str, Path]]:
    found = []
    for bank in ("erste", "revolut"):
        root = landing / bank
        if not root.is_dir():
            continue
        for user_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            found += [(bank, user_dir.name, f) for f in sorted(user_dir.glob("*.csv"))]
    return found


def ingest_transactions(conn: psycopg.Connection, settings: Settings, schema: str = "raw") -> list[LoadResult]:
    hasher = AccountHasher(settings.hash_key)
    users = known_users()
    results = []
    for folder_bank, user_id, path in discover(settings.landing_dir):
        sha = file_sha256(path)
        if already_loaded(conn, folder_bank, sha, schema):
            results.append(LoadResult(folder_bank, project_relative(path), "skipped", message="already loaded"))
            continue
        try:
            if user_id not in users:
                raise IngestError(f"user '{user_id}' is not in seeds/users.csv")
            bank, parsed = parse_bank_export(path.read_bytes(), user_id, hasher)
            if bank != folder_bank:
                raise IngestError(f"a {bank} export in the {folder_bank} folder")
            results.append(load_parsed(conn, TABLES[bank], bank, path, sha, parsed, user_id, schema))
        except IngestError as e:
            results.append(LoadResult(folder_bank, project_relative(path), "failed", message=str(e)))
    return results
