-- Price level per month, chained from KSH's month-on-month index, rebased so that the latest published
-- month = 100. deflator_to_latest turns a forint amount of that month into "today's forints".
-- Months after the latest published one (KSH publishes ~2 weeks after month end) use the latest level
-- and are flagged is_estimated.

with cpi as (
    select month, cpi_mom, cpi_yoy from {{ ref('stg_ksh__cpi') }} where cpi_mom is not null
),

chained as (
    select
        month,
        cpi_mom,
        cpi_yoy,
        exp(sum(ln(cpi_mom / 100.0)) over (order by month)) as level
    from cpi
),

latest as (
    select month as latest_month, level as latest_level from chained order by month desc limit 1
),

months as (
    select generate_series((select min(month) from cpi),
                           date_trunc('month', current_date)::date, interval '1 month')::date as month
)

select
    m.month,
    c.cpi_mom,
    c.cpi_yoy,
    round(coalesce(c.level, l.latest_level) / l.latest_level * 100, 4)  as price_level,
    coalesce(l.latest_level / c.level, 1)                               as deflator_to_latest,
    c.month is null                                                     as is_estimated,
    l.latest_month
from months m
cross join latest l
left join chained c on c.month = m.month
