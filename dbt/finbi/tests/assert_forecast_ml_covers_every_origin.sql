-- The Python forecast was run after the current mart build: every origin × user with variable spending left
-- to forecast has ML rows. (Anchored on mart_forecast_comparison so it runs AFTER the Python step.)
select origin_date, user_key
from {{ ref('mart_forecast_comparison') }}
group by 1, 2
having sum(variable_remaining_runrate_huf) > 0
   and count(ml_model) = 0
