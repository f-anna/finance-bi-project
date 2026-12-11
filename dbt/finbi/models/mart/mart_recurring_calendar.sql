-- Expected recurring charges per forecast origin month (is_backtest = false: the current month).
-- A monthly series that charged last month is expected again this month on the same day; a yearly one
-- that charged 12 months ago likewise. Status as of the origin date:
--   paid      a charge of the series is booked this month (up to the origin)
--   upcoming  not yet charged, expected day still ahead
--   overdue   not yet charged although the expected day has passed
-- remaining_amount_huf (upcoming + overdue) is what the run-rate forecast adds as "fixed items not yet booked".
-- Manual rules (int_recurring_overrides): a cancelled series is never expected; a known next charge date (and
-- amount) is expected in its month instead of the "same day as last time" guess (current month only).

with origins as (
    select * from {{ ref('mart_forecast_origins') }}
),

charges as (
    select
        f.recurring_series_key,
        s.series_name,
        s.series_type_label,
        s.cadence,
        s.override_status,
        s.override_next_date,
        s.override_next_amount_huf,
        f.user_key,
        f.category_key,
        f.bank,
        f.transaction_at::date      as charge_date,
        f.spend_huf                 as amount_huf
    from {{ ref('fact_transaction') }} f
    join {{ ref('dim_recurring_series') }} s using (recurring_series_key)
    where f.recurring_series_key is not null and f.direction = 'expense'
),

expected_guess as (
    select distinct on (o.origin_date, c.recurring_series_key)
        o.origin_date, o.month_start, o.month_end, o.is_backtest,
        c.recurring_series_key, c.series_name, c.series_type_label, c.cadence, c.user_key, c.category_key,
        least(o.month_start + (extract(day from c.charge_date)::int - 1), o.month_end) as expected_date,
        c.amount_huf                                                                  as expected_amount_huf
    from origins o
    join charges c
      on (c.cadence = 'monthly' and c.charge_date >= o.month_start - interval '1 month' and c.charge_date < o.month_start)
      or (c.cadence = 'yearly'  and c.charge_date >= o.month_start - interval '12 months'
                                and c.charge_date <  o.month_start - interval '11 months')
    where c.override_status is distinct from 'cancelled'
      and not (c.override_next_date is not null and not o.is_backtest)
    order by o.origin_date, c.recurring_series_key, c.charge_date desc
),

expected_known as (
    -- a known next charge (manual rule), in the current month
    select distinct on (o.origin_date, c.recurring_series_key)
        o.origin_date, o.month_start, o.month_end, o.is_backtest,
        c.recurring_series_key, c.series_name, c.series_type_label, c.cadence, c.user_key, c.category_key,
        c.override_next_date                                     as expected_date,
        coalesce(c.override_next_amount_huf, c.amount_huf)       as expected_amount_huf
    from origins o
    join charges c on c.override_next_date between o.month_start and o.month_end
    where not o.is_backtest and c.override_status is distinct from 'cancelled'
    order by o.origin_date, c.recurring_series_key
),

expected as (
    select * from expected_guess
    union all
    select * from expected_known
),

paid as (
    select
        o.origin_date, o.month_start, o.month_end, o.is_backtest,
        c.recurring_series_key, c.series_name, c.series_type_label, c.cadence, c.user_key, c.category_key,
        min(c.charge_date)                                 as paid_date,
        sum(c.amount_huf)                                  as paid_amount_huf,
        (array_agg(c.bank order by c.charge_date desc))[1] as paid_bank
    from origins o
    join charges c on c.charge_date between o.month_start and o.origin_date
    group by o.origin_date, o.month_start, o.month_end, o.is_backtest,
             c.recurring_series_key, c.series_name, c.series_type_label, c.cadence, c.user_key, c.category_key
)

select
    coalesce(e.origin_date, p.origin_date)                     as origin_date,
    coalesce(e.month_start, p.month_start)                     as month_start,
    coalesce(e.is_backtest, p.is_backtest)                     as is_backtest,
    coalesce(e.recurring_series_key, p.recurring_series_key)   as recurring_series_key,
    coalesce(e.user_key, p.user_key)                           as user_key,
    coalesce(e.category_key, p.category_key)                   as category_key,
    coalesce(e.series_name, p.series_name)                     as series_name,
    coalesce(e.series_type_label, p.series_type_label)         as series_type_label,
    coalesce(e.cadence, p.cadence)                             as cadence,
    coalesce(e.expected_date, p.paid_date)                     as expected_date,
    to_char(coalesce(e.expected_date, p.paid_date), 'YYYYMMDD')::int as expected_date_key,
    e.expected_amount_huf,
    p.paid_date,
    p.paid_amount_huf,
    p.paid_bank,
    case
        when p.paid_date is not null                           then 'paid'
        when e.expected_date > e.origin_date                   then 'upcoming'
        else 'overdue'
    end                                                        as status,
    case
        when p.paid_date is not null                           then 'Levonva'
        when e.expected_date > e.origin_date                   then 'Várható'
        else 'Késik'
    end                                                        as status_label,
    case when p.paid_date is null then e.expected_amount_huf else 0 end as remaining_amount_huf
from expected e
full outer join paid p
  on p.origin_date = e.origin_date and p.recurring_series_key = e.recurring_series_key
