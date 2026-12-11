-- Every user's monthly spending and income in mart_monthly_kpi equals the fact table's sum.
with fact as (
    select f.user_key, d.month_start, coalesce(sum(f.spend_huf), 0) as spend, coalesce(sum(f.income_huf), 0) as income
    from {{ ref('fact_transaction') }} f join {{ ref('dim_date') }} d using (date_key)
    group by 1, 2
)
select *
from fact
left join {{ ref('mart_monthly_kpi') }} k using (user_key, month_start)
where k.user_key is null
   or abs(fact.spend - k.spend_huf) > 0.01
   or abs(fact.income - k.income_huf) > 0.01
