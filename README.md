# Személyes pénzügyi elemző – BI system

Personal finance BI homework (BME AUT, Üzleti Intelligencia, 2026 ősz).
It combines Erste and Revolut transactions (real and synthetic), MNB exchange rates and the KSH CPI into a
PostgreSQL warehouse. Transformations run in dbt, Dagster orchestrates the pipeline, and the reports are built in
Power BI.

See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) for the full design.

```
landing (files) → raw → stage → dwh (star schema) → mart → Power BI
        Python ingest      dbt                 dbt + Python ML
                  └──────── Dagster (schedules, sensor) ───────┘
```

## Prerequisites

- Docker Desktop
- [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and all dependencies.
- Power BI Desktop, for the reports.

## Setup

```powershell
copy .env.example .env          # then set the passwords in .env
docker compose up -d            # PostgreSQL 16, creates schemas raw/stage/dwh/mart + 'powerbi' role
uv sync                         # Python env + dependencies
uv run python -m finbi.db       # smoke test: lists the layer schemas
uv run --env-file .env dbt deps  --project-dir dbt/finbi --profiles-dir dbt/finbi
uv run --env-file .env dbt debug --project-dir dbt/finbi --profiles-dir dbt/finbi
```

dbt reads its credentials from environment variables, and `--env-file .env` passes them in. The Python code loads
`.env` by itself.

pgAdmin is optional. Start it with `docker compose --profile tools up -d` and open http://localhost:5050.
It connects to host `postgres`, port 5432.

> The init script in `docker/postgres/init/` only runs on the **first** start (empty volume).
> To recreate the database from scratch, run `docker compose down -v` and then `docker compose up -d`.

## Data

Put the original exports into the landing folder. It is git-ignored, so real data never gets committed.

| Folder | Content |
|---|---|
| `data/landing/erste/<user_id>/` | Erste CSV exports (UTF-16) |
| `data/landing/revolut/<user_id>/` | Revolut CSV exports (combined HUF + EUR statement) |
| `data/landing/mnb/` | MNB web service responses (written by the pipeline) |
| `data/landing/ksh/` | KSH STADAT CPI table, downloaded by hand (see below) |

The subfolder name is the user id, e.g. `data/landing/erste/anna/erste_2025.csv`. The user id must be listed in
`dbt/finbi/seeds/users.csv`.

**KSH CPI.** KSH blocks scripted downloads, so get the table by hand:
open [STADAT 1.2.1.2 (ara0040)](https://www.ksh.hu/stadat_files/ara/hu/ara0040.html), download it as CSV and save
it into `data/landing/ksh/`. Download it again each month after KSH publishes the new CPI.

### Loading into raw

```powershell
uv run python -m finbi.ingest                                # all sources: bank exports, MNB (web call), KSH
uv run python -m finbi.ingest transactions mnb               # some sources
uv run python -m finbi.ingest mnb --no-fetch                 # load archived MNB XML only
uv run python -m finbi.ingest transactions --full-refresh    # reload after regenerating the synthetic data
```

- Re-running is safe: a file already loaded (same SHA-256) is skipped. `raw.load_log` lists every load and
  `raw.rejected_rows` the rows that could not be read.
- Account numbers are stored only as keyed hashes (`HASH_KEY` in `.env`). Changing the key changes every hash,
  so reload with `--full-refresh` afterwards.
- MNB is fetched incrementally: only the days after the last loaded date, per currency.

### Transformations (dbt)

```powershell
uv run --env-file .env dbt build            --project-dir dbt/finbi --profiles-dir dbt/finbi   # seeds + models + tests
uv run --env-file .env dbt source freshness --project-dir dbt/finbi --profiles-dir dbt/finbi
```

The stage layer types and deduplicates the exports, matches transfers between your own accounts
(Erste → Revolut top-ups, transfers to yourself, pockets, currency exchanges) and between household members,
assigns categories, converts to HUF at the MNB rate, computes the inflation-adjusted value, and detects
recurring expenses. The matching tolerances are `vars` in `dbt/finbi/dbt_project.yml`.

The `dwh` layer is the star schema (`dim_*`, `fact_*`) and `mart` holds the report-ready tables. The ML
forecast is written by Python between two dbt runs (Dagster will run them in order):

```powershell
$D = "--project-dir", "dbt/finbi", "--profiles-dir", "dbt/finbi"
uv run --env-file .env dbt build @D --exclude "mart_forecast_comparison+"   # everything up to the forecast inputs
uv run --env-file .env python -m finbi.forecast                             # writes mart.forecast_ml
uv run --env-file .env dbt build @D -s "mart_forecast_comparison+"          # comparison, accuracy, budget
```

The forecast "as of" date is the last day with data; set `--vars "as_of_date: 2026-11-15"` to look back.
Erste exports have no balance column, so the daily balance is computed from one known balance (on any day)
and the transactions before and after it. Synthetic users' known balances are in `seeds/account_balance_anchors.csv`;
set your real ones in `.env` as `FINBI_BALANCE_ANCHORS` (see `.env.example`).

Recurring expenses (subscriptions, bills) are detected from the charges: at least 3 at a regular monthly or yearly
interval. For merchants in the *Előfizetések* category a few slipped charge dates are tolerated. What the data
cannot show yet – a yearly plan with one charge, a cancellation, a known next price – is set by hand:
`seeds/recurring_overrides.csv` for synthetic users, `FINBI_RECURRING_OVERRIDES` in `.env` for real ones
(format in `.env.example`; **quote the value with `'…'`**, merchant names contain spaces).

### Orchestration (Dagster)

```powershell
uv run dagster dev        # UI: http://localhost:3000 – asset graph, runs, dbt tests as asset checks
uv run dagster job execute -m finbi.orchestration.definitions -j full_pipeline   # one run without the UI
```

The whole pipeline is one asset graph: `raw/*` (Python ingest) → `stage/*` → `dwh/*` → `mart/*` (dbt) →
`ml/forecast_ml` (Python) → the forecast marts (dbt). While `dagster dev` runs:

| Trigger | Job | When |
|---|---|---|
| sensor `new_bank_export_sensor` | `transactions_pipeline`: new exports → raw → everything downstream | a new or re-exported CSV in `landing/erste` or `landing/revolut` (checked every minute) |
| schedule | `mnb_rates`: MNB rates → `dwh.fact_fx_rate` (incremental) | weekdays 12:30 |
| schedule | `ksh_cpi`: load a downloaded KSH file | the 15th, 9:00 |
| schedule | `full_pipeline`: every source, all models, the forecast | daily 2:00 |

Set `DAGSTER_HOME` in `.env` (see `.env.example`) so the run history survives a restart.

### Synthetic users

```powershell
uv run python -m finbi.generator --seed 42 --clean                 # 4 synthetic users (one 2-person household), 2023-01-01 → yesterday
uv run python -m finbi.generator --split month --from 2026-12-01   # only Dec 2026 as monthly files (sensor demo)
uv run python -m finbi.generator --help
```

The generator writes the exact Erste and Revolut export formats into `data/landing/<bank>/syn_*/`. Its output is
deterministic for a given seed.

## Power BI report

`powerbi/finance.pbip` is a Power BI **project** (text files, git-friendly): the semantic model in TMDL
(`finance.SemanticModel/definition`) and the report in PBIR JSON (`finance.Report/definition`).

1. Open `powerbi/finance.pbip` in Power BI Desktop.
2. **Refresh**. On the first refresh Power BI asks for the database login: choose *Database* and enter
   `powerbi` / `POWERBI_PASSWORD` from `.env` (the read-only role: it sees `dwh` and `mart` only).
   If it warns that the connection is not encrypted, accept: the database runs locally in Docker.
3. The server and database are the parameters `PgServer` (`localhost:5432`) and `PgDatabase` (`finbi`):
   *Transform data → Edit parameters*.

The imported data is stored in `powerbi/**/.pbi/cache.abf` – it contains real transactions, so it is git-ignored
(as are `localSettings.json` and exported `.pbix` files). After the pipeline has run, **Refresh** in Power BI
loads the new data.

| Page | What it answers |
|---|---|
| Áttekintő | Income, spending, net saving, savings rate and total balance across banks; compared with the previous year or the previous period of the same length; nominal or real (today's prices); spending over time by month / week / day |
| Kiadáselemzés | Where the money goes: fixed vs variable spending (drill down year → quarter → month → day), share per category group (donut + full list), weekday × category heatmap, top merchants; right-click → *Lefúrás* → transaction details |
| Pénzmozgás | Money between the banks: Erste → Revolut top-ups and their matching rate, income by source and spending by category per bank, the hidden cost of currency exchange vs the MNB rate |
| Tervezés | This month so far and its forecast (run-rate vs ML), cumulative spending against last month and the 12-month average, budget status per category group, recurring charges still due, forecast accuracy (MAPE) |
| Rendszeres kiadások | Detected subscriptions and bills: monthly fixed cost, annual subscription cost, price rises, new and cancelled items, next charge |
| Háztartás | A shared household: who paid how much (by month / week / day and by category group), the transfers between the members, and the fifty-fifty settlement |

Every page has the user (or household) and period slicers at the top; *Tranzakció részletek* is a hidden
drill-through page.

## Project layout

| Path | Content |
|---|---|
| `src/finbi/` | Python package: config, db, generator, ingest, forecast, orchestration |
| `dbt/finbi/` | dbt project: staging → intermediate → dwh → mart, seeds, tests |
| `tests/` | pytest unit tests: CSV/XML parsing |
| `powerbi/` | Power BI project (`.pbip`) |
| `docs/` | Documentation |
