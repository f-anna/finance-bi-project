-- Grain: one month. KSH may revise past months, and the rebase (latest month = 100) changes every month,
-- so this is rebuilt in full.
select
    to_char(month, 'YYYYMMDD')::int     as month_date_key,
    month,
    cpi_mom,
    cpi_yoy,
    price_level,
    deflator_to_latest,
    is_estimated,
    latest_month
from {{ ref('int_cpi_monthly') }}
