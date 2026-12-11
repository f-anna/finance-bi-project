-- Grain: one Revolut currency exchange (both legs together), with its cost vs the MNB rate.
select
    e.exchange_id,
    to_char(e.transaction_at, 'YYYYMMDD')::int                    as date_key,
    {{ dbt_utils.generate_surrogate_key(['e.user_id']) }}         as user_key,
    {{ dbt_utils.generate_surrogate_key(['e.foreign_currency']) }} as currency_key,
    e.transaction_at,
    e.direction,
    case e.direction when 'buy_foreign' then 'Vétel' else 'Eladás' end as direction_label,
    e.foreign_currency,
    e.foreign_amount,
    e.huf_amount,
    e.fee_huf,
    e.effective_rate,
    e.mnb_rate,
    e.cost_vs_mnb_huf,
    e.cost_vs_mnb_huf / nullif(e.huf_amount, 0)                   as cost_vs_mnb_pct
from {{ ref('int_revolut_exchanges') }} e
