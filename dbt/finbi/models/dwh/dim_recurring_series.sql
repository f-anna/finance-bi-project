-- A detected recurring series (subscription or bill). Status, next charge etc. are in mart_recurring_series.
select distinct on (recurring_series_id)
    {{ dbt_utils.generate_surrogate_key(['recurring_series_id']) }}  as recurring_series_key,
    recurring_series_id,
    {{ dbt_utils.generate_surrogate_key(['user_id']) }}              as user_key,
    {{ dbt_utils.generate_surrogate_key(['merchant_key']) }}         as merchant_key,
    merchant                                                         as series_name,
    series_type,
    case series_type when 'subscription' then 'Előfizetés' else 'Számla' end   as series_type_label,
    cadence,
    case cadence when 'monthly' then 'havi' else 'éves' end          as cadence_label,
    category,
    override_status,
    override_next_date,
    override_next_amount_huf
from {{ ref('int_recurring_charges') }}
order by recurring_series_id, transaction_date desc
