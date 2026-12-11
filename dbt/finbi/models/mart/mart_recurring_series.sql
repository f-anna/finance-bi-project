-- One row per detected recurring series, as of the forecast as-of date.
--   status: Megszűnt (cancelled) – no charge for longer than the usual interval + 7 days
--           Új (new)             – first charge within the last 90 days
--           Áremelés (price rise) – a lasting price change within the last 180 days
--           Aktív                – otherwise
with as_of as (
    select max(as_of_date) as as_of_date from {{ ref('mart_forecast_origins') }}
),

charges as (
    select
        f.recurring_series_key,
        f.transaction_at::date as charge_date,
        f.spend_huf            as amount_huf,
        f.bank,
        f.is_price_change
    from {{ ref('fact_transaction') }} f
    where f.recurring_series_key is not null and f.direction = 'expense'
),

gaps as (
    select *, charge_date - lag(charge_date) over (partition by recurring_series_key order by charge_date) as gap_days
    from charges
),

series as (
    select
        recurring_series_key,
        count(*)                                                          as charge_count,
        min(charge_date)                                                  as first_charge_date,
        max(charge_date)                                                  as last_charge_date,
        percentile_cont(0.5) within group (order by gap_days)             as median_interval_days,
        (array_agg(amount_huf order by charge_date desc))[1]              as current_amount_huf,
        (array_agg(bank order by charge_date))[1]                         as first_bank,
        (array_agg(bank order by charge_date desc))[1]                    as last_bank,
        max(charge_date) filter (where is_price_change)                   as last_price_change_date,
        sum(amount_huf)                                                   as total_paid_huf
    from gaps
    group by recurring_series_key
),

price_change as (
    select distinct on (g.recurring_series_key)
        g.recurring_series_key,
        lag_amount                                                        as amount_before_change_huf,
        g.amount_huf                                                      as amount_after_change_huf
    from (
        select *, lag(amount_huf) over (partition by recurring_series_key order by charge_date) as lag_amount
        from charges
    ) g
    where g.is_price_change
    order by g.recurring_series_key, g.charge_date desc
)

select
    d.recurring_series_key,
    d.user_key,
    d.merchant_key,
    c.category_key,
    d.series_name,
    d.series_type_label,
    d.cadence_label,
    s.charge_count,
    s.first_charge_date,
    s.last_charge_date,
    s.median_interval_days,
    (s.last_charge_date + s.median_interval_days::int)                          as next_expected_date,
    s.current_amount_huf,
    case when d.cadence = 'yearly' then s.current_amount_huf / 12 else s.current_amount_huf end as monthly_equivalent_huf,
    case when d.cadence = 'yearly' then s.current_amount_huf else s.current_amount_huf * 12 end as annual_cost_huf,
    s.total_paid_huf,
    s.last_price_change_date,
    p.amount_before_change_huf,
    p.amount_after_change_huf,
    s.first_bank,
    s.last_bank,
    s.first_bank <> s.last_bank                                                 as moved_bank,
    case
        when a.as_of_date - s.last_charge_date > s.median_interval_days + 7   then 'Megszűnt'
        when s.first_charge_date > a.as_of_date - 90                          then 'Új'
        when s.last_price_change_date > a.as_of_date - 180                    then 'Áremelés'
        else 'Aktív'
    end                                                                         as status,
    a.as_of_date - s.last_charge_date <= s.median_interval_days + 7             as is_active,
    a.as_of_date
from {{ ref('dim_recurring_series') }} d
join series s using (recurring_series_key)
join {{ ref('dim_category') }} c on c.category = d.category
cross join as_of a
left join price_change p using (recurring_series_key)
