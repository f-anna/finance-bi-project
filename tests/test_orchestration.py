"""The Dagster asset graph wires raw -> dbt -> Python forecast -> dbt (no DB access needed)."""

from dagster import AssetKey

from finbi.orchestration.definitions import defs

GRAPH = defs.resolve_asset_graph()
KEYS = set(GRAPH.get_all_asset_keys())


def parents(key: AssetKey) -> set[AssetKey]:
    return set(GRAPH.get(key).parent_keys)


def test_python_ingest_feeds_dbt_sources():
    # the Python raw assets have the same keys as the dbt sources: one graph, not two disconnected ones
    assert AssetKey(["raw", "erste_transactions"]) in parents(AssetKey(["stage", "stg_erste__transactions"]))
    assert AssetKey(["raw", "mnb_rates"]) in parents(AssetKey(["stage", "stg_mnb__rates"]))
    assert GRAPH.get(AssetKey(["raw", "ksh_cpi"])).is_materializable


def test_forecast_runs_between_the_two_dbt_parts():
    ml = AssetKey(["ml", "forecast_ml"])
    assert AssetKey(["mart", "mart_daily_spend"]) in parents(ml)
    assert ml in parents(AssetKey(["mart", "mart_forecast_comparison"]))


def test_layers_are_grouped():
    groups = {GRAPH.get(k).group_name for k in KEYS if GRAPH.get(k).is_materializable}
    assert {"raw", "stage", "dwh", "mart"} <= groups


def test_dbt_tests_become_asset_checks():
    checks = GRAPH.asset_check_keys
    assert any(c.asset_key == AssetKey(["dwh", "fact_transaction"]) for c in checks)
    assert len(checks) > 150


def test_jobs_schedules_and_sensor_exist():
    for job in ("full_pipeline", "transactions_pipeline", "mnb_rates", "ksh_cpi"):
        assert defs.resolve_job_def(job)
    assert {s.job_name for s in defs.schedules} == {"mnb_rates", "ksh_cpi", "full_pipeline"}
    assert defs.resolve_sensor_def("new_bank_export_sensor")


def test_sensor_starts_a_run_only_for_unloaded_files(tmp_path, monkeypatch):
    """Needs the database (raw.load_log), like the ingest idempotency test."""
    import dataclasses

    import psycopg
    import pytest
    from dagster import RunRequest, SkipReason, build_sensor_context

    import finbi.orchestration.definitions as d

    try:
        d.new_bank_exports()
    except psycopg.OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")

    settings = dataclasses.replace(d.get_settings(), landing_dir=tmp_path)
    monkeypatch.setattr(d, "get_settings", lambda: settings)
    sensor = defs.resolve_sensor_def("new_bank_export_sensor")

    assert isinstance(sensor(build_sensor_context()), SkipReason)  # empty landing folder

    (tmp_path / "erste" / "u1").mkdir(parents=True)
    (tmp_path / "erste" / "u1" / "export.csv").write_text("not loaded yet", encoding="utf8")
    first = sensor(build_sensor_context())
    assert isinstance(first, RunRequest)
    # the same file gives the same run key, so Dagster never starts a second run for it
    assert sensor(build_sensor_context()).run_key == first.run_key
