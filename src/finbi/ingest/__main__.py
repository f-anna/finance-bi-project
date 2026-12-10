"""Load landing files into the raw schema.

    uv run python -m finbi.ingest                      # all sources
    uv run python -m finbi.ingest transactions mnb     # some sources
    uv run python -m finbi.ingest mnb --no-fetch       # load archived MNB XML only, no web call
    uv run python -m finbi.ingest transactions --full-refresh   # forget and reload (after regenerating data)
"""

from __future__ import annotations

import argparse
import sys

from finbi.config import get_settings
from finbi.ingest import banks, ksh, mnb
from finbi.ingest.common import connect, ensure_tables, full_refresh

SOURCES = ("transactions", "mnb", "ksh")
TABLES = {"transactions": [banks.ERSTE_TABLE, banks.REVOLUT_TABLE], "mnb": [mnb.MNB_TABLE], "ksh": [ksh.KSH_TABLE]}
LOG_SOURCES = {"transactions": ("erste", "revolut"), "mnb": ("mnb",), "ksh": ("ksh",)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m finbi.ingest", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sources", nargs="*", metavar="{transactions,mnb,ksh}", help="default: all")
    ap.add_argument("--full-refresh", action="store_true", help="empty the source's raw tables first")
    ap.add_argument("--no-fetch", action="store_true", help="MNB: do not call the web service")
    args = ap.parse_args(argv)
    sources = args.sources or list(SOURCES)
    if unknown := set(sources) - set(SOURCES):
        ap.error(f"unknown source(s): {', '.join(sorted(unknown))}")

    settings = get_settings()
    results = []
    with connect() as conn:
        ensure_tables(conn, [t for ts in TABLES.values() for t in ts])
        for src in sources:
            if args.full_refresh:
                full_refresh(conn, LOG_SOURCES[src], TABLES[src])
            if src == "transactions":
                results += banks.ingest_transactions(conn, settings)
            elif src == "mnb":
                results += mnb.ingest_mnb(conn, settings, do_fetch=not args.no_fetch)
            else:
                results += ksh.ingest_ksh(conn, settings)

    for r in results:
        extra = f"  {r.rows} rows" + (f", {r.rejected} rejected" if r.rejected else "") if r.status == "loaded" else ""
        msg = f"  ({r.message})" if r.message else ""
        print(f"{r.status:8} {r.source:8} {r.file}{extra}{msg}")
    failed = sum(r.status == "failed" for r in results)
    print(f"\n{sum(r.status == 'loaded' for r in results)} loaded, "
          f"{sum(r.status == 'skipped' for r in results)} skipped, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
