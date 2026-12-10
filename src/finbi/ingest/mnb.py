"""Job 2 – MNB official exchange rates (SOAP web service GetExchangeRates) into raw.mnb_rates.

Two steps, so every load is reproducible from a file:
1. fetch: ask MNB for the days after the last loaded date (per currency) and archive the answer
   as data/landing/mnb/mnb_rates_<start>_<end>_<currencies>.xml;
2. load: load every archived XML not yet in raw.load_log.

MNB publishes no rates on weekends and holidays; stage fills those days forward.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

import psycopg
import requests
from lxml import etree
from psycopg import sql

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

SOURCE = "mnb"
MNB_TABLE = RawTable("mnb_rates", ("rate_date", "currency", "unit", "rate"))
SOAP_ACTION = "http://www.mnb.hu/webservices/MNBArfolyamServiceSoap/GetExchangeRates"
_NS_SOAP = "{http://schemas.xmlsoap.org/soap/envelope/}"
_NS_MNB = "{http://www.mnb.hu/webservices/}"


class MnbError(IngestError):
    pass


def build_request(start: date, end: date, currencies: tuple[str, ...]) -> bytes:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
  <soap:Body>
    <GetExchangeRates xmlns="http://www.mnb.hu/webservices/">
      <startDate>{start.isoformat()}</startDate>
      <endDate>{end.isoformat()}</endDate>
      <currencyNames>{escape(",".join(currencies))}</currencyNames>
    </GetExchangeRates>
  </soap:Body>
</soap:Envelope>""".encode()


def extract_result(envelope: bytes) -> str:
    """The rates come back as an XML document inside a string element of the SOAP envelope."""
    try:
        root = etree.fromstring(envelope)
    except etree.XMLSyntaxError as e:
        raise MnbError(f"MNB answer is not XML: {e}") from None
    fault = root.find(f".//{_NS_SOAP}Fault")
    if fault is not None:
        raise MnbError(f"MNB SOAP fault: {fault.findtext('faultstring') or etree.tostring(fault, encoding=str)}")
    result = root.find(f".//{_NS_MNB}GetExchangeRatesResult")
    if result is None:
        raise MnbError("MNB answer has no GetExchangeRatesResult")
    return result.text or ""


def parse_rates(xml: str | bytes) -> Parsed:
    """<MNBExchangeRates><Day date="..."><Rate unit="100" curr="JPY">211,91</Rate>... -> raw rows (all text)."""
    data = xml.encode() if isinstance(xml, str) else xml
    parsed = Parsed()
    if not data.strip():
        return parsed
    root = etree.fromstring(data)
    n = 0
    for day in root.iter("Day"):
        for rate in day.iter("Rate"):
            n += 1
            value = (rate.text or "").strip()
            if not value:
                parsed.rejects.append((n, "empty rate", etree.tostring(rate, encoding=str)))
                continue
            parsed.rows.append((n, (day.get("date"), rate.get("curr"), rate.get("unit"), value)))
    return parsed


def fetch(start: date, end: date, currencies: tuple[str, ...], url: str, timeout: int = 60) -> str:
    try:
        r = requests.post(url, data=build_request(start, end, currencies), timeout=timeout,
                          headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{SOAP_ACTION}"'})
    except requests.RequestException as e:
        raise MnbError(f"MNB request failed: {e}") from None
    if r.status_code != 200 and b"Fault" not in r.content:
        raise MnbError(f"MNB answered HTTP {r.status_code}")
    return extract_result(r.content)


def last_loaded_dates(conn: psycopg.Connection, currencies: tuple[str, ...], schema: str = "raw") -> dict[str, date | None]:
    q = sql.SQL("select currency, max(rate_date) from {}.{} group by currency").format(
        sql.Identifier(schema), sql.Identifier(MNB_TABLE.name))
    found = {cur: date.fromisoformat(d) for cur, d in conn.execute(q).fetchall()}
    return {c: found.get(c) for c in currencies}


def plan_requests(last: dict[str, date | None], history_start: date, today: date) -> list[tuple[date, date, tuple[str, ...]]]:
    """Group currencies by their first missing day; split long ranges into calendar years."""
    by_start: dict[date, list[str]] = {}
    for cur, d in last.items():
        start = history_start if d is None else d + timedelta(days=1)
        if start <= today:
            by_start.setdefault(start, []).append(cur)
    out = []
    for start, curs in sorted(by_start.items()):
        s = start
        while s <= today:
            e = min(date(s.year, 12, 31), today)
            out.append((s, e, tuple(sorted(curs))))
            s = e + timedelta(days=1)
    return out


def fetch_to_landing(conn: psycopg.Connection, settings: Settings, today: date, schema: str = "raw") -> list[Path]:
    folder = settings.landing_dir / "mnb"
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for start, end, curs in plan_requests(last_loaded_dates(conn, settings.mnb_currencies, schema),
                                          settings.history_start, today):
        xml = fetch(start, end, curs, settings.mnb_url)
        if not parse_rates(xml).rows:  # weekend / holiday only: nothing to archive
            continue
        path = folder / f"mnb_rates_{start:%Y%m%d}_{end:%Y%m%d}_{'-'.join(curs)}.xml"
        path.write_text(xml, encoding="utf-8")
        written.append(path)
    return written


def ingest_mnb(conn: psycopg.Connection, settings: Settings, do_fetch: bool = True, today: date | None = None,
               schema: str = "raw") -> list[LoadResult]:
    results = []
    if do_fetch:
        try:
            fetch_to_landing(conn, settings, today or date.today(), schema)
        except IngestError as e:
            results.append(LoadResult(SOURCE, settings.mnb_url, "failed", message=str(e)))
    for path in sorted((settings.landing_dir / "mnb").glob("*.xml")):
        sha = file_sha256(path)
        if already_loaded(conn, SOURCE, sha, schema):
            results.append(LoadResult(SOURCE, project_relative(path), "skipped", message="already loaded"))
            continue
        try:
            parsed = parse_rates(path.read_bytes())
        except etree.XMLSyntaxError as e:
            results.append(LoadResult(SOURCE, project_relative(path), "failed", message=f"bad XML: {e}"))
            continue
        results.append(load_parsed(conn, MNB_TABLE, SOURCE, path, sha, parsed, schema=schema))
    return results
