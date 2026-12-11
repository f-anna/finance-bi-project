-- Erste export rows: typed, deduplicated across overlapping files, canonical transaction type.
-- Erste has no reliable row id (Tranzakcióazonosító is only filled for transfers), so the key is a hash of the
-- row's content plus its occurrence number within the file: two identical purchases in one file stay two rows,
-- the same row in a yearly and a monthly file becomes one.

with src as (
    select *
    from {{ source('raw', 'erste_transactions') }}
    where _batch_id in ({{ current_batches('erste') }})
),

typed as (
    select
        user_id,
        account_no_hash,
        nullif(trim(account_name), '')                                    as account_name,
        to_date(booking_date, 'YYYY.MM.DD')                               as booking_date,
        to_timestamp(transaction_datetime, 'YYYY.MM.DD HH24:MI:SS')::timestamp as transaction_datetime,
        {{ parse_amount('amount') }}                                      as amount,
        upper(trim(currency))                                             as currency,
        nullif(regexp_replace(trim(partner_name), '\s+', ' ', 'g'), '')   as partner_name,
        coalesce(partner_account_hash, partner_iban_hash)                 as partner_account_hash,
        nullif(trim(transaction_id), '')                                  as bank_transaction_id,
        nullif(regexp_replace(trim(memo), '\s+', ' ', 'g'), '')           as memo,
        nullif(trim(category), '')                                        as bank_category,
        regexp_replace(trim(transaction_type), '\s+', ' ', 'g')          as bank_type,
        nullif(trim(address), '')                                         as address,
        _source_file,
        _row_number,
        _batch_id,
        _loaded_at
    from src
),

keyed as (
    select
        *,
        md5(concat_ws('|', user_id, account_no_hash, booking_date, transaction_datetime, amount, currency,
                      partner_name, bank_type, memo, bank_transaction_id)) as content_hash
    from typed
),

numbered as (
    select
        *,
        row_number() over (partition by _batch_id, content_hash order by _row_number) as occurrence
    from keyed
),

deduplicated as (
    select distinct on (content_hash, occurrence) *
    from numbered
    order by content_hash, occurrence, _loaded_at desc, _row_number
)

select
    md5('erste|' || content_hash || '|' || occurrence)        as transaction_key,
    user_id,
    'erste'::text                                             as bank,
    md5('erste|' || account_no_hash)                          as account_key,
    account_no_hash,
    account_name,
    booking_date,
    coalesce(transaction_datetime, booking_date::timestamp)   as transaction_at,
    transaction_datetime is null                              as is_time_missing,
    amount,
    currency,
    case
        when bank_type = 'Bankkártya használat' and amount < 0 then 'card_payment'
        when bank_type = 'Bankkártya használat'                then 'card_refund'
        when bank_type = 'Bankkártya használat - ATM'          then 'atm_withdrawal'
        when bank_type = 'Befizetés bankkártyával - ATM'       then 'cash_deposit'
        when bank_type = 'Csoportos beszedés'                  then 'direct_debit'
        when bank_type = 'Kamat'                               then 'interest'
        when bank_type = 'Kamatot terhelő adók'                then 'tax'
        when bank_type like 'Díj /%' or bank_type like 'Sztornó /%' then 'fee'
        when amount < 0                                        then 'transfer_out'
        else 'transfer_in'
    end                                                       as transaction_type,
    bank_type,
    bank_category,
    partner_name,
    partner_account_hash,
    memo,
    bank_transaction_id,
    address,
    occurrence > 1                                            as is_repeated_row,
    _source_file,
    _row_number,
    _loaded_at
from deduplicated
