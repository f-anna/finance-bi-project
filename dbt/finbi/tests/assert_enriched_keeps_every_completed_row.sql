-- Joins in the enriched model (FX, CPI, household, category) must not add or drop rows.
select 'unioned' as side, count(*) as n
from {{ ref('int_transactions_unioned') }} where is_completed
except
select 'unioned', count(*) from {{ ref('int_transactions_enriched') }}
