"""The synthetic generator must be deterministic and write the real exports' file formats."""

import csv
import io
from datetime import date

from finbi.generator.generate import generate_user
from finbi.generator.simulate import ERSTE_COLUMNS, REVOLUT_COLUMNS

START, END = date(2025, 1, 1), date(2025, 6, 30)


def _run(tmp_path, user="syn_eszter", **kw):
    return generate_user(user, START, END, seed=7, out=tmp_path, **kw)


def test_same_seed_same_bytes(tmp_path):
    a = _run(tmp_path / "a")
    b = _run(tmp_path / "b")
    for bank in ("erste", "revolut"):
        assert [p.read_bytes() for p in a[bank]] == [p.read_bytes() for p in b[bank]]


def test_erste_format(tmp_path):
    path = _run(tmp_path)["erste"][0]
    raw = path.read_bytes()
    assert raw.startswith(b"\xff\xfe")                       # UTF-16 LE BOM
    text = raw.decode("utf-16")
    assert "\r\n" not in text and text.endswith("\n")       # LF, trailing newline
    assert text.splitlines()[0] == ",".join(f'"{c}"' for c in ERSTE_COLUMNS)  # every field quoted
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows and all(r["Devizanem"] == "HUF" for r in rows)
    # amounts: whole forints, NBSP thousands separator
    assert any("\xa0" in r["Összeg"] for r in rows)
    assert all("." not in r["Összeg"] and "," not in r["Összeg"] for r in rows)


def test_revolut_format(tmp_path):
    path = _run(tmp_path)["revolut"][0]
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw and not raw.endswith(b"\n")
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"), newline="")))
    assert tuple(rows[0].keys()) == REVOLUT_COLUMNS
    # the two legs of each currency exchange share one start timestamp
    legs: dict[str, int] = {}
    for r in rows:
        if r["Típus"] == "Átváltás":
            legs[r["Kezdés dátuma"]] = legs.get(r["Kezdés dátuma"], 0) + 1
    assert legs and all(n == 2 for n in legs.values())


def test_revolut_mojibake_roundtrip(tmp_path):
    clean = _run(tmp_path / "clean")["revolut"][0].read_bytes()
    broken = _run(tmp_path / "broken", mojibake=True)["revolut"][0].read_bytes()
    assert broken != clean
    assert broken.decode("utf-8").encode("latin-1") == clean     # the repair the ingest will apply


def test_topups_have_erste_counterpart(tmp_path):
    out = _run(tmp_path)
    erste = [r for p in out["erste"] for r in csv.DictReader(io.StringIO(p.read_text("utf-16")))]
    revolut = [r for p in out["revolut"] for r in csv.DictReader(io.StringIO(p.read_text("utf-8"), newline=""))]
    # Erste books top-ups days later, so only compare those well before the end of the range
    cutoff_erste, cutoff_revolut = "2025.06.20", "2025-06-20"
    n_erste = sum(r["Partner név"].startswith("Revolut**") and r["Tranzakció dátuma és ideje"] < cutoff_erste for r in erste)
    n_revolut = sum(r["Típus"] == "Feltöltés" and r["Kezdés dátuma"] < cutoff_revolut for r in revolut)
    assert n_revolut > 0 and 0.95 * n_revolut <= n_erste <= n_revolut


def test_monthly_file_matches_yearly_rows(tmp_path):
    yearly = _run(tmp_path / "y")["erste"][0].read_text("utf-16").splitlines()[1:]
    monthly = generate_user("syn_eszter", START, END, seed=7, out=tmp_path / "m", split="month",
                            write_from=date(2025, 6, 1))["erste"]
    june = [line for p in monthly for line in p.read_text("utf-16").splitlines()[1:]]
    assert june and set(june) <= set(yearly)


def test_household_transfers_appear_on_both_sides(tmp_path):
    from finbi.generator.generate import generate_household

    out = generate_household(["syn_eszter", "syn_akos"], START, END, seed=7, out=tmp_path)
    eszter = [r for p in out["syn_eszter"]["erste"] for r in csv.DictReader(io.StringIO(p.read_text("utf-16")))]
    akos = [r for p in out["syn_akos"]["erste"] for r in csv.DictReader(io.StringIO(p.read_text("utf-16")))]
    eszter_account = eszter[0]["Számlaszám"]
    sent = [r for r in akos if r["Partner számlaszáma"] == eszter_account and r["Összeg"].startswith("-")]
    received = [r for r in eszter if r["Partner számlaszáma"] == akos[0]["Számlaszám"]]
    assert sent and len(sent) == len(received)
    assert sorted(r["Összeg"].lstrip("-") for r in sent) == sorted(r["Összeg"] for r in received)


def test_household_seed_matches_generator():
    """dbt/finbi/seeds/households.csv must agree with the generator's households."""
    from pathlib import Path

    from finbi.generator.personas import PERSONAS, household_of

    seed = Path(__file__).parents[1] / "dbt" / "finbi" / "seeds" / "households.csv"
    rows = list(csv.DictReader(seed.read_text("utf-8").splitlines()))
    by_user = {r["user_id"]: r["household_id"] for r in rows}
    for user_id in PERSONAS:
        assert by_user[user_id] == household_of(user_id).household_id


def test_subscriptions_are_monthly_with_price_rise(tmp_path):
    from datetime import datetime
    from itertools import pairwise

    out = generate_user("syn_akos", date(2025, 1, 1), date(2025, 12, 31), seed=7, out=tmp_path)
    rows = [r for p in out["erste"] for r in csv.DictReader(io.StringIO(p.read_text("utf-16")))]
    spotify = sorted((datetime.strptime(r["Tranzakció dátuma és ideje"], "%Y.%m.%d %H:%M:%S"), r["Összeg"])
                     for r in rows if r["Partner név"].startswith("Spotify P"))
    assert len(spotify) >= 11
    gaps = [(b[0] - a[0]).days for a, b in pairwise(spotify)]
    assert all(25 <= g <= 35 for g in gaps)   # billing day drifts ±1 day; February is short
    assert spotify[0][1] == "-1\xa0690" and spotify[-1][1] == "-1\xa0990"   # price rise in June 2025
    assert len({r["Partner név"] for r in rows if r["Partner név"].startswith("Spotify P")}) > 1  # codes change
