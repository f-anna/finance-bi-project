-- Money moved between members of a shared household: one row per matched transfer (pair of the sender's
-- outgoing and the receiver's incoming row), so the report can show who sent whom how much and why.
-- These transfers are internal (not income, not spending) in every KPI.

with legs as (
    select
        f.transfer_pair_id, f.household_key, f.user_key, f.date_key, f.transaction_at::date as transfer_date,
        f.amount_huf, f.memo, u.display_name
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_user') }} u using (user_key)
    where f.internal_scope = 'household' and f.transfer_pair_id is not null
)

select
    s.transfer_pair_id,
    s.household_key,
    s.date_key,
    s.transfer_date,
    to_char(date_trunc('month', s.transfer_date), 'YYYYMMDD')::int  as month_date_key,
    s.user_key                                                       as from_user_key,
    s.display_name                                                   as from_name,
    r.user_key                                                       as to_user_key,
    r.display_name                                                   as to_name,
    s.display_name || ' → ' || r.display_name                       as direction_label,
    -s.amount_huf                                                    as amount_huf,
    coalesce(nullif(trim(s.memo), ''), nullif(trim(r.memo), ''))     as memo
from legs s
join legs r on r.transfer_pair_id = s.transfer_pair_id and r.amount_huf > 0
where s.amount_huf < 0
