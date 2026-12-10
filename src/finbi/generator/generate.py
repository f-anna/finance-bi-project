"""Generate synthetic users' Erste and Revolut exports into the landing folder.

    uv run python -m finbi.generator --seed 42
    uv run python -m finbi.generator --split month --from 2026-12-01       # only December, as a monthly file

Files go to <landing>/<bank>/<user_id>/, the same layout as the real exports, e.g.
data/landing/erste/syn_eszter/erste_2025.csv and data/landing/revolut/syn_eszter/revolut_2023-26.csv.
Members of a household (personas.HOUSEHOLDS) are always simulated together, so the transfers between
them appear in both members' files.
The output is deterministic for a given seed and date range. --from only limits which rows are written: the
simulation always starts at --start, so a monthly file holds exactly the rows the yearly files have.
"""

from __future__ import annotations

import argparse
import shutil
import zlib
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from finbi.config import get_settings
from finbi.generator import formats
from finbi.generator.personas import PERSONAS, household_of
from finbi.generator.simulate import simulate_household


def user_seed(seed: int, user_id: str) -> int:
    return seed * 1_000_003 + zlib.crc32(user_id.encode())


def generate_household(user_ids: list[str], start: date, end: date, seed: int, out: Path, split: str = "year",
                       mojibake: bool = False, write_from: date | None = None) -> dict[str, dict[str, list[Path]]]:
    """Simulate the households of `user_ids` and write the files of those users."""
    written: dict[str, dict[str, list[Path]]] = {}
    done: set[str] = set()
    for user_id in user_ids:
        hh = household_of(user_id)
        if user_id in done:
            continue
        seeds = {u: user_seed(seed, u) for u in hh.members}
        results = simulate_household(hh, PERSONAS, start, end, seeds)
        for member, (erste_rows, revolut_rows) in results.items():
            done.add(member)
            if member in user_ids:
                written[member] = _write_user(member, erste_rows, revolut_rows, start, end, out, split, mojibake, write_from)
    return written


def generate_user(user_id: str, start: date, end: date, seed: int, out: Path, split: str = "year",
                  mojibake: bool = False, write_from: date | None = None) -> dict[str, list[Path]]:
    return generate_household([user_id], start, end, seed, out, split, mojibake, write_from)[user_id]


def _write_user(user_id: str, erste_rows: list[dict], revolut_rows: list[dict], start: date, end: date, out: Path,
                split: str, mojibake: bool, write_from: date | None) -> dict[str, list[Path]]:
    if write_from:
        erste_rows = [r for r in erste_rows if r["Könyvelés dátuma"] >= f"{write_from:%Y.%m.%d}"]
        revolut_rows = [r for r in revolut_rows if r["Kezdés dátuma"][:10] >= f"{write_from:%Y-%m-%d}"]
    written: dict[str, list[Path]] = {"erste": [], "revolut": []}

    # Erste: one file per booking year (like the real export) or per booking month
    by_period: dict[str, list[dict]] = defaultdict(list)
    for row in erste_rows:
        y, m = row["Könyvelés dátuma"][:4], row["Könyvelés dátuma"][5:7]
        by_period[y if split == "year" else f"{y}-{m}"].append(row)
    for period, rows in sorted(by_period.items()):
        rows.sort(key=formats.erste_sort_key)
        written["erste"].append(formats.write(out / "erste" / user_id / f"erste_{period}.csv", formats.erste_bytes(rows)))

    # Revolut: one statement for the whole range, or per month of the start date
    if revolut_rows:
        if split == "year":
            groups = {f"{(write_from or start):%Y}-{end:%y}": revolut_rows}
        else:
            groups = defaultdict(list)
            for row in revolut_rows:
                groups[row["Kezdés dátuma"][:7]].append(row)
        for period, rows in sorted(groups.items()):
            rows.sort(key=formats.revolut_sort_key)
            path = out / "revolut" / user_id / f"revolut_{period}.csv"
            written["revolut"].append(formats.write(path, formats.revolut_bytes(rows, mojibake=mojibake)))
    return written


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--start", type=date.fromisoformat, default=date(2023, 1, 1))
    ap.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    ap.add_argument("--from", dest="write_from", type=date.fromisoformat, default=None,
                    help="write only rows from this date on (the simulation still starts at --start)")
    ap.add_argument("--users", default=",".join(PERSONAS), help="comma-separated persona ids")
    ap.add_argument("--split", choices=["year", "month"], default="year")
    ap.add_argument("--out", type=Path, default=None, help="landing folder (default: LANDING_DIR from .env)")
    ap.add_argument("--mojibake", action="store_true", help="double-encode Revolut files like the real export")
    ap.add_argument("--clean", action="store_true", help="delete the users' existing generated files first")
    args = ap.parse_args(argv)

    out = args.out or get_settings().landing_dir
    users = [u.strip() for u in args.users.split(",") if u.strip()]
    unknown = [u for u in users if u not in PERSONAS]
    if unknown:
        ap.error(f"unknown persona(s): {', '.join(unknown)}; available: {', '.join(PERSONAS)}")
    if args.clean:
        for user_id in users:
            for bank in ("erste", "revolut"):
                shutil.rmtree(out / bank / user_id, ignore_errors=True)
    written = generate_household(users, args.start, args.end, args.seed, out, args.split, args.mojibake, args.write_from)
    for user_id, files in written.items():
        hh = household_of(user_id).household_id
        print(f"{user_id} ({hh}): {len(files['erste'])} Erste, {len(files['revolut'])} Revolut files")


if __name__ == "__main__":
    main()
