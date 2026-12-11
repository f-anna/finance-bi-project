-- Run-rate forecast of the month's spending per user × category, for the current month and the backtest months.
--
--   forecast = spent so far this month (up to the origin date)
--            + recurring charges still expected this month (mart_recurring_calendar)
--            + average daily VARIABLE spending over the trailing N days × days left in the month
--
-- For backtest origins actual_month_huf is the month's real total, so the error can be measured.

{%- set window = var('runrate_window_days') %}

with origins as (
    select * from {{ ref('mart_forecast_origins') }}
),

daily as (
    select * from {{ ref('mart_daily_spend') }}
),

mtd as (
    select o.origin_date, d.user_key, d.category_key, sum(d.spend_huf) as mtd_huf
    from origins o
    join daily d on d.spend_date between o.month_start and o.origin_date
    group by 1, 2, 3
),

variable_rate as (
    select o.origin_date, d.user_key, d.category_key, sum(d.variable_spend_huf) / {{ window }}.0 as avg_daily_variable_huf
    from origins o
    join daily d on d.spend_date between o.origin_date - {{ window - 1 }} and o.origin_date
    group by 1, 2, 3
),

fixed_remaining as (
    select origin_date, user_key, category_key, sum(remaining_amount_huf) as fixed_remaining_huf
    from {{ ref('mart_recurring_calendar') }}
    group by 1, 2, 3
),

actual as (
    select o.origin_date, d.user_key, d.category_key, sum(d.spend_huf) as actual_month_huf
    from origins o
    join daily d on d.spend_date between o.month_start and o.month_end
    where o.is_backtest
    group by 1, 2, 3
),

keys as (
    select origin_date, user_key, category_key from mtd
    union select origin_date, user_key, category_key from variable_rate
    union select origin_date, user_key, category_key from fixed_remaining
    union select origin_date, user_key, category_key from actual
)

select
    k.origin_date,
    o.month_start,
    o.is_backtest,
    to_char(o.month_start, 'YYYYMMDD')::int                                        as month_date_key,
    k.user_key,
    k.category_key,
    (o.month_end - o.origin_date)                                                  as days_remaining,
    coalesce(m.mtd_huf, 0)                                                         as mtd_huf,
    coalesce(f.fixed_remaining_huf, 0)                                             as fixed_remaining_huf,
    coalesce(v.avg_daily_variable_huf, 0) * (o.month_end - o.origin_date)          as variable_remaining_huf,
    coalesce(m.mtd_huf, 0) + coalesce(f.fixed_remaining_huf, 0)
      + coalesce(v.avg_daily_variable_huf, 0) * (o.month_end - o.origin_date)      as forecast_huf,
    a.actual_month_huf
from keys k
join origins o using (origin_date)
left join mtd m using (origin_date, user_key, category_key)
left join variable_rate v using (origin_date, user_key, category_key)
left join fixed_remaining f using (origin_date, user_key, category_key)
left join actual a using (origin_date, user_key, category_key)
