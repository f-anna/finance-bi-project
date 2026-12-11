"""Dagster code location: the whole pipeline as one asset graph.

    landing files ──► raw (Python ingest) ──► dbt: stage → dwh → mart inputs ──► forecast_ml (Python)
                                                                              └──► dbt: forecast marts

    uv run dagster dev        # UI on http://localhost:3000, schedules and the sensor run while it is up

The dbt project is split into two asset definitions because the Python forecast sits between them:
`dbt_core` (everything except the marts that read the forecast) and `dbt_forecast_marts`
(mart_forecast_comparison and downstream). dbt tests become Dagster asset checks.
"""


import hashlib
from collections.abc import Iterator, Mapping
from typing import Any

from dagster import (
    AssetExecutionContext,
    AssetKey,
    AssetSelection,
    AssetSpec,
    DefaultScheduleStatus,
    DefaultSensorStatus,
    Definitions,
    Failure,
    MaterializeResult,
    RetryPolicy,
    RunRequest,
    ScheduleDefinition,
    SensorEvaluationContext,
    SkipReason,
    asset,
    define_asset_job,
    multi_asset,
    sensor,
)
from dagster_dbt import DagsterDbtTranslator, DbtCliResource, DbtProject, dbt_assets

from finbi.config import DBT_PROJECT_DIR, get_settings  # importing config loads .env for dbt as well
from finbi.forecast.ml_forecast import run as run_ml_forecast
from finbi.ingest import banks, ksh, mnb
from finbi.ingest.common import LoadResult, connect, ensure_tables, file_sha256

TIMEZONE = "Europe/Budapest"
FORECAST_MARTS = "mart_forecast_comparison+"

# ---------------------------------------------------------------- raw: Python ingest
RAW_ERSTE = AssetKey(["raw", "erste_transactions"])  # same keys as the dbt sources -> one lineage graph
RAW_REVOLUT = AssetKey(["raw", "revolut_transactions"])
RAW_MNB = AssetKey(["raw", "mnb_rates"])
RAW_KSH = AssetKey(["raw", "ksh_cpi"])
FORECAST_ML = AssetKey(["ml", "forecast_ml"])


def _summary(results: list[LoadResult]) -> dict[str, Any]:
    return {
        "files_loaded": sum(r.status == "loaded" for r in results),
        "files_skipped": sum(r.status == "skipped" for r in results),
        "rows_loaded": sum(r.rows for r in results),
        "rows_rejected": sum(r.rejected for r in results),
    }


def _check(context: AssetExecutionContext, results: list[LoadResult]) -> None:
    for r in results:
        if r.status != "skipped":
            context.log.info(f"{r.status} {r.file}: {r.rows} rows {r.message}")
    if failed := [r for r in results if r.status == "failed"]:
        raise Failure(description="; ".join(f"{r.file}: {r.message}" for r in failed))


@multi_asset(
    specs=[
        AssetSpec(RAW_ERSTE, group_name="raw", description="Erste exports (landing/erste/<user>/*.csv)"),
        AssetSpec(RAW_REVOLUT, group_name="raw", description="Revolut exports (landing/revolut/<user>/*.csv)"),
    ],
    can_subset=False,
)
def raw_transactions(context: AssetExecutionContext) -> Iterator[MaterializeResult]:
    """New bank exports -> raw. Files already in raw.load_log (same SHA-256) are skipped."""
    with connect() as conn:
        ensure_tables(conn, [banks.ERSTE_TABLE, banks.REVOLUT_TABLE])
        results = banks.ingest_transactions(conn, get_settings())
    _check(context, results)
    for key, bank in ((RAW_ERSTE, "erste"), (RAW_REVOLUT, "revolut")):
        yield MaterializeResult(asset_key=key, metadata=_summary([r for r in results if r.source == bank]))


@asset(key=RAW_MNB, group_name="raw", retry_policy=RetryPolicy(max_retries=3, delay=60),
       description="MNB official exchange rates: fetches the missing days from the SOAP service, archives the XML.")
def raw_mnb_rates(context: AssetExecutionContext) -> MaterializeResult:
    with connect() as conn:
        ensure_tables(conn, [mnb.MNB_TABLE])
        results = mnb.ingest_mnb(conn, get_settings(), do_fetch=True)
    _check(context, results)
    return MaterializeResult(metadata=_summary(results))


@asset(key=RAW_KSH, group_name="raw",
       description="KSH CPI (STADAT ara0040). KSH blocks scripted downloads: drop the CSV into landing/ksh.")
def raw_ksh_cpi(context: AssetExecutionContext) -> MaterializeResult:
    with connect() as conn:
        ensure_tables(conn, [ksh.KSH_TABLE])
        results = ksh.ingest_ksh(conn, get_settings())
    _check(context, results)
    return MaterializeResult(metadata=_summary(results))


# ---------------------------------------------------------------- dbt
dbt_project = DbtProject(project_dir=DBT_PROJECT_DIR, profiles_dir=DBT_PROJECT_DIR)
dbt_project.prepare_if_dev()  # `dagster dev` re-parses the dbt project on start


