-- The reconstructed Erste balance (anchor ± transactions) should not go far below zero: a deep negative balance
-- means a missing export file or a wrong anchor. Small dips are timing (card payment vs booking of income).
{{ config(severity='warn') }}

select account_key, min(balance_original) as min_balance, (array_agg(balance_date order by balance_original))[1] as on_date
from {{ ref('mart_consolidated_balance') }}
where bank = 'erste'
group by account_key
having min(balance_original) < -10000
