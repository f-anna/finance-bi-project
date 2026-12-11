-- The hidden cost of currency conversion, per event:
--   Revolut exchange: effective rate vs the MNB rate of the day (+ fee)
--   card top-up in foreign currency: the HUF charged on Erste vs the topped-up amount at the MNB rate
with exchanges as (
    select
        e.exchange_id                     as event_id,
        e.user_key,
        e.date_key,
        e.transaction_at::date            as event_date,
        'Revolut váltás'                  as event_type,
        e.foreign_currency,
        e.foreign_amount,
        e.huf_amount,
        e.effective_rate,
        e.mnb_rate,
        e.fee_huf,
        e.cost_vs_mnb_huf
    from {{ ref('fact_currency_exchange') }} e
),

topups as (
    select
        h.transfer_pair_id,
        h.user_key,
        h.date_key,
        h.transaction_at::date,
        'Feltöltés devizában',
        cur.currency,
        fx.amount_original,
        -h.amount_original,
        -h.amount_original / fx.amount_original,
        fx.fx_rate,
        0::numeric,
        -h.amount_original - fx.amount_huf
    from {{ ref('fact_transaction') }} h
    join {{ ref('fact_transaction') }} fx
      on fx.transfer_pair_id = h.transfer_pair_id and fx.transaction_key <> h.transaction_key
    join {{ ref('dim_currency') }} cur on cur.currency_key = fx.currency_key
    where h.match_rule = 'revolut_topup' and h.bank = 'erste' and cur.currency <> 'HUF'
)

select
    *,
    cost_vs_mnb_huf / nullif(huf_amount, 0)   as cost_vs_mnb_pct,
    extract(isodow from event_date) >= 6       as is_weekend
from (select * from exchanges union all select * from topups) x
