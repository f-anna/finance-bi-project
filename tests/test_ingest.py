"""Parsing tests for the raw loaders (no network). The last test needs the Postgres container and is skipped without it."""

from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path

import pytest

from finbi.generator.generate import generate_user
from finbi.generator.simulate import ERSTE_COLUMNS, REVOLUT_COLUMNS
from finbi.ingest import banks, ksh, mnb
from finbi.ingest.common import AccountHasher, IngestError, mask_line, normalise_account

FIXTURES = Path(__file__).parent / "fixtures"
HASH = AccountHasher("test-key")


# ---------------------------------------------------------------- bank exports
def test_headers_match_generator():
    assert list(banks.ERSTE_COLUMNS) == list(ERSTE_COLUMNS)
    assert list(banks.REVOLUT_COLUMNS) == list(REVOLUT_COLUMNS)


def test_account_forms_hash_equal():
    acc = "11600006-00000000-12345678"
    iban = "HU42 1160 0006 0000 0000 1234 5678"
    assert normalise_account(acc) == normalise_account(iban) == "116000060000000012345678"
    assert normalise_account("11600006-12345678") == "116000061234567800000000"
    assert HASH(acc) == HASH(iban) and len(HASH(acc)) == 32
    assert HASH(acc) != AccountHasher("other-key")(acc)
    assert HASH("") is None and HASH(None) is None


def test_mask_line_hides_accounts():
    line = 'Kiss Gábor,HU42116000060000000012345678,11600006-00000000-12345678,"-12 000"'
    masked = mask_line(line)
    assert "12345678" not in masked and "Kiss Gábor" in masked and "-12 000" in masked


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp("landing")
    return generate_user("syn_szabaduszo", date(2025, 1, 1), date(2025, 3, 31), seed=3, out=out, mojibake=True)


def test_erste_export(generated):
    path = generated["erste"][0]
    bank, parsed = banks.parse_bank_export(path.read_bytes(), "syn_szabaduszo", HASH)
    assert bank == "erste" and parsed.rows and not parsed.rejects
    cols = banks.ERSTE_TABLE.columns
    first = dict(zip(cols, parsed.rows[0][1], strict=True))
    assert first["user_id"] == "syn_szabaduszo"
    assert len(first["account_no_hash"]) == 32 and "-" not in first["account_no_hash"]
    assert "partner_bankkodja" not in cols and len(cols) == 15  # 14 kept export columns + user_id
    amounts = [dict(zip(cols, v, strict=True))["amount"] for _, v in parsed.rows]
    assert any(" " in a for a in amounts)  # raw keeps the NBSP thousands separator for stage
    assert parsed.rows[0][0] == 2  # row number = line in the file (header is line 1)


def test_revolut_mojibake_is_repaired(generated):
    raw = generated["revolut"][0].read_bytes()
    assert "Ã".encode() in raw  # the file really is double-encoded
    bank, parsed = banks.parse_bank_export(raw, "syn_szabaduszo", HASH)
    assert bank == "revolut" and not parsed.rejects
    types = {dict(zip(banks.REVOLUT_TABLE.columns, v, strict=True))["type"] for _, v in parsed.rows}
    assert "Kártyás fizetés" in types and "Átváltás" in types


def test_clean_utf8_is_left_alone():
    assert banks.repair_mojibake("Kártyás fizetés – Rev‑fizetés") == "Kártyás fizetés – Rev‑fizetés"


def test_bad_row_is_rejected_not_loaded():
    header = ",".join(REVOLUT_COLUMNS)
    good = "Kártyás fizetés,Folyószámla,2025-01-10 9:05:01,2025-01-11 10:00:00,Lidl,-4200,0,HUF,ELVÉGEZVE,10000"
    bad = "Kártyás fizetés,Folyószámla,2025-01-10 9:06:01,Lidl,-4200,HUF"
    _, parsed = banks.parse_bank_export(f"{header}\r\n{good}\r\n{bad}\r\n\r\n".encode(), "anna", HASH)
    assert len(parsed.rows) == 1 and len(parsed.rejects) == 1
    assert parsed.rejects[0][0] == 3 and "expected 10 fields" in parsed.rejects[0][1]


def test_unknown_format_fails():
    with pytest.raises(IngestError):
        banks.parse_bank_export(b"Date,Amount,Description\n2025-01-01,1,x\n", "anna", HASH)


