-- MNB official rates: one row per day and currency (the latest load wins), HUF per 1 unit of currency.
select distinct on (rate_date, currency)
    rate_date::date                                   as rate_date,
    upper(trim(currency))                             as currency,
    unit::int                                         as unit,
    {{ parse_amount('rate') }}                        as rate,
    {{ parse_amount('rate') }} / unit::int            as rate_per_unit,
    _loaded_at
from {{ source('raw', 'mnb_rates') }}
order by rate_date, currency, _loaded_at desc
