-- Daily balance per account and its HUF value, so the report can show the total across banks over time.
--   Revolut: the balance column of the export (after the day's last completed transaction).
--   Erste:   the export has no balance, so it is computed from ONE known balance (anchor = balance at the end of
--            a given day) and the transactions in between, by transaction date (as the bank app shows it):
--              balance(day) = anchor + sum(amounts up to day) - sum(amounts up to anchor day)
--            Anchors come from the account_balance_anchors seed (synthetic users) and, for real accounts, from the
--            FINBI_BALANCE_ANCHORS environment variable (.env, not in git): "user:bank:currency:YYYY-MM-DD:amount;..."
--            Without an anchor the balance starts at 0 before the first transaction (is_anchored = false).

{%- set private = env_var('FINBI_BALANCE_ANCHORS', '') %}

with as_of as (
    select max(as_of_date) as as_of_date from {{ ref('mart_forecast_origins') }}
),

anchors as (
    select user_id, bank, currency, balance_date, balance from {{ ref('account_balance_anchors') }}
    {%- for item in private.split(';') if item.strip() %}
    {%- set p = item.strip().split(':') %}
    union all
    select '{{ p[0] }}', '{{ p[1] }}', '{{ p[2] }}', date '{{ p[3] }}', {{ p[4] | float }}
    {%- endfor %}
),

erste_moves as (
    select account_key, user_id, currency, transaction_at::date as balance_date, sum(amount) as amount
    from {{ ref('stg_erste__transactions') }}
    group by 1, 2, 3, 4
),

erste_accounts as (
    select
        e.account_key, e.user_id, e.currency,
        coalesce(an.balance, 0)                                                      as anchor_balance,
        -- running sum up to the anchor day (0 without an anchor: the balance starts from 0)
        coalesce(sum(e.amount) filter (where e.balance_date <= an.balance_date), 0)  as moved_until_anchor,
        an.user_id is not null                                                       as is_anchored,
        least(min(e.balance_date), coalesce(an.balance_date, '9999-12-31'))          as first_date
    from erste_moves e
    left join anchors an on an.user_id = e.user_id and an.bank = 'erste' and an.currency = e.currency
    group by e.account_key, e.user_id, e.currency, an.balance, an.balance_date, an.user_id
),

revolut_last as (
    select distinct on (account_key, transaction_at::date)
        account_key, user_id, currency, transaction_at::date as balance_date, balance
    from {{ ref('stg_revolut__transactions') }}
    where is_completed and balance is not null
    order by account_key, transaction_at::date, coalesce(completed_at, transaction_at) desc, _row_number desc
),

accounts as (
    select account_key, user_id, 'erste' as bank, currency, first_date, is_anchored from erste_accounts
    union all
    select account_key, user_id, 'revolut', currency, min(balance_date), true from revolut_last
    group by account_key, user_id, currency
),

grid as (
    select a.*, d::date as balance_date
    from accounts a
    cross join as_of x
    cross join generate_series(a.first_date, x.as_of_date, interval '1 day') as d
),

erste_running as (
    select
        g.account_key, g.balance_date,
        ea.anchor_balance - ea.moved_until_anchor
            + coalesce(sum(m.amount) over (partition by g.account_key order by g.balance_date), 0) as balance
    from grid g
    join erste_accounts ea using (account_key)
    left join erste_moves m on m.account_key = g.account_key and m.balance_date = g.balance_date
    where g.bank = 'erste'
),

revolut_filled as (
    select account_key, balance_date,
           first_value(balance) over (partition by account_key, grp order by balance_date) as balance
    from (
        select g.account_key, g.balance_date, r.balance,
               count(r.balance) over (partition by g.account_key order by g.balance_date) as grp
        from grid g
        left join revolut_last r on r.account_key = g.account_key and r.balance_date = g.balance_date
        where g.bank = 'revolut'
    ) x
),

balances as (
    select account_key, balance_date, balance from erste_running
    union all
    select account_key, balance_date, balance from revolut_filled
)

select
    {{ dbt_utils.generate_surrogate_key(['g.account_key']) }}        as account_key,
    {{ dbt_utils.generate_surrogate_key(['g.user_id']) }}            as user_key,
    to_char(g.balance_date, 'YYYYMMDD')::int                         as date_key,
    g.balance_date,
    g.bank,
    g.currency,
    b.balance                                                        as balance_original,
    round(b.balance * fx.rate_per_unit, 2)                           as balance_huf,
    g.is_anchored
from grid g
join balances b using (account_key, balance_date)
join {{ ref('int_fx_daily_filled') }} fx on fx.rate_date = g.balance_date and fx.currency = g.currency
