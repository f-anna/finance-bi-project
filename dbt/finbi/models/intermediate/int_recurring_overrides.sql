-- Manual corrections to recurring-expense detection, one row per rule:
--   exclude  never treat the counterparty as recurring (e.g. a regular weekly shop)
--   include  treat it as recurring even if the data cannot show it yet (e.g. a single yearly charge), with
--            cadence (monthly / yearly) and optionally a known status (active / cancelled) and the next charge
--            (date and amount, e.g. a promo price that ends)
-- Rules come from the recurring_overrides seed (synthetic users) and, for real accounts, from the
-- FINBI_RECURRING_OVERRIDES environment variable (.env, not in git), entries separated by ";":
--   user:pattern:action[:cadence[:status[:next_charge_date[:next_amount_huf]]]]   (pattern is a regex on the merchant)

{%- set private = env_var('FINBI_RECURRING_OVERRIDES', '') %}

select
    user_id, counterparty_pattern, action, cadence, status, next_charge_date, next_amount_huf
from {{ ref('recurring_overrides') }}
{%- for item in private.split(';') if item.strip() %}
{%- set p = item.strip().split(':') %}
union all
select
    '{{ p[0] }}', '{{ p[1] }}', '{{ p[2] }}',
    {{ "'" ~ p[3] ~ "'" if p | length > 3 and p[3] else 'null' }},
    {{ "'" ~ p[4] ~ "'" if p | length > 4 and p[4] else 'null' }},
    {{ "date '" ~ p[5] ~ "'" if p | length > 5 and p[5] else 'null::date' }},
    {{ (p[6] | float) if p | length > 6 and p[6] else 'null::numeric' }}
{%- endfor %}
