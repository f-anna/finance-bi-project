-- One MNB rate for every calendar day and currency (+ HUF = 1).
-- MNB publishes no rate on weekends and holidays: those days take the last published rate (is_filled = true);
-- days before the first published rate take the first one.

with rates as (
    select rate_date, currency, rate_per_unit from {{ ref('stg_mnb__rates') }}
),

days as (
    select generate_series(least(min(rate_date), date '{{ var("history_start") }}'),
                           greatest(max(rate_date), current_date), interval '1 day')::date as rate_date
    from rates
),

grid as (
    select d.rate_date, c.currency
    from days d
    cross join (select distinct currency from rates) c
),

joined as (
    select
        g.rate_date,
        g.currency,
        r.rate_per_unit,
        r.rate_date as published_date,
        count(r.rate_per_unit) over (partition by g.currency order by g.rate_date) as fill_group
    from grid g
    left join rates r on r.rate_date = g.rate_date and r.currency = g.currency
),

filled as (
    select
        rate_date,
        currency,
        first_value(rate_per_unit) over w   as rate_per_unit,
        first_value(published_date) over w  as published_date,
        rate_per_unit is null               as is_filled
    from joined
    window w as (partition by currency, fill_group order by rate_date)
),

first_rate as (
    select distinct on (currency) currency, rate_per_unit, rate_date
    from rates
    order by currency, rate_date
)

select
    f.rate_date,
    f.currency,
    coalesce(f.rate_per_unit, fr.rate_per_unit)   as rate_per_unit,
    coalesce(f.published_date, fr.rate_date)      as published_date,
    f.is_filled
from filled f
join first_rate fr using (currency)

union all

select rate_date, 'HUF', 1::numeric, rate_date, false
from days
