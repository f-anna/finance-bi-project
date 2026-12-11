-- Internal money movements: one row per transaction that is NOT real income or spending.
--
--   internal_scope = 'self'       between one user's own accounts (Erste -> Revolut top-up, Revolut -> Erste,
--                                 pockets, currency exchange)
--   internal_scope = 'household'  between members of the same household (valid on that date)
--
-- Pairs (both sides found) share a transfer_pair_id; a side whose counterpart is missing is still internal
-- when the row itself proves it (own account, household member's account/name, "Finanszírozás"), with
-- counterpart_key null -> reported as unmatched in the data-quality mart.

{%- set tol = var('topup_amount_tolerance_huf') %}
{%- set fx_tol = var('topup_fx_tolerance_pct') / 100 %}

with tx as (
    select *
    from {{ ref('int_transactions_unioned') }}
    where is_completed
),

users as (
    select user_id, {{ name_tokens('display_name') }} as name_tokens
    from {{ ref('users') }}
),

memberships as (
    select h.household_id, h.user_id, h.valid_from, coalesce(h.valid_to, date '9999-12-31') as valid_to, u.name_tokens
    from {{ ref('households') }} h
    join users u using (user_id)
),

erste_accounts as (
    select distinct user_id, own_account_hash
    from tx
    where bank = 'erste'
),

-- ------------------------------------------------------------------ 1. Erste card payment -> Revolut top-up
topup_candidates as (
    select
        e.transaction_key                                              as a_key,
        r.transaction_key                                              as b_key,
        abs(extract(epoch from r.transaction_at - e.transaction_at))   as score
    from tx e
    join tx r
      on r.user_id = e.user_id
     and r.bank = 'revolut' and r.transaction_type = 'topup'
     and r.transaction_at between e.transaction_at - interval '{{ var("topup_window_before_hours") }} hours'
                              and e.transaction_at + interval '{{ var("topup_window_after_days") }} days'
    left join {{ ref('int_fx_daily_filled') }} fx
      on fx.rate_date = r.transaction_date and fx.currency = r.currency
    where e.bank = 'erste'
      and e.transaction_type = 'card_payment'
      and e.raw_counterparty ~* '^Revolut\*\*'
      and (
            (r.currency = e.currency and abs(-e.amount - r.amount) <= {{ tol }})
         or (r.currency <> e.currency and abs(r.amount * fx.rate_per_unit + e.amount) <= -e.amount * {{ fx_tol }})
      )
),

-- ------------------------------------------------------------------ 2. transfer to yourself at the other bank
own_name_rows as (
    select t.*
    from tx t
    join users u using (user_id)
    where t.transaction_type in ('transfer_in', 'transfer_out')
      and u.name_tokens <@ {{ name_tokens('t.counterparty_name') }}
),

own_name_candidates as (
    select
        o.transaction_key                                              as a_key,
        i.transaction_key                                              as b_key,
        abs(extract(epoch from i.transaction_at - o.transaction_at))   as score
    from own_name_rows o
    join own_name_rows i
      on i.user_id = o.user_id
     and i.bank <> o.bank
     and i.amount > 0 and o.amount < 0
     and i.currency = o.currency
     and abs(i.amount + o.amount) <= {{ tol }}
     -- by date: some Erste transfers have no time of day, only the booking date
     and i.transaction_date between o.transaction_date - 1 and o.transaction_date + {{ var("transfer_window_days") }}
),

-- ------------------------------------------------------------------ 3. household transfers
household_rows as (
    -- Erste: the partner account is another member's own Erste account
    select t.transaction_key, t.user_id, t.bank, t.amount, t.currency, t.transaction_at, t.transaction_date,
           me.household_id, other.user_id as other_user_id, 'household_account' as rule
    from tx t
    join memberships me
      on me.user_id = t.user_id and t.transaction_date between me.valid_from and me.valid_to
    join memberships other
      on other.household_id = me.household_id and other.user_id <> t.user_id
     and t.transaction_date between other.valid_from and other.valid_to
    join erste_accounts acc
      on acc.user_id = other.user_id and acc.own_account_hash = t.partner_account_hash
    where t.bank = 'erste'

    union all

    -- Revolut (and Erste rows without account): the counterparty's name is another member's name
    select t.transaction_key, t.user_id, t.bank, t.amount, t.currency, t.transaction_at, t.transaction_date,
           me.household_id, other.user_id, 'household_name'
    from tx t
    join memberships me
      on me.user_id = t.user_id and t.transaction_date between me.valid_from and me.valid_to
    join memberships other
      on other.household_id = me.household_id and other.user_id <> t.user_id
     and t.transaction_date between other.valid_from and other.valid_to
    where t.transaction_type in ('transfer_in', 'transfer_out')
      and (t.bank = 'revolut' or t.partner_account_hash is null)
      and other.name_tokens <@ {{ name_tokens('t.counterparty_name') }}
),

household_classified as (
    select distinct on (transaction_key) *
    from household_rows
    order by transaction_key, rule
),

household_candidates as (
    select
        o.transaction_key                                              as a_key,
        i.transaction_key                                              as b_key,
        abs(extract(epoch from i.transaction_at - o.transaction_at))   as score
    from household_classified o
    join household_classified i
      on i.user_id = o.other_user_id
     and o.user_id = i.other_user_id
     and i.household_id = o.household_id
     and o.amount < 0 and i.amount > 0
     and i.currency = o.currency
     and abs(i.amount + o.amount) <= {{ tol }}
     and i.transaction_date between o.transaction_date - 1 and o.transaction_date + {{ var("transfer_window_days") }}
),

{{ mutual_best_rounds('topup_candidates', 'topup', var('match_rounds')) }},
{{ mutual_best_rounds('own_name_candidates', 'own_name', var('match_rounds')) }},
{{ mutual_best_rounds('household_candidates', 'household', var('match_rounds')) }},

pairs as (
    select a_key, b_key, 'self' as internal_scope, 'revolut_topup' as match_rule from topup_matched
    union all
    select a_key, b_key, 'self', 'own_name_transfer' from own_name_matched
    union all
    select a_key, b_key, 'household', 'household_transfer' from household_matched
),

pair_rows as (
    select a_key as transaction_key, b_key as counterpart_key, md5(a_key || '|' || b_key) as transfer_pair_id,
           internal_scope, match_rule
    from pairs
    union all
    select b_key, a_key, md5(a_key || '|' || b_key), internal_scope, match_rule
    from pairs
),

-- the names a user's own accounts appear under, learned from matched own-name pairs:
-- a one-sided transfer to such a name (e.g. to an own account at a bank not in the data) is internal too
own_names as (
    select distinct t.user_id, {{ name_tokens('t.counterparty_name') }} as tokens
    from own_name_matched m
    join tx t on t.transaction_key in (m.a_key, m.b_key)
),

exchange_rows as (
    select sell_key as transaction_key, buy_key as counterpart_key, exchange_id as transfer_pair_id,
           'self' as internal_scope, 'currency_exchange' as match_rule
    from {{ ref('int_revolut_exchanges') }}
    union all
    select buy_key, sell_key, exchange_id, 'self', 'currency_exchange'
    from {{ ref('int_revolut_exchanges') }}
),

-- rows that are internal by themselves, even when the other side is not found
single_rows as (
    select transaction_key, null::text as counterpart_key, null::text as transfer_pair_id,
           'household' as internal_scope, rule as match_rule
    from household_classified

    union all

    select t.transaction_key, null, null, 'self',
           case
               when t.transaction_type = 'own_transfer'              then 'revolut_pocket'
               when t.transaction_type = 'exchange'                  then 'currency_exchange'
               when t.raw_counterparty ~* '^Revolut\*\*'             then 'revolut_topup'
               when t.transaction_type = 'topup'                     then 'revolut_topup'
               when acc.user_id is not null                          then 'own_account'
               when t.bank_category in ('Finanszírozás', 'Más bankoknál lévő saját számlák közötti átvezetés')
                                                                     then 'own_account_category'
               else 'own_name_unmatched'
           end
    from tx t
    left join erste_accounts acc
      on acc.user_id = t.user_id and acc.own_account_hash = t.partner_account_hash
    where t.transaction_type in ('own_transfer', 'exchange', 'topup')
       or (t.bank = 'erste' and t.raw_counterparty ~* '^Revolut\*\*')
       or exists (select 1 from own_names n
                  where n.user_id = t.user_id
                    and t.transaction_type in ('transfer_in', 'transfer_out')
                    and n.tokens = {{ name_tokens('t.counterparty_name') }})
       or acc.user_id is not null
       or t.bank_category in ('Finanszírozás', 'Más bankoknál lévő saját számlák közötti átvezetés')
),

all_rows as (
    select *, 1 as priority from pair_rows
    union all
    select *, 2 from exchange_rows
    union all
    select *, 3 from single_rows
)

select distinct on (transaction_key)
    transaction_key,
    internal_scope,
    match_rule,
    transfer_pair_id,
    counterpart_key,
    counterpart_key is not null as is_matched
from all_rows
order by transaction_key, priority
