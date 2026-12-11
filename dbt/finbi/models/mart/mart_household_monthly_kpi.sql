-- Household monthly KPIs: the members added up. Transfers between members are internal (direction =
-- 'internal'), so only money from outside counts as income and only money spent outside as spending.

with tx as (
    select f.*, d.month_start
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_date') }} d using (date_key)
),

agg as (
    select
        household_key,
        month_start,
        coalesce(sum(income_huf), 0)                              as income_huf,
        coalesce(sum(spend_huf), 0)                               as spend_huf,
        coalesce(sum(income_huf_real), 0)                         as income_huf_real,
        coalesce(sum(spend_huf_real), 0)                          as spend_huf_real,
        coalesce(sum(spend_huf) filter (where is_recurring), 0)   as fixed_spend_huf,
        coalesce(sum(-amount_huf) filter (where internal_scope = 'household' and amount_huf < 0), 0)
                                                                  as moved_between_members_huf,
        count(distinct user_key)                                  as active_members
    from tx
    group by household_key, month_start
)

select
    a.*,
    to_char(a.month_start, 'YYYYMMDD')::int                       as month_date_key,
    a.income_huf - a.spend_huf                                    as net_huf,
    a.income_huf_real - a.spend_huf_real                          as net_huf_real,
    (a.income_huf - a.spend_huf) / nullif(a.income_huf, 0)        as savings_rate,
    a.spend_huf / nullif(lag(a.spend_huf, 12) over w, 0) - 1      as spend_yoy_change
from agg a
window w as (partition by a.household_key order by a.month_start)
