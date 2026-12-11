-- Every pair id has exactly two rows, one outgoing and one incoming.
select transfer_pair_id
from {{ ref('int_transfer_matches') }} m
join {{ ref('int_transactions_unioned') }} u using (transaction_key)
where m.transfer_pair_id is not null
group by transfer_pair_id
having count(*) <> 2 or count(*) filter (where u.amount < 0) <> 1
