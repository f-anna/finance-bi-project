-- Run-rate vs ML forecast per origin × user × category. Both share the month-to-date spending and the
-- recurring charges still due; they differ only in the forecast of the remaining VARIABLE spending.
select
    r.origin_date,
    r.month_start,
    r.month_date_key,
    r.is_backtest,
    r.user_key,
    r.category_key,
    r.days_remaining,
    r.mtd_huf,
    r.fixed_remaining_huf,
    r.variable_remaining_huf                                           as variable_remaining_runrate_huf,
    coalesce(ml.variable_remaining_ml_huf, 0)                          as variable_remaining_ml_huf,
    r.forecast_huf                                                     as forecast_runrate_huf,
    r.mtd_huf + r.fixed_remaining_huf + coalesce(ml.variable_remaining_ml_huf, 0) as forecast_ml_huf,
    case when r.is_backtest then coalesce(r.actual_month_huf, 0) end   as actual_month_huf,
    ml.model                                                           as ml_model
from {{ ref('mart_forecast_runrate') }} r
left join {{ source('ml', 'forecast_ml') }} ml using (origin_date, user_key, category_key)
