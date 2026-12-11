-- Daily spending per user × category, split into fixed (recurring) and variable. Sparse: days without
-- spending have no row. Feeds the cumulative daily chart and the forecasts (run-rate and Python ML).
select
    f.user_key,
    u.user_id,
    f.category_key,
    c.category,
    f.transaction_at::date                                         as spend_date,
    f.date_key,
    sum(f.spend_huf)                                               as spend_huf,
    coalesce(sum(f.spend_huf) filter (where f.is_recurring), 0)    as fixed_spend_huf,
    coalesce(sum(f.spend_huf) filter (where not f.is_recurring), 0) as variable_spend_huf
from {{ ref('fact_transaction') }} f
join {{ ref('dim_user') }} u using (user_key)
join {{ ref('dim_category') }} c using (category_key)
where f.direction = 'expense'
group by 1, 2, 3, 4, 5, 6
