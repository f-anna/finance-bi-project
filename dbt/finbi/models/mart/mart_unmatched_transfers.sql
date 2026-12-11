-- Data quality: movements that look internal but whose other side was not found.
-- Savings-pocket moves are one-sided by design and are not listed.
select
    f.transaction_key,
    f.user_key,
    f.date_key,
    f.account_key,
    f.transaction_at,
    f.bank,
    f.amount_huf,
    f.raw_counterparty,
    f.match_rule,
    case f.match_rule
        when 'revolut_topup'        then case when f.bank = 'erste' then 'Erste → Revolut fizetés, nincs Revolut feltöltés'
                                          else 'Revolut feltöltés, nincs Erste terhelés' end
        when 'own_name_unmatched'   then 'Saját névre utalás, a másik oldal nincs az adatokban (más bank?)'
        when 'own_account_category' then 'Saját számlák közötti átvezetés (Erste kategória), párja nincs meg'
        when 'household_account'    then 'Háztartási tag számlájára, a tag oldalán nincs párja'
        when 'household_name'       then 'Háztartási tag nevére, a tag oldalán nincs párja'
    end                                        as reason
from {{ ref('fact_transaction') }} f
where f.internal_scope is not null
  and not f.is_transfer_matched
  and f.match_rule not in ('revolut_pocket', 'currency_exchange')
