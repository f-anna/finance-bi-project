-- fact_transaction holds exactly the enriched rows: same count and the same HUF totals per user and direction.
with fact as (
    select u.user_id, f.direction, count(*) as n, sum(f.amount_huf) as huf
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_user') }} u using (user_key)
    group by 1, 2
),
stage as (
    select user_id, direction, count(*) as n, sum(amount_huf) as huf
    from {{ ref('int_transactions_enriched') }}
    group by 1, 2
)
select *
from fact full outer join stage using (user_id, direction)
where fact.n is distinct from stage.n or abs(coalesce(fact.huf, 0) - coalesce(stage.huf, 0)) > 0.01
