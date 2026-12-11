-- Grain: one completed transaction (Erste or Revolut; Revolut fees are their own rows).
--
-- Rebuilt in full on every run, not incrementally: new data can change the classification of OLD rows
-- (a third monthly charge makes the first two recurring; a late Revolut file matches an older Erste top-up;
-- a matched pair teaches the user's own name). ~12k rows rebuild in well under a second.
--
-- Measures for the reports:
--   spend_huf / spend_huf_real   expenses as positive numbers (a refund is negative spending)
--   income_huf / income_huf_real income
--   internal movements (own accounts, household, exchanges) are in neither: direction = 'internal'

{{ config(materialized='table') }}

with tx as (
    select * from {{ ref('int_transactions_enriched') }}
),

recurring as (
    select transaction_key, recurring_series_id, is_price_change
    from {{ ref('int_recurring_charges') }}
)

select
    tx.transaction_key,
    to_char(tx.transaction_date, 'YYYYMMDD')::int                                  as date_key,
    to_char(tx.booking_date, 'YYYYMMDD')::int                                      as booking_date_key,
    {{ dbt_utils.generate_surrogate_key(['tx.user_id']) }}                         as user_key,
    {{ dbt_utils.generate_surrogate_key(['tx.household_id']) }}                    as household_key,
    {{ dbt_utils.generate_surrogate_key(['tx.account_key']) }}                     as account_key,
    {{ dbt_utils.generate_surrogate_key(['tx.category']) }}                        as category_key,
    {{ dbt_utils.generate_surrogate_key(["coalesce(tx.merchant_key, '__none__')"]) }} as merchant_key,
    {{ dbt_utils.generate_surrogate_key(['tx.currency']) }}                        as currency_key,
    {{ dbt_utils.generate_surrogate_key(['tx.transaction_type']) }}                as transaction_type_key,
    case when r.recurring_series_id is not null
         then {{ dbt_utils.generate_surrogate_key(['r.recurring_series_id']) }} end as recurring_series_key,

    -- degenerate attributes (drill-through details)
    tx.transaction_at,
    tx.bank,
    tx.bank_type,
    tx.bank_category,
    tx.raw_counterparty,
    tx.memo,
    tx.category_source,

    -- classification
    tx.direction,
    tx.internal_scope,
    tx.match_rule,
    tx.transfer_pair_id,
    tx.is_transfer_matched,
    r.recurring_series_id is not null                                             as is_recurring,
    coalesce(r.is_price_change, false)                                            as is_price_change,
    case when r.recurring_series_id is not null then 'Fix (rendszeres)'
         when tx.direction = 'expense' then 'Változó' end                         as spend_type,

    -- amounts
    tx.amount                                                                     as amount_original,
    tx.fx_rate,
    tx.amount_huf,
    tx.amount_huf_real,
    case when tx.direction = 'expense' then -tx.amount_huf end                    as spend_huf,
    case when tx.direction = 'expense' then -tx.amount_huf_real end               as spend_huf_real,
    case when tx.direction = 'income' then tx.amount_huf end                      as income_huf,
    case when tx.direction = 'income' then tx.amount_huf_real end                 as income_huf_real,

    -- data quality flags
    tx.fx_rate_is_filled,
    tx.cpi_is_estimated,
    tx.is_repeated_row
from tx
left join recurring r using (transaction_key)
