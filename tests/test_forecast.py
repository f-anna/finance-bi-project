from datetime import date, timedelta

import numpy as np
import pandas as pd

from finbi.forecast.ml_forecast import Origin, build_forecasts, forecast_remaining


def _weekly_series(days: int, weekend: float = 30_000, weekday: float = 5_000) -> pd.Series:
    start = date(2026, 1, 5)  # a Monday
    idx = [start + timedelta(days=i) for i in range(days)]
    return pd.Series([weekend if d.weekday() >= 5 else weekday for d in idx], index=idx, dtype=float)


def test_ets_learns_the_weekly_pattern():
    history = _weekly_series(140)
    total, model, n_train = forecast_remaining(history, 7)
    assert model.startswith("ETS")
    assert n_train == 140
    assert abs(total - (2 * 30_000 + 5 * 5_000)) < 2_000  # one week ahead ≈ one week of history


def test_short_history_falls_back_to_flat_average():
    history = pd.Series([10_000.0] * 20, index=[date(2026, 1, 1) + timedelta(days=i) for i in range(20)])
    total, model, _ = forecast_remaining(history, 10)
    assert model.startswith("flat")
    assert total == 100_000


def test_no_days_left_means_nothing_left_to_spend():
    assert forecast_remaining(_weekly_series(100), 0)[0] == 0


def test_forecast_is_never_negative():
    history = pd.Series(np.r_[np.full(100, 50_000.0), np.zeros(40)],
                        index=[date(2026, 1, 1) + timedelta(days=i) for i in range(140)])
    assert forecast_remaining(history, 20)[0] >= 0


def test_split_across_categories_by_recent_share():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(120)]
    daily = pd.DataFrame(
        [("u", "food", d, 3_000.0) for d in days] + [("u", "fun", d, 1_000.0) for d in days],
        columns=["user_key", "category_key", "spend_date", "variable_spend_huf"],
    )
    out = build_forecasts(daily, [Origin(date(2026, 4, 20), date(2026, 4, 30))]).set_index("category_key")
    assert abs(out.loc["food", "variable_remaining_ml_huf"] / out.loc["fun", "variable_remaining_ml_huf"] - 3) < 0.01
    assert abs(out["variable_remaining_ml_huf"].sum() - 40_000) < 1_000  # 10 days × 4,000
