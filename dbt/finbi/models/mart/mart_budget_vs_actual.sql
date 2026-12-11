-- Budget vs actual vs forecast per user × category group × month (from the month the budget is valid).
-- For the current month the forecast (run-rate and ML) shows whether the budget will hold.
with budgets as (
    select
        {{ dbt_utils.generate_surrogate_key(['user_id']) }} as user_key,
        category_group, valid_from, monthly_budget_huf
    from {{ ref('budgets') }}
),

actual as (
    select m.user_key, c.category_group, m.month_start, sum(m.spend_huf) as actual_huf
    from {{ ref('mart_category_month') }} m
    join {{ ref('dim_category') }} c using (category_key)
    group by 1, 2, 3
),

forecast as (
    select f.user_key, c.category_group, f.month_start,
           sum(f.forecast_runrate_huf) as forecast_runrate_huf,
           sum(f.forecast_ml_huf)      as forecast_ml_huf
    from {{ ref('mart_forecast_comparison') }} f
    join {{ ref('dim_category') }} c using (category_key)
    where not f.is_backtest
    group by 1, 2, 3
),

months as (
    select distinct b.user_key, b.category_group, k.month_start, k.is_current_month
    from budgets b
    join {{ ref('mart_monthly_kpi') }} k on k.user_key = b.user_key and k.month_start >= b.valid_from
),

budget_for_month as (
    -- the latest budget valid in that month
    select distinct on (m.user_key, m.category_group, m.month_start)
        m.*, b.monthly_budget_huf
    from months m
    join budgets b on b.user_key = m.user_key and b.category_group = m.category_group and b.valid_from <= m.month_start
    order by m.user_key, m.category_group, m.month_start, b.valid_from desc
)

select
    b.user_key,
    b.category_group,
    b.month_start,
    to_char(b.month_start, 'YYYYMMDD')::int                             as month_date_key,
    b.is_current_month,
    b.monthly_budget_huf,
    coalesce(a.actual_huf, 0)                                           as actual_huf,
    f.forecast_runrate_huf,
    f.forecast_ml_huf,
    -- finished months: the actual total; the current month: the ML forecast of the month's total
    case when b.is_current_month then coalesce(f.forecast_ml_huf, a.actual_huf, 0)
         else coalesce(a.actual_huf, 0) end                             as expected_total_huf,
    case when b.is_current_month then coalesce(f.forecast_ml_huf, a.actual_huf, 0)
         else coalesce(a.actual_huf, 0) end / b.monthly_budget_huf - 1  as budget_variance_pct,
    (case when b.is_current_month then coalesce(f.forecast_ml_huf, a.actual_huf, 0)
          else coalesce(a.actual_huf, 0) end) > b.monthly_budget_huf    as is_over_budget
from budget_for_month b
left join actual a using (user_key, category_group, month_start)
left join forecast f using (user_key, category_group, month_start)
