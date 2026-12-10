"""Writers that reproduce the exact file formats of the real exports.

Erste:   UTF-16 LE with BOM, every field quoted, "," separator, LF line endings, trailing newline.
Revolut: Hungarian-language headers, UTF-8 without BOM, minimal quoting, CRLF, no trailing newline.
         With `mojibake=True` the text is double-encoded (UTF-8 read as Latin-1 and saved again as UTF-8),
         like the real export.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from finbi.generator.simulate import ERSTE_COLUMNS, REVOLUT_COLUMNS


def erste_bytes(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=ERSTE_COLUMNS, quoting=csv.QUOTE_ALL, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return b"\xff\xfe" + buf.getvalue().encode("utf-16-le")


def revolut_bytes(rows: list[dict], mojibake: bool = False) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=REVOLUT_COLUMNS, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    w.writeheader()
    w.writerows(rows)
    text = buf.getvalue().removesuffix("\r\n")
    data = text.encode("utf-8")
    if mojibake:
        data = data.decode("latin-1").encode("utf-8")
    return data


def erste_sort_key(row: dict) -> tuple:
    # the real export is ordered by booking date; transactions without a time (fees) keep their place
    return (row["Könyvelés dátuma"], row["Tranzakció dátuma és ideje"] or "99")


def revolut_sort_key(row: dict) -> tuple:
    # the real export is grouped by currency, then product (current account before pockets), then start time
    from datetime import datetime

    started = datetime.strptime(row["Kezdés dátuma"], "%Y-%m-%d %H:%M:%S")
    return (row["Pénznem"], row["Termék"] != "Folyószámla", started)


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path
