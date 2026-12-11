-- Every transaction, in any currency, gets an MNB rate (weekends and holidays filled), so amount_huf is never empty.
select transaction_key, currency_key, date_key
from {{ ref('fact_transaction') }}
where fx_rate is null or amount_huf is null
