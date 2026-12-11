-- The forecast "as of" dates: the current one (last day with data, or var as_of_date) and, for the backtest,
-- the same day of each of the previous N complete months. Each origin forecasts its own month's total.

{%- set n = var('backtest_months') %}

with as_of as (
    select coalesce(
        {% if var('as_of_date', none) %}date '{{ var("as_of_date") }}'{% else %}null::date{% endif %},
        (select max(transaction_at)::date from {{ ref('fact_transaction') }})
    ) as as_of_date
),

origins as (
    select
        k                                                               as months_back,
        (date_trunc('month', as_of_date) - make_interval(months => k))::date as month_start,
        as_of_date
    from as_of
    cross join generate_series(0, {{ n }}) as k
)

select
    months_back,
    months_back > 0                                                     as is_backtest,
    month_start,
    (month_start + interval '1 month - 1 day')::date                    as month_end,
    -- same day of month as the current origin, clamped to the month's length
    (month_start + (least(extract(day from as_of_date)::int,
                          extract(day from month_start + interval '1 month - 1 day')::int) - 1))::date as origin_date,
    as_of_date
from origins
