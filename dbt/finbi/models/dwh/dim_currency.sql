with codes as (
    select distinct currency from {{ ref('int_fx_daily_filled') }}
    union
    select distinct currency from {{ ref('int_transactions_enriched') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['c.currency']) }}  as currency_key,
    c.currency,
    coalesce(n.currency_name, c.currency)                   as currency_name,
    coalesce(n.symbol, c.currency)                          as symbol,
    c.currency <> 'HUF'                                     as is_foreign
from codes c
left join (values ('HUF', 'magyar forint', 'Ft'), ('EUR', 'euró', '€'), ('USD', 'amerikai dollár', '$'),
                  ('GBP', 'angol font', '£'), ('CHF', 'svájci frank', 'CHF')) as n(currency, currency_name, symbol)
  using (currency)
