-- Personal monthly KPIs, consolidated across banks (internal movements excluded), nominal and real.
-- Per user × month, from the user's first month to the as-of month (months without activity are 0).
-- Ratios (savings rate, changes) are computed here because they cannot be summed in a report.

with tx as (
    select f.*, d.month_start
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_date') }} d using (date_key)
),

as_of as (
    select max(as_of_date) as as_of_date from {{ ref('mart_forecast_origins') }}
),

months as (
    select u.user_key, m::date as month_start
    from (select user_key, min(month_start) as first_month from tx group by user_key) u
    cross join as_of a
    cross join generate_series(u.first_month, date_trunc('month', a.as_of_date), interval '1 month') as m
),

agg as (
    select
        user_key,
        month_start,
        coalesce(sum(income_huf), 0)                                              as income_huf,
        coalesce(sum(spend_huf), 0)                                               as spend_huf,
        coalesce(sum(income_huf_real), 0)                                         as income_huf_real,
        coalesce(sum(spend_huf_real), 0)                                          as spend_huf_real,
        coalesce(sum(spend_huf) filter (where is_recurring), 0)                   as fixed_spend_huf,
        coalesce(sum(amount_huf) filter (where internal_scope = 'household' and amount_huf < 0), 0) * -1
                                                                                  as sent_to_household_huf,
        coalesce(sum(amount_huf) filter (where internal_scope = 'household' and amount_huf > 0), 0)
                                                                                  as received_from_household_huf,
        count(*) filter (where direction = 'expense')                             as expense_count
    from tx
    group by user_key, month_start
),

kpi as (
    select
        m.user_key,
        m.month_start,
        coalesce(a.income_huf, 0)                         as income_huf,
        coalesce(a.spend_huf, 0)                          as spend_huf,
        coalesce(a.income_huf, 0) - coalesce(a.spend_huf, 0) as net_huf,
        coalesce(a.income_huf_real, 0)                    as income_huf_real,
        coalesce(a.spend_huf_real, 0)                     as spend_huf_real,
        coalesce(a.income_huf_real, 0) - coalesce(a.spend_huf_real, 0) as net_huf_real,
        coalesce(a.fixed_spend_huf, 0)                    as fixed_spend_huf,
        coalesce(a.spend_huf, 0) - coalesce(a.fixed_spend_huf, 0) as variable_spend_huf,
        coalesce(a.sent_to_household_huf, 0)              as sent_to_household_huf,
        coalesce(a.received_from_household_huf, 0)        as received_from_household_huf,
        coalesce(a.expense_count, 0)                      as expense_count,
        -- days counted for the daily average: the whole month, or up to the as-of date in the current month
        case when m.month_start = date_trunc('month', ao.as_of_date)
             then extract(day from ao.as_of_date)::int
             else extract(day from m.month_start + interval '1 month - 1 day')::int end as days_counted,
        m.month_start = date_trunc('month', ao.as_of_date) as is_current_month
    from months m
    cross join as_of ao
    left join agg a using (user_key, month_start)
)

select
    k.*,
    to_char(k.month_start, 'YYYYMMDD')::int                                        as month_date_key,
    k.net_huf / nullif(k.income_huf, 0)                                            as savings_rate,
    k.spend_huf / k.days_counted                                                   as avg_daily_spend_huf,
    k.fixed_spend_huf / nullif(k.spend_huf, 0)                                     as fixed_share,
    k.spend_huf / nullif(lag(k.spend_huf) over w, 0) - 1                           as spend_mom_change,
    k.spend_huf / nullif(lag(k.spend_huf, 12) over w, 0) - 1                       as spend_yoy_change,
    k.income_huf / nullif(lag(k.income_huf, 12) over w, 0) - 1                     as income_yoy_change,
    k.spend_huf_real / nullif(lag(k.spend_huf_real, 12) over w, 0) - 1             as spend_real_yoy_change
from kpi k
window w as (partition by k.user_key order by k.month_start)
