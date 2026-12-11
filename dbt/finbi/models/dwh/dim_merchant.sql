-- One row per merchant / counterparty (grouped by the normalised merchant key, across both banks),
-- plus an "unknown" member for transactions without one (fees, interest, pocket moves...).
with tx as (
    select merchant_key, merchant, category, direction, transaction_date, transaction_key
    from {{ ref('int_transactions_enriched') }}
    where merchant_key is not null
),

names as (
    select distinct on (merchant_key) merchant_key, merchant as merchant_name
    from tx
    group by merchant_key, merchant
    order by merchant_key, count(*) desc, merchant
),

main_category as (
    select distinct on (merchant_key) merchant_key, category as main_category
    from tx
    group by merchant_key, category
    order by merchant_key, count(*) desc, category
),

stats as (
    select merchant_key, count(*) as transaction_count, min(transaction_date) as first_seen, max(transaction_date) as last_seen
    from tx
    group by merchant_key
),

recurring as (
    select distinct merchant_key from {{ ref('int_recurring_charges') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['s.merchant_key']) }}   as merchant_key,
    s.merchant_key                                              as merchant_natural_key,
    n.merchant_name,
    c.main_category,
    s.transaction_count,
    s.first_seen,
    s.last_seen,
    r.merchant_key is not null                                  as has_recurring_series
from stats s
join names n using (merchant_key)
join main_category c using (merchant_key)
left join recurring r using (merchant_key)

union all

select
    {{ dbt_utils.generate_surrogate_key(["'__none__'"]) }},
    '__none__',
    '(nincs)',
    null,
    null,
    null,
    null,
    false