# ---------------------------------------------------------------- MNB
def test_mnb_envelope_and_rates():
    xml = mnb.extract_result((FIXTURES / "mnb_response.xml").read_bytes())
    parsed = mnb.parse_rates(xml)
    rows = [v for _, v in parsed.rows]
    assert ("2026-12-07", "EUR", "1", "368,97000") in rows
    assert ("2026-12-07", "JPY", "100", "211,91000") in rows  # unit 100: stage divides
    assert len(rows) == 6  # the empty holiday <Day/> yields nothing
    assert len(parsed.rejects) == 1  # an empty <Rate/> is rejected, not loaded


def test_mnb_soap_fault():
    with pytest.raises(mnb.MnbError, match="Invalid currency"):
        mnb.extract_result((FIXTURES / "mnb_fault.xml").read_bytes())


def test_mnb_request_planning():
    plan = mnb.plan_requests({"EUR": date(2026, 12, 4), "GBP": date(2026, 12, 4), "CHF": None},
                             history_start=date(2025, 6, 1), today=date(2026, 12, 10))
    assert plan == [(date(2025, 6, 1), date(2025, 12, 31), ("CHF",)),
                    (date(2026, 1, 1), date(2026, 12, 10), ("CHF",)),
                    (date(2026, 12, 5), date(2026, 12, 10), ("EUR", "GBP"))]
    assert mnb.plan_requests({"EUR": date(2026, 12, 10)}, date(2023, 1, 1), date(2026, 12, 10)) == []


# ---------------------------------------------------------------- KSH
def test_ksh_report_shaped_csv():
    """Extract of the real STADAT ara0040 download: cp1250, section lines, year only on the first month."""
    title, parsed = ksh.parse_ksh_csv((FIXTURES / "ksh_ara0040_extract.csv").read_bytes())
    assert title.startswith("1.2.1.2. A fogyasztóiár-index")
    rows = {(sec, p, c): v for _, (_, sec, p, c, v) in parsed.rows}
    mom = "Előző hónap = 100,0%"
    assert rows[(mom, "2023. január", "Összesen")] == "102,3"
    assert rows[(mom, "2023. február", "Összesen")] == "100,8"  # year carried down from "2023."
    assert rows[(mom, "2024. január", "Élelmiszerek")] == "101,2"
    assert rows[("Az előző év azonos időszaka = 100,0%", "2023. január", "Összesen")] == "125,7"
    assert ("Évkezdettől kumulált, előző év azonos időszaka = 100,0%", "2023. január–március", "Összesen") in rows
    assert len({c for _, _, c in rows}) == 9  # 9 value columns, the label columns are not values
    assert not any(p.endswith("január–december") for _, p, _ in rows)  # unpublished: empty cells skipped


def test_ksh_unknown_header_fails():
    with pytest.raises(IngestError):
        ksh.parse_ksh_csv("Cím;;\nValami;Más;Oszlop\n1;2;3\n".encode())


# ---------------------------------------------------------------- database (idempotency)
def _db_or_skip():
    try:
        from finbi.ingest.common import connect

        conn = connect()
        conn.execute("select 1")
        return conn
    except Exception as e:  # noqa: BLE001 - any connection problem means: no database here
        pytest.skip(f"Postgres not reachable: {e}")


def test_load_is_idempotent(generated):
    from finbi.ingest.common import ensure_tables, file_sha256, load_parsed

    conn = _db_or_skip()
    schema = f"raw_test_{uuid.uuid4().hex[:8]}"
    try:
        ensure_tables(conn, [banks.ERSTE_TABLE], schema)
        path = generated["erste"][0]
        _, parsed = banks.parse_bank_export(path.read_bytes(), "syn_szabaduszo", HASH)
        sha = file_sha256(path)
        first = load_parsed(conn, banks.ERSTE_TABLE, "erste", path, sha, parsed, "syn_szabaduszo", schema)
        second = load_parsed(conn, banks.ERSTE_TABLE, "erste", path, sha, parsed, "syn_szabaduszo", schema)
        assert (first.status, second.status) == ("loaded", "skipped")
        n = conn.execute(f"select count(*), count(distinct _batch_id) from {schema}.erste_transactions").fetchone()
        assert n == (len(parsed.rows), 1)
        log = conn.execute(f"select row_count from {schema}.load_log").fetchall()
        assert log == [(len(parsed.rows),)]
    finally:
        conn.rollback()
        conn.execute(f"drop schema if exists {schema} cascade")
        conn.commit()
        conn.close()
