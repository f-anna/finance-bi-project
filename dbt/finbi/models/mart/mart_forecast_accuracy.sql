-- Backtest accuracy per user and method, on the month total (all categories): absolute percentage error per
-- backtest month and its mean (MAPE). Category-level errors are not averaged: small categories give huge
-- percentages that say little.
with monthly as (
    select
        user_key,
        origin_date,
        month_start,
        sum(forecast_runrate_huf)   as forecast_runrate_huf,
        sum(forecast_ml_huf)        as forecast_ml_huf,
        sum(actual_month_huf)       as actual_month_huf
    from {{ ref('mart_forecast_comparison') }}
    where is_backtest
    group by 1, 2, 3
),

errors as (
    select
        *,
        abs(forecast_runrate_huf - actual_month_huf) / nullif(actual_month_huf, 0) as ape_runrate,
        abs(forecast_ml_huf - actual_month_huf) / nullif(actual_month_huf, 0)      as ape_ml
    from monthly
)

select
    user_key,
    origin_date,
    month_start,
    to_char(month_start, 'YYYYMMDD')::int                                  as month_date_key,
    actual_month_huf,
    forecast_runrate_huf,
    forecast_ml_huf,
    ape_runrate,
    ape_ml,
    avg(ape_runrate) over (partition by user_key)                          as mape_runrate,
    avg(ape_ml) over (partition by user_key)                               as mape_ml,
    case when avg(ape_ml) over (partition by user_key) < avg(ape_runrate) over (partition by user_key)
         then 'ML (ETS)' else 'Run-rate' end                               as better_method
from errors
