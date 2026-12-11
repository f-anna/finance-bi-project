-- The Python forecast was run after the current mart build: every origin with variable spending has ML rows.
select r.origin_date, r.user_key
from {{ ref('mart_forecast_runrate') }} r
left join {{ source('ml', 'forecast_ml') }} ml using (origin_date, user_key)
where r.variable_remaining_huf > 0
group by 1, 2
having count(ml.origin_date) = 0