class FinbiTranslator(DagsterDbtTranslator):
    """dbt models are grouped by layer folder (staging + intermediate -> stage, dwh, mart)."""

    def get_asset_spec(self, manifest: Mapping[str, Any], unique_id: str, project: DbtProject | None) -> AssetSpec:
        spec = super().get_asset_spec(manifest, unique_id, project)
        props = manifest.get("nodes", {}).get(unique_id)
        if props is None:  # sources keep their default key (raw/..., ml/...)
            return spec
        fqn = props.get("fqn", [])
        layer = fqn[1] if props.get("resource_type") == "model" and len(fqn) > 2 else "seeds"
        return spec.replace_attributes(group_name={"staging": "stage", "intermediate": "stage"}.get(layer, layer))


translator = FinbiTranslator()


@dbt_assets(manifest=dbt_project.manifest_path, project=dbt_project, exclude=FORECAST_MARTS,
            dagster_dbt_translator=translator, name="dbt_core")
def dbt_core(context: AssetExecutionContext, dbt: DbtCliResource):
    """dbt build: seeds, stage, dwh and the marts up to the forecast inputs, with their tests."""
    yield from dbt.cli(["build"], context=context).stream()


@asset(key=FORECAST_ML, group_name="mart", deps=[AssetKey(["mart", "mart_daily_spend"]), AssetKey(["mart", "mart_forecast_origins"])],
       description="ETS forecast of the remaining variable spending per origin × user × category (Python).")
def forecast_ml(context: AssetExecutionContext) -> MaterializeResult:
    with connect() as conn:
        rows = run_ml_forecast(conn)
    context.log.info(f"mart.forecast_ml: {rows} rows")
    return MaterializeResult(metadata={"rows": rows})


@dbt_assets(manifest=dbt_project.manifest_path, project=dbt_project, select=FORECAST_MARTS,
            dagster_dbt_translator=translator, name="dbt_forecast_marts")
def dbt_forecast_marts(context: AssetExecutionContext, dbt: DbtCliResource):
    """dbt build: forecast comparison, backtest accuracy, budget vs actual (they read mart.forecast_ml)."""
    yield from dbt.cli(["build"], context=context).stream()


# ---------------------------------------------------------------- jobs, schedules, sensor
everything = AssetSelection.all()
full_pipeline = define_asset_job("full_pipeline", selection=everything,
                                 description="Ingest every source, then rebuild all models and the forecast.")
transactions_pipeline = define_asset_job(
    "transactions_pipeline", selection=AssetSelection.assets(RAW_ERSTE, RAW_REVOLUT).downstream(),
    description="New bank exports -> raw -> everything downstream (started by the landing-folder sensor).")
mnb_rates_job = define_asset_job(
    "mnb_rates", selection=AssetSelection.assets(RAW_MNB, AssetKey(["stage", "stg_mnb__rates"]),
                                     AssetKey(["stage", "int_fx_daily_filled"]), AssetKey(["dwh", "fact_fx_rate"])),
    description="Today's MNB rates into raw and the incremental dwh.fact_fx_rate.")
ksh_cpi_job = define_asset_job("ksh_cpi", selection=AssetSelection.assets(RAW_KSH),
                               description="Load a newly downloaded KSH CPI file.")

schedules = [
    # MNB publishes around 11:00 on working days
    ScheduleDefinition(job=mnb_rates_job, cron_schedule="30 12 * * 1-5", execution_timezone=TIMEZONE,
                       default_status=DefaultScheduleStatus.RUNNING),
    # KSH publishes the CPI around the 10th–15th of the month
    ScheduleDefinition(job=ksh_cpi_job, cron_schedule="0 9 15 * *", execution_timezone=TIMEZONE,
                       default_status=DefaultScheduleStatus.RUNNING),
    ScheduleDefinition(job=full_pipeline, cron_schedule="0 2 * * *", execution_timezone=TIMEZONE,
                       default_status=DefaultScheduleStatus.RUNNING),
]


def new_bank_exports() -> list[str]:
    """Landing bank files whose content (SHA-256) is not in raw.load_log yet."""
    files = banks.discover(get_settings().landing_dir)
    with connect() as conn:
        loaded = {sha for (sha,) in conn.execute(
            "select file_sha256 from raw.load_log where source in ('erste', 'revolut')").fetchall()}
    return sorted(sha for sha in (file_sha256(path) for _, _, path in files) if sha not in loaded)


@sensor(job=transactions_pipeline, minimum_interval_seconds=60, default_status=DefaultSensorStatus.RUNNING)
def new_bank_export_sensor(context: SensorEvaluationContext):
    """Starts the transactions pipeline when a new or re-exported bank CSV appears in landing/erste|revolut.

    The run key is the set of new files' hashes: the same files never start a second run (a failed run is
    retried by the nightly full pipeline or by hand).
    """
    new = new_bank_exports()
    if not new:
        return SkipReason("no new bank exports")
    run_key = hashlib.sha256("|".join(new).encode()).hexdigest()[:16]
    return RunRequest(run_key=run_key, tags={"new_files": str(len(new))})


defs = Definitions(
    assets=[raw_transactions, raw_mnb_rates, raw_ksh_cpi, dbt_core, forecast_ml, dbt_forecast_marts],
    jobs=[full_pipeline, transactions_pipeline, mnb_rates_job, ksh_cpi_job],
    schedules=schedules,
    sensors=[new_bank_export_sensor],
    resources={"dbt": DbtCliResource(project_dir=dbt_project, profiles_dir=str(DBT_PROJECT_DIR))},
)
