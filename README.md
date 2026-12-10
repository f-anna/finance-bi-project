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
| `data/landing/ksh/` | KSH STADAT CPI table |

The subfolder name is the user id, e.g. `data/landing/erste/anna/erste_2025.csv`.

### Synthetic users

```powershell
uv run python -m finbi.generator --seed 42 --clean                 # 4 synthetic users (one 2-person household), 2023-01-01 → yesterday
uv run python -m finbi.generator --split month --from 2026-12-01   # only Dec 2026 as monthly files (sensor demo)
uv run python -m finbi.generator --help
```

The generator writes the exact Erste and Revolut export formats into `data/landing/<bank>/syn_*/`. Its output is
deterministic for a given seed.

## Power BI connection

- **Connector:** PostgreSQL database.
- **Server:** `localhost:5432`
- **Database:** `finbi`
- **User:** `powerbi`. Its password is `POWERBI_PASSWORD` in `.env`. This user is read-only and can see the `dwh` and `mart` schemas.

## Project layout

| Path | Content |
|---|---|
| `src/finbi/` | Python package: config, db, generator, ingest, forecast, orchestration |
| `dbt/finbi/` | dbt project: staging → intermediate → dwh → mart, seeds, tests |
| `tests/` | pytest unit tests: CSV/XML parsing |
| `powerbi/` | Power BI project (`.pbip`) |
| `docs/` | Documentation |
