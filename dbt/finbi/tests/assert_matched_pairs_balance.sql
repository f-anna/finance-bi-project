-- A matched same-currency pair moves money from one account to another: the two sides cancel out (±1 HUF).
select m.transfer_pair_id, sum(u.amount) as net
from {{ ref('int_transfer_matches') }} m
join {{ ref('int_transactions_unioned') }} u using (transaction_key)
where m.is_matched and m.match_rule <> 'currency_exchange'
group by m.transfer_pair_id
having count(distinct u.currency) = 1 and abs(sum(u.amount)) > {{ var('topup_amount_tolerance_huf') }}
