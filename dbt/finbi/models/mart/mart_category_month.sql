-- Spending per user × category × month (fixed / variable split), with the 12-month average for comparison.
with tx as (
    select f.user_key, f.category_key, d.month_start, f.spend_huf, f.spend_huf_real, f.is_recurring
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_date') }} d using (date_key)
    where f.direction = 'expense'
),

agg as (
    select
        user_key,
        category_key,
        month_start,
        sum(spend_huf)                                         as spend_huf,
        sum(spend_huf_real)                                    as spend_huf_real,
        coalesce(sum(spend_huf) filter (where is_recurring), 0) as fixed_spend_huf,
        count(*)                                               as transaction_count
    from tx
    group by 1, 2, 3
)

select
    a.*,
    to_char(a.month_start, 'YYYYMMDD')::int                                        as month_date_key,
    a.spend_huf - a.fixed_spend_huf                                                as variable_spend_huf,
    a.spend_huf / nullif(sum(a.spend_huf) over (partition by a.user_key, a.month_start), 0) as share_of_month,
    avg(a.spend_huf) over (partition by a.user_key, a.category_key order by a.month_start
                           rows between 12 preceding and 1 preceding)              as avg_prev_12_months_huf
from agg a
