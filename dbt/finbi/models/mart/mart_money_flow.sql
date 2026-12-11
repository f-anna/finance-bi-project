-- Monthly money flows for a Sankey chart: income -> bank, bank -> bank (own transfers), bank -> spending group,
-- and flows to / from household members and own accounts outside the data.
with tx as (
    select f.*, d.month_start, c.category, c.category_group, initcap(f.bank) as bank_name
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_date') }} d using (date_key)
    join {{ ref('dim_category') }} c using (category_key)
),

flows as (
    -- income into the bank it arrived at
    select user_key, month_start, category as source_node, bank_name as target_node, income_huf as amount_huf, 'Bevétel' as flow_type
    from tx where direction = 'income'

    union all
    -- spending from each bank by category group
    select user_key, month_start, bank_name, category_group, spend_huf, 'Kiadás'
    from tx where direction = 'expense'

    union all
    -- own transfers between the two banks (the outgoing side of a matched pair)
    select o.user_key, o.month_start, o.bank_name, i.bank_name, -o.amount_huf, 'Saját átvezetés'
    from tx o
    join tx i on i.transfer_pair_id = o.transfer_pair_id and i.transaction_key <> o.transaction_key
    where o.internal_scope = 'self' and o.amount_huf < 0 and o.bank <> i.bank

    union all
    -- household members and own accounts outside the data
    select user_key, month_start,
           case when amount_huf < 0 then bank_name
                when internal_scope = 'household' then 'Háztartástól' else 'Saját számla (más bank)' end,
           case when amount_huf > 0 then bank_name
                when internal_scope = 'household' then 'Háztartásnak' else 'Saját számla (más bank)' end,
           abs(amount_huf),
           case when internal_scope = 'household' then 'Háztartás' else 'Saját átvezetés' end
    from tx
    where internal_scope = 'household'
       or match_rule in ('own_name_unmatched', 'own_account_category')
)

select
    user_key,
    month_start,
    to_char(month_start, 'YYYYMMDD')::int  as month_date_key,
    flow_type,
    source_node,
    target_node,
    sum(amount_huf)                        as amount_huf
from flows
group by 1, 2, 3, 4, 5, 6
having sum(amount_huf) > 0
