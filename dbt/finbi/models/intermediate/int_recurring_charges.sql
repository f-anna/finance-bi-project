-- Recurring expenses detected from the data: one row per charge that belongs to a regular series
-- (user × counterparty, across both banks, so a subscription that moved from Erste to Revolut stays one series).
--
-- A series is recurring when
--   monthly: >= 3 charges, median gap 25–35 days and >= 80% of the gaps within ±5 days of the median
--   yearly:  median gap 350–380 days, every gap within ±15 days of the median, and either a card
--            subscription with >= 2 charges or any series with >= 3 (two transfers to a friend a year
--            apart are not a yearly bill); a yearly price may change up to 25% per step
-- and a monthly series' amounts fit its type:
--   subscription (card payments): >= 70% of consecutive charges within ±8% (a lasting price rise is allowed,
--                                 USD/EUR prices paid in HUF drift a few percent with the rate)
--   bill (direct debit / transfer): amounts may vary (utilities), coefficient of variation <= 0.5
-- The recurring_overrides seed can exclude a counterparty (e.g. a regular weekly shop).

{%- set price_band = 0.08 %}

with base as (
    select
        transaction_key,
        user_id,
        bank,
        transaction_date,
        transaction_type,
        merchant,
        merchant_key,
        category,
        -amount_huf                                       as amount_huf
    from {{ ref('int_transactions_enriched') }}
    where direction = 'expense'
      and amount < 0
      and merchant_key is not null
      and transaction_type in ('card_payment', 'direct_debit', 'transfer_out')
),

filtered as (
    select b.*
    from base b
    where not exists (
        select 1 from {{ ref('recurring_overrides') }} o
        where o.action = 'exclude'
          and (o.user_id = b.user_id or o.user_id is null)
          and b.merchant ~* o.counterparty_pattern
    )
),

gaps as (
    select
        f.*,
        transaction_date - lag(transaction_date) over w    as gap_days,
        lag(amount_huf) over w                             as prev_amount_huf,
        lead(amount_huf) over w                            as next_amount_huf
    from filtered f
    window w as (partition by user_id, merchant_key order by transaction_date, transaction_key)
),

series_stats as (
    select
        user_id,
        merchant_key,
        count(*)                                                        as n_charges,
        percentile_cont(0.5) within group (order by gap_days)           as median_gap,
        avg(case when prev_amount_huf is null then null
                 when abs(amount_huf / nullif(prev_amount_huf, 0) - 1) <= {{ price_band }} then 1.0 else 0.0 end)
                                                                        as stable_amount_share,
        stddev_pop(amount_huf) / nullif(avg(amount_huf), 0)             as amount_cv,
        max(abs(amount_huf / nullif(prev_amount_huf, 0) - 1))           as max_price_step,
        avg((transaction_type = 'card_payment')::int)                   as card_share
    from gaps
    group by user_id, merchant_key
),

regularity as (
    select
        s.*,
        avg(case when g.gap_days is null then null
                 when abs(g.gap_days - s.median_gap) <= 5 then 1.0 else 0.0 end)  as monthly_regular_share,
        bool_and(g.gap_days is null or abs(g.gap_days - s.median_gap) <= 15)     as yearly_regular
    from series_stats s
    join gaps g using (user_id, merchant_key)
    group by s.user_id, s.merchant_key, s.n_charges, s.median_gap, s.stable_amount_share, s.amount_cv,
             s.max_price_step, s.card_share
),

series as (
    select
        *,
        case when card_share >= 0.5 then 'subscription' else 'bill' end             as series_type,
        case
            when n_charges >= 3 and median_gap between 25 and 35 and monthly_regular_share >= 0.8 then 'monthly'
            when n_charges >= 2 and median_gap between 350 and 380 and yearly_regular        then 'yearly'
        end                                                                          as cadence
    from regularity
),

recurring as (
    select *
    from series
    where (cadence = 'monthly'
           and (   (series_type = 'subscription' and stable_amount_share >= 0.7)
                or (series_type = 'bill' and coalesce(amount_cv, 0) <= 0.5)))
       or (cadence = 'yearly'
           and (series_type = 'subscription' or n_charges >= 3)
           and coalesce(max_price_step, 0) <= 0.25)
)

select
    g.transaction_key,
    md5(g.user_id || '|' || g.merchant_key)                       as recurring_series_id,
    g.user_id,
    g.merchant,
    g.merchant_key,
    g.category,
    r.series_type,
    r.cadence,
    g.bank,
    g.transaction_date,
    g.amount_huf,
    g.gap_days,
    g.prev_amount_huf,
    -- a lasting step: differs from the previous charge and the next one stays at the new level
    (g.prev_amount_huf is not null
     and abs(g.amount_huf / nullif(g.prev_amount_huf, 0) - 1) > {{ price_band }}
     and (g.next_amount_huf is null or abs(g.next_amount_huf / nullif(g.amount_huf, 0) - 1) <= {{ price_band }}))
                                                                  as is_price_change,
    r.n_charges                                                   as series_charges
from gaps g
join recurring r using (user_id, merchant_key)
