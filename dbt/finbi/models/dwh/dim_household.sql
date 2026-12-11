-- A household; every user belongs to one (a single user is a one-person household).
select
    {{ dbt_utils.generate_surrogate_key(['household_id']) }}  as household_key,
    household_id,
    max(household_name)                                       as household_name,
    count(distinct user_id)                                   as member_count,
    count(distinct user_id) > 1                               as is_shared
from {{ ref('households') }}
group by household_id
