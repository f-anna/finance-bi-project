-- Both banks in one canonical shape. Revolut fees become separate fee rows (the amount column excludes them).

with erste as (
    select
        transaction_key,
        user_id,
        bank,
        account_key,
        'Erste ' || currency                            as account_label,
        'Folyószámla'::text                             as product,
        currency,
        booking_date,
        transaction_at,
        amount,
        0::numeric                                      as fee,
        transaction_type,
        bank_type,
        bank_category,
        partner_name                                    as raw_counterparty,
        case when transaction_type in ('transfer_in', 'transfer_out', 'direct_debit')
             then partner_name end                      as counterparty_name,
        memo,
        partner_account_hash,
        account_no_hash                                 as own_account_hash,
        true                                            as is_completed,
        is_repeated_row,
        _source_file
    from {{ ref('stg_erste__transactions') }}
),

revolut as (
    select
        transaction_key,
        user_id,
        bank,
        account_key,
        'Revolut ' || currency || case when product <> 'Folyószámla' then ' – ' || product else '' end as account_label,
        product,
        currency,
        booking_date,
        transaction_at,
        amount,
        fee,
        transaction_type,
        bank_type,
        null::text                                      as bank_category,
        description                                     as raw_counterparty,
        counterparty_name,
        null::text                                      as memo,
        null::text                                      as partner_account_hash,
        null::text                                      as own_account_hash,
        is_completed,
        is_repeated_row,
        _source_file
    from {{ ref('stg_revolut__transactions') }}
),

revolut_fees as (
    select
        md5(transaction_key || '|fee')                  as transaction_key,
        user_id, bank, account_key, account_label, product, currency, booking_date, transaction_at,
        -fee                                            as amount,
        0::numeric                                      as fee,
        'fee'::text                                     as transaction_type,
        bank_type || ' díj'                             as bank_type,
        null::text                                      as bank_category,
        'Revolut díj: ' || raw_counterparty             as raw_counterparty,
        null::text                                      as counterparty_name,
        null::text                                      as memo,
        null::text                                      as partner_account_hash,
        null::text                                      as own_account_hash,
        is_completed,
        is_repeated_row,
        _source_file
    from revolut
    where fee <> 0
)

select *, transaction_at::date as transaction_date from erste
union all
select *, transaction_at::date from revolut
union all
select *, transaction_at::date from revolut_fees
