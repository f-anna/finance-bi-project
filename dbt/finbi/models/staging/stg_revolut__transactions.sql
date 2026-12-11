-- Revolut export rows: typed, deduplicated, canonical transaction type.
-- No row id in the export: key = hash of the stable fields (not state/balance, which change between exports)
-- plus the occurrence number within the file. Reverted rows are kept here and flagged (is_completed = false).

with src as (
    select *
    from {{ source('raw', 'revolut_transactions') }}
    where _batch_id in ({{ current_batches('revolut') }})
),

typed as (
    select
        user_id,
        replace(trim(type), chr(8209), '-')                   as bank_type,   -- "Rev‑fizetés" has a non-breaking hyphen
        trim(product)                                         as product,
        started_at::timestamp                                 as started_at,
        nullif(trim(completed_at), '')::timestamp             as completed_at,
        regexp_replace(trim(description), '\s+', ' ', 'g')    as description,
        {{ parse_amount('amount') }}                          as amount,
        coalesce({{ parse_amount('fee') }}, 0)                as fee,
        upper(trim(currency))                                 as currency,
        trim(state)                                           as state,
        {{ parse_amount('balance') }}                         as balance,
        _source_file,
        _row_number,
        _batch_id,
        _loaded_at
    from src
),

keyed as (
    select
        *,
        md5(concat_ws('|', user_id, product, started_at, amount, fee, currency, description, bank_type)) as content_hash
    from typed
),

numbered as (
    select *, row_number() over (partition by _batch_id, content_hash order by _row_number) as occurrence
    from keyed
),

deduplicated as (
    select distinct on (content_hash, occurrence) *
    from numbered
    order by content_hash, occurrence, _loaded_at desc, _row_number
)

select
    md5('revolut|' || content_hash || '|' || occurrence)      as transaction_key,
    user_id,
    'revolut'::text                                           as bank,
    md5('revolut|' || user_id || '|' || product || '|' || currency) as account_key,
    product,
    started_at                                                as transaction_at,
    completed_at,
    coalesce(completed_at, started_at)::date                  as booking_date,
    amount,
    fee,
    currency,
    state,
    state in ('ELVÉGEZVE', 'COMPLETED')                       as is_completed,
    balance,
    case
        when bank_type in ('Kártyás fizetés', 'Rev-fizetés') and amount < 0 then 'card_payment'
        when bank_type in ('Kártyás fizetés', 'Rev-fizetés', 'Kártyás visszatérítés') then 'card_refund'
        when bank_type = 'Feltöltés'                          then 'topup'
        when bank_type = 'Átváltás'                           then 'exchange'
        when bank_type = 'Jutalom'                            then 'reward'
        when description ~ '(Zsebekbe|Zsebből)$'
          or description like 'Balance migration%'            then 'own_transfer'
        when amount < 0                                       then 'transfer_out'
        else 'transfer_in'
    end                                                       as transaction_type,
    bank_type,
    description,
    -- the other party of a transfer: "Átutalás neki: X" / "Átutalás tőle: X" / "Nemzetközi átutalás neki: X"
    -- (a payout from a savings pocket only shows the payee's name)
    case
        when bank_type = 'Átutalás' and description ~ '^(Nemzetközi )?Átutalás (neki|tőle): '
            then nullif(trim(substring(description from '^(?:Nemzetközi )?Átutalás (?:neki|tőle): (.*)$')), '')
        when bank_type = 'Átutalás' and product <> 'Folyószámla'
         and description !~ '(Zsebekbe|Zsebből)$'
            then description
    end                                                       as counterparty_name,
    occurrence > 1                                            as is_repeated_row,
    _source_file,
    _row_number,
    _loaded_at
from deduplicated
