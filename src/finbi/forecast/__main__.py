"""uv run python -m finbi.forecast  – write mart.forecast_ml (run after dbt has built the mart layer)."""

from finbi.forecast.ml_forecast import run
from finbi.ingest.common import connect

if __name__ == "__main__":
    with connect() as conn:
        print(f"mart.forecast_ml: {run(conn)} rows")
