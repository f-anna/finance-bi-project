-- Revolut currency exchanges: the two legs ("Átváltás") share the exact start timestamp.
-- Effective rate actually received vs the MNB rate of the day -> the hidden cost of exchanging.

with legs as (
    select transaction_key, user_id, transaction_at, currency, amount, fee
    from {{ ref('int_transactions_unioned') }}
    where bank = 'revolut' and transaction_type = 'exchange' and is_completed
),

pairs as (
    select
        s.user_id,
        s.transaction_at,
        s.transaction_key                       as sell_key,
        b.transaction_key                       as buy_key,
        s.currency                              as sell_currency,
        -s.amount                               as sell_amount,
        s.fee                                   as sell_fee,
        b.currency                              as buy_currency,
        b.amount                                as buy_amount,
        b.fee                                   as buy_fee
    from legs s
    join legs b
      on b.user_id = s.user_id
     and b.transaction_at = s.transaction_at
     and s.amount < 0 and b.amount > 0
     and b.currency <> s.currency
),

priced as (
    select
        p.*,
        case when p.sell_currency = 'HUF' then 'buy_foreign' else 'sell_foreign' end     as direction,
        case when p.sell_currency = 'HUF' then p.buy_currency else p.sell_currency end   as foreign_currency,
        case when p.sell_currency = 'HUF' then p.sell_amount else p.buy_amount end       as huf_amount,
        case when p.sell_currency = 'HUF' then p.buy_amount else p.sell_amount end       as foreign_amount,
        -- fees in HUF, whichever leg they were charged on
        p.sell_fee * fs.rate_per_unit + p.buy_fee * fb.rate_per_unit                    as fee_huf,
        fx.rate_per_unit                                                                as mnb_rate
    from pairs p
    join {{ ref('int_fx_daily_filled') }} fs on fs.rate_date = p.transaction_at::date and fs.currency = p.sell_currency
    join {{ ref('int_fx_daily_filled') }} fb on fb.rate_date = p.transaction_at::date and fb.currency = p.buy_currency
    join {{ ref('int_fx_daily_filled') }} fx
      on fx.rate_date = p.transaction_at::date
     and fx.currency = case when p.sell_currency = 'HUF' then p.buy_currency else p.sell_currency end
)

select
    md5(sell_key || '|' || buy_key)                                         as exchange_id,
    user_id,
    transaction_at,
    sell_key,
    buy_key,
    direction,
    foreign_currency,
    foreign_amount,
    huf_amount,
    fee_huf,
    huf_amount / nullif(foreign_amount, 0)                                  as effective_rate,
    mnb_rate,
    -- cost vs exchanging at the MNB mid rate: buying foreign → paid more HUF; selling → got fewer HUF
    case when direction = 'buy_foreign' then huf_amount - foreign_amount * mnb_rate
         else foreign_amount * mnb_rate - huf_amount end + fee_huf          as cost_vs_mnb_huf
from priced
