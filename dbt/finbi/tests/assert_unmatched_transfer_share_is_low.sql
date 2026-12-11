-- Warn when more than 10% of a user's internal movements (pockets and exchanges excluded: one-sided or paired
-- by design) have no counterpart: a sign of a missing export or a matching rule that no longer fits.
{{ config(severity='warn') }}

with internal as (
    select user_key, count(*) as n
    from {{ ref('fact_transaction') }}
    where internal_scope is not null and match_rule not in ('revolut_pocket', 'currency_exchange')
    group by 1
),

unmatched as (
    select user_key, count(*) as n
    from {{ ref('mart_unmatched_transfers') }}
    group by 1
)

select i.user_key, i.n as internal_rows, coalesce(u.n, 0) as unmatched_rows
from internal i
left join unmatched u using (user_key)
where coalesce(u.n, 0) > 0.10 * i.n
