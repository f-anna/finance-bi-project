select
    {{ dbt_utils.generate_surrogate_key(['category']) }}   as category_key,
    category,
    category_group,
    kind,
    case kind when 'expense' then 'Kiadás' when 'income' then 'Bevétel' else 'Belső mozgás' end as kind_label,
    sort_order,
    min(sort_order) over (partition by category_group)     as category_group_sort
from {{ ref('categories') }}
