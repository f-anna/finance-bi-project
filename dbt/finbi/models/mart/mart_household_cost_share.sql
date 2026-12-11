-- "Who paid the shared costs": each member's spending per category group and month, and their share of
-- the household's spending in that group. Only households with more than one member.

with tx as (
    select f.household_key, f.user_key, d.month_start, c.category_group, f.spend_huf
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_date') }} d using (date_key)
    join {{ ref('dim_category') }} c using (category_key)
    join {{ ref('dim_household') }} h using (household_key)
    where f.direction = 'expense' and h.is_shared
),

agg as (
    select household_key, user_key, month_start, category_group, sum(spend_huf) as spend_huf
    from tx
    group by 1, 2, 3, 4
)

select
    a.*,
    to_char(a.month_start, 'YYYYMMDD')::int                                              as month_date_key,
    a.spend_huf / nullif(sum(a.spend_huf) over (partition by a.household_key, a.month_start, a.category_group), 0)
                                                                                          as share_of_household
from agg a
