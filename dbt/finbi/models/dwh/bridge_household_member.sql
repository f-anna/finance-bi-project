-- Who belonged to which household and when (valid_to null = still a member).
-- fact_transaction already carries the household valid on the transaction's date; this bridge is for
-- membership reporting and for the "who paid the shared costs" breakdown.
select
    {{ dbt_utils.generate_surrogate_key(['h.household_id']) }}   as household_key,
    {{ dbt_utils.generate_surrogate_key(['h.user_id']) }}        as user_key,
    h.valid_from,
    h.valid_to,
    h.valid_to is null                                           as is_current
from {{ ref('households') }} h
