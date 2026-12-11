-- Grain: one day × currency (MNB official rate, weekends/holidays filled with the last published rate).
-- Incremental: published days never change, so each run only reprocesses the last 7 days
-- (today may have been filled with yesterday's rate before MNB published).

{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='date_key'
) }}

select
    to_char(f.rate_date, 'YYYYMMDD')::int                         as date_key,
    f.rate_date,
    {{ dbt_utils.generate_surrogate_key(['f.currency']) }}        as currency_key,
    f.currency,
    f.rate_per_unit,
    f.published_date,
    f.is_filled
from {{ ref('int_fx_daily_filled') }} f
{% if is_incremental() %}
where f.rate_date >= (select coalesce(max(rate_date), date '1900-01-01') - 7 from {{ this }})
{% endif %}
