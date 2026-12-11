-- The canonical transaction: merchant, category, internal flag, HUF amount and real (inflation-adjusted) value.
--
-- Category, first match wins:
--   1. internal movement (int_transfer_matches)       -> Saját átvezetés / Háztartási átutalás / Devizaváltás
--   2. merchant_mapping seed (same rule on both banks, so Spotify is "Előfizetések" on Erste and Revolut alike)
--   3. Erste's own category (erste_category_mapping)
--   4. the category Erste gives the same merchant elsewhere ("learned" – Revolut has no categories)
--   5. a default by transaction type
-- A category is only used when its kind fits the sign: an outgoing payment never becomes income;
-- an incoming non-refund never becomes spending.

with tx as (
    select *
    from {{ ref('int_transactions_unioned') }}
    where is_completed
),

categories as (
    select * from {{ ref('categories') }}
),

mapped as (
    select
        t.*,
        m.merchant      as mapped_merchant,
        m.category      as mapped_category
    from tx t
    left join lateral (
        select mm.merchant, mm.category
        from {{ ref('merchant_mapping') }} mm
        where concat_ws(' ', t.raw_counterparty, t.memo) ~* mm.pattern
          and t.transaction_type not in ('own_transfer', 'exchange', 'topup', 'fee', 'interest', 'tax')
        order by mm.priority, mm.pattern
        limit 1
    ) m on true
),

named as (
    select
        m.*,
        coalesce(
            m.mapped_merchant,
            case
                when m.transaction_type in ('card_payment', 'card_refund', 'direct_debit')
                then regexp_replace(m.raw_counterparty, '\s+[0-9][0-9 .]*(SZ\.?)?$', '')   -- store numbers
            end,
            m.counterparty_name,
            case when m.transaction_type in ('fee', 'tax', 'interest') then initcap(m.bank) end
        )                                           as merchant,
        ec.category                                 as erste_category_mapped
    from mapped m
    left join {{ ref('erste_category_mapping') }} ec on ec.erste_category = m.bank_category
),

keyed as (
    select *, {{ merchant_key('merchant') }} as merchant_key
    from named
),

-- the category Erste most often gives a merchant (used for Revolut rows without a rule)
learned as (
    select distinct on (k.merchant_key) k.merchant_key, k.erste_category_mapped as learned_category
    from keyed k
    join categories c on c.category = k.erste_category_mapped and c.kind = 'expense'
    where k.bank = 'erste' and k.amount < 0 and k.merchant_key is not null
    group by k.merchant_key, k.erste_category_mapped
    order by k.merchant_key, count(*) desc, k.erste_category_mapped
),

matches as (
    select * from {{ ref('int_transfer_matches') }}
),

-- a category candidate is only valid when its kind fits the row's sign
fits as (
    select
        k.*,
        mt.internal_scope,
        mt.match_rule,
        mt.transfer_pair_id,
        mt.counterpart_key,
        coalesce(mt.is_matched, false)                                    as is_transfer_matched,
        (k.amount < 0 or k.transaction_type = 'card_refund')              as is_spending_side,
        l.learned_category
    from keyed k
    left join learned l using (merchant_key)
    left join matches mt using (transaction_key)
),

candidates as (
    select
        f.*,
        case
            when f.match_rule = 'currency_exchange'  then 'Devizaváltás'
            when f.internal_scope = 'self'           then 'Saját átvezetés'
            when f.internal_scope = 'household'      then 'Háztartási átutalás'
        end                                                               as cand_internal,
        (select c.category from categories c
          where c.category = f.mapped_category
            and c.kind = case when f.is_spending_side then 'expense' else 'income' end)     as cand_rule,
        (select c.category from categories c
          where c.category = f.erste_category_mapped
            and c.kind = case when f.is_spending_side then 'expense' else 'income' end)     as cand_bank,
        case when f.is_spending_side then f.learned_category end                            as cand_learned,
        case
            when f.transaction_type = 'fee'                                    then 'Banki díjak'
            when f.transaction_type = 'tax'                                    then 'Adók és járulékok'
            when f.transaction_type = 'interest'                               then 'Kamat és hozam'
            when f.transaction_type = 'atm_withdrawal'                         then 'Készpénzfelvétel'
            when f.transaction_type = 'transfer_out'
             and coalesce(f.counterparty_name, '') !~* '\m(kft|zrt|nyrt|bt|gmbh|ltd|inc|kollegium|alapitvany)\M'
                                                                               then 'Átutalás magánszemélynek'
            when f.is_spending_side                                            then 'Egyéb kiadás'
            else 'Egyéb bevétel'
        end                                                               as cand_default
    from fits f
),

categorised as (
    select
        *,
        coalesce(cand_internal, cand_rule, cand_bank, cand_learned, cand_default) as category,
        case
            when cand_internal is not null then 'transfer_match'
            when cand_rule is not null     then 'merchant_rule'
            when cand_bank is not null     then 'bank_category'
            when cand_learned is not null  then 'learned_from_erste'
            else 'default'
        end                                                               as category_source
    from candidates
)

select
    c.transaction_key,
    c.user_id,
    hh.household_id,
    c.bank,
    c.account_key,
    c.account_label,
    c.product,
    c.transaction_date,
    c.transaction_at,
    c.booking_date,
    c.transaction_type,
    c.bank_type,
    c.bank_category,
    c.raw_counterparty,
    c.counterparty_name,
    c.memo,
    c.merchant,
    c.merchant_key,
    c.category,
    cat.category_group,
    c.category_source,
    case
        when c.internal_scope is not null then 'internal'
        when cat.kind = 'income'          then 'income'
        else 'expense'
    end                                                         as direction,
    c.internal_scope,
    c.match_rule,
    c.transfer_pair_id,
    c.counterpart_key,
    c.is_transfer_matched,
    c.currency,
    c.amount,
    fx.rate_per_unit                                            as fx_rate,
    fx.is_filled                                                as fx_rate_is_filled,
    round(c.amount * fx.rate_per_unit, 2)                       as amount_huf,
    round(c.amount * fx.rate_per_unit * cpi.deflator_to_latest, 2) as amount_huf_real,
    cpi.is_estimated                                            as cpi_is_estimated,
    c.is_repeated_row,
    c._source_file
from categorised c
join categories cat on cat.category = c.category
left join {{ ref('int_fx_daily_filled') }} fx
  on fx.rate_date = c.transaction_date and fx.currency = c.currency
left join {{ ref('int_cpi_monthly') }} cpi
  on cpi.month = date_trunc('month', c.transaction_date)::date
left join {{ ref('households') }} hh
  on hh.user_id = c.user_id
 and c.transaction_date >= hh.valid_from
 and (hh.valid_to is null or c.transaction_date <= hh.valid_to)
