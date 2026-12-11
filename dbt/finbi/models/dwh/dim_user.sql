select
    {{ dbt_utils.generate_surrogate_key(['user_id']) }}   as user_key,
    user_id,
    display_name,
    is_synthetic,
    case when is_synthetic then 'Szintetikus' else 'Valós' end as data_origin,
    description
from {{ ref('users') }}
