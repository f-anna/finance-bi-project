"""Python ML forecast of the rest of the month's variable spending (statsmodels ETS), for the current month
and the backtest months.

It forecasts only the part the run-rate method forecasts with a flat daily average: VARIABLE spending
for the days left in the month. The month-to-date spending and the recurring charges still due are the same
for both methods (dbt adds them in mart_forecast_comparison), so the comparison isolates the method.

Per user and origin date:
1. daily variable spending (all categories) up to the origin, zero-filled, last `TRAIN_DAYS` days;
2. Holt-Winters exponential smoothing with additive weekly seasonality (no trend: spending has no lasting
   daily trend, and a trend over a few weeks extrapolates badly);
3. the forecast for the remaining days, clipped at 0, is split across categories by their share of variable
   spending over the same trailing window the run-rate uses.

Reads mart.mart_forecast_origins and mart.mart_daily_spend, writes mart.forecast_ml (replaced each run).

    uv run python -m finbi.forecast
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd
import psycopg
from statsmodels.tsa.holtwinters import ExponentialSmoothing

TRAIN_DAYS = 365
MIN_TRAIN_DAYS = 56  # 8 weeks: fewer than that and the weekly pattern cannot be estimated -> flat average
SHARE_WINDOW_DAYS = 90
MODEL_NAME = "ETS (additive weekly seasonality)"

DDL = """
create table if not exists mart.forecast_ml (
    origin_date                  date not null,
    user_key                     text not null,
    category_key                 text not null,
    variable_remaining_ml_huf    numeric not null,
    model                        text not null,
    train_days                   integer not null,
    created_at                   timestamptz not null default now(),
    primary key (origin_date, user_key, category_key)
)
"""


@dataclass(frozen=True)
class Origin:
    origin_date: date
    month_end: date

    @property
    def days_remaining(self) -> int:
        return (self.month_end - self.origin_date).days


def forecast_remaining(history: pd.Series, days_ahead: int) -> tuple[float, str, int]:
    """Total variable spending expected over the next `days_ahead` days.

    `history` is a daily, zero-filled series ending on the origin date.
    Returns (total, model name, number of training days).
    """
    if days_ahead <= 0:
        return 0.0, MODEL_NAME, len(history)
    y = history.iloc[-TRAIN_DAYS:].astype(float)
    if len(y) < MIN_TRAIN_DAYS or y.sum() == 0:
        return float(y.mean() * days_ahead) if len(y) else 0.0, "flat average (short history)", len(y)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # convergence warnings on sparse series are expected and harmless here
        fit = ExponentialSmoothing(y.to_numpy(), trend=None, seasonal="add", seasonal_periods=7,
                                   initialization_method="estimated").fit()
        path = fit.forecast(days_ahead)
    return float(np.clip(path, 0, None).sum()), MODEL_NAME, len(y)


def category_shares(daily: pd.DataFrame, origin: date) -> pd.Series:
    """Each category's share of variable spending over the trailing window ending on the origin."""
    start = origin - timedelta(days=SHARE_WINDOW_DAYS - 1)
    window = daily[(daily["spend_date"] >= start) & (daily["spend_date"] <= origin)]
    by_cat = window.groupby("category_key")["variable_spend_huf"].sum()
    by_cat = by_cat[by_cat > 0]
    return by_cat / by_cat.sum() if by_cat.sum() > 0 else by_cat


def build_forecasts(daily: pd.DataFrame, origins: list[Origin]) -> pd.DataFrame:
    """daily: user_key, category_key, spend_date, variable_spend_huf (sparse). One row per origin × user × category."""
    rows = []
    for user_key, user_daily in daily.groupby("user_key"):
        totals = user_daily.groupby("spend_date")["variable_spend_huf"].sum()
        first_day = totals.index.min()
        for o in origins:
            if first_day > o.origin_date:
                continue
            idx = pd.date_range(first_day, o.origin_date, freq="D").date
            history = totals.reindex(idx, fill_value=0.0)
            total, model, n_train = forecast_remaining(history, o.days_remaining)
            for category_key, share in category_shares(user_daily, o.origin_date).items():
                rows.append((o.origin_date, user_key, category_key, round(total * share, 2), model, n_train))
    return pd.DataFrame(rows, columns=["origin_date", "user_key", "category_key", "variable_remaining_ml_huf",
                                       "model", "train_days"])


def run(conn: psycopg.Connection) -> int:
    origins = [Origin(o, e) for o, e in conn.execute(
        "select origin_date, month_end from mart.mart_forecast_origins order by origin_date").fetchall()]
    records = conn.execute(
        "select user_key, category_key, spend_date, variable_spend_huf from mart.mart_daily_spend").fetchall()
    daily = pd.DataFrame(records, columns=["user_key", "category_key", "spend_date", "variable_spend_huf"])
    daily["variable_spend_huf"] = daily["variable_spend_huf"].astype(float)
    result = build_forecasts(daily, origins)
    with conn.transaction():
        conn.execute(DDL)
        conn.execute("delete from mart.forecast_ml")
        with conn.cursor().copy("copy mart.forecast_ml (origin_date, user_key, category_key, variable_remaining_ml_huf,"
                                " model, train_days) from stdin") as cp:
            for row in result.itertuples(index=False):
                cp.write_row(tuple(row))
    return len(result)
