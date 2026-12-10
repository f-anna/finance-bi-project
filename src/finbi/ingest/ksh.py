"""Job 3 – KSH consumer price index (STADAT table ara0040) into raw.ksh_cpi.

KSH blocks scripted downloads, so the CSV is downloaded by hand from
https://www.ksh.hu/stadat_files/ara/hu/ara0040.html ("Letöltés" > CSV) into data/landing/ksh/.

The STADAT CSV (cp1250, ";", CRLF) is "report shaped":

    1.2.1.2. A fogyasztóiár-index ... havonta;;;;          <- title
    Év;Időszak;Élelmiszerek;...;Összesen;Nyugdíjas ...     <- header
    Az előző év azonos időszaka = 100,0%;;;;               <- section line: the base of the index
    2017.;január;101,4;...                                 <- the year is only on the first row of the year
    ;február;101,9;...
    ...
    Előző hónap = 100,0%;;;;                               <- next section, same periods again
    ;január–május;...                                      <- cumulative periods in the last section

Raw stores it in long form (section, period, column, value), all text; stage picks
section "Előző hónap = 100,0%" and column "Összesen".
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import psycopg

from finbi.config import Settings
from finbi.ingest.common import (
    IngestError,
    LoadResult,
    Parsed,
    RawTable,
    already_loaded,
    file_sha256,
    load_parsed,
    project_relative,
)

SOURCE = "ksh"
KSH_TABLE = RawTable("ksh_cpi", ("table_title", "section", "period_label", "column_label", "value"))

_YEAR = re.compile(r"^(\d{4})\.?$")
_YEAR_AND_PERIOD = re.compile(r"^(\d{4})\.\s*(\S.*)$")  # "2023. január" in a single label column
_LABEL_HEADERS = {"év", "időszak", "hónap", "év, hónap", "időszak (év, hónap)"}


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1250")


def parse_ksh_csv(data: bytes) -> tuple[str, Parsed]:
    text = _decode(data)
    sample = "\n".join(text.splitlines()[:5])
    delimiter = max(";,\t", key=sample.count)
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)]
    rows = [r for r in rows if any(r)]
    if len(rows) < 3:
        raise IngestError("KSH file: too short")

    title = next((c for c in rows[0] if c), "")
    header = rows[1]
    n_labels = 0
    while n_labels < len(header) and header[n_labels].lower() in _LABEL_HEADERS:
        n_labels += 1
    if n_labels == 0:
        raise IngestError(f"KSH file: unexpected header {header[:3]}")

    parsed, section, year = Parsed(), "", ""
    for n, r in enumerate(rows[2:], start=3):
        labels, values = r[:n_labels], r[n_labels:]
        if labels[0] and not any(labels[1:]) and not any(values) and not _YEAR.match(labels[0]):
            section, year = labels[0], ""  # a section line: the base of the following values
            continue
        if m := _YEAR.match(labels[0]):
            year = m.group(1)
            part = " ".join(x for x in labels[1:] if x)
        elif m := _YEAR_AND_PERIOD.match(labels[0]):
            year, part = m.group(1), m.group(2)
        else:
            part = " ".join(x for x in labels if x)
        if not part and not year:
            continue  # footnote or note line
        period = f"{year}. {part}".strip() if part else year
        for j, v in enumerate(values, start=n_labels):
            if v and j < len(header):
                parsed.rows.append((n, (title, section, period, header[j], v)))
    if not parsed.rows:
        raise IngestError("KSH file: no data rows found")
    return title, parsed


def ingest_ksh(conn: psycopg.Connection, settings: Settings, schema: str = "raw") -> list[LoadResult]:
    folder = settings.landing_dir / "ksh"
    folder.mkdir(parents=True, exist_ok=True)
    files: list[Path] = sorted(folder.glob("*.csv"))
    if not files:
        return [LoadResult(SOURCE, project_relative(folder), "failed",
                           message="no CSV here: download ara0040 from ksh.hu (see the README)")]
    results = []
    for path in files:
        sha = file_sha256(path)
        if already_loaded(conn, SOURCE, sha, schema):
            results.append(LoadResult(SOURCE, project_relative(path), "skipped", message="already loaded"))
            continue
        try:
            _, parsed = parse_ksh_csv(path.read_bytes())
        except IngestError as e:
            results.append(LoadResult(SOURCE, project_relative(path), "failed", message=str(e)))
            continue
        results.append(load_parsed(conn, KSH_TABLE, SOURCE, path, sha, parsed, schema=schema))
    return results
