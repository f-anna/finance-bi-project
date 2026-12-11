-- One row per account: an Erste current account, or a Revolut currency balance / savings pocket.
with accounts as (
    select
        account_key,
        user_id,
        bank,
        min(account_label)     as account_label,
        min(product)           as product,
        min(currency)          as currency,
        min(transaction_date)  as first_transaction_date,
        max(transaction_date)  as last_transaction_date
    from {{ ref('int_transactions_enriched') }}
    group by account_key, user_id, bank
)

select
    {{ dbt_utils.generate_surrogate_key(['a.account_key']) }}     as account_key,
    {{ dbt_utils.generate_surrogate_key(['a.user_id']) }}         as user_key,
    a.bank,
    initcap(a.bank)                                               as bank_name,
    a.account_label,
    a.product,
    case when a.product = 'Folyószámla' then 'Folyószámla' else 'Megtakarítás' end as account_type,
    a.currency,
    a.first_transaction_date,
    a.last_transaction_date
from accounts a
