-- Internal movements (own accounts, household, exchanges) must never be counted as income or spending.
select transaction_key
from {{ ref('fact_transaction') }}
where direction = 'internal' and (spend_huf is not null or income_huf is not null)
