-- KSH CPI (all items, "Összesen"), one row per month:
-- index vs previous month and vs the same month of the previous year (both = 100).
-- Cumulative periods ("január–május") are not months and are left out.

with src as (
    select distinct on (section, period_label, column_label)
        section, period_label, column_label, value
    from {{ source('raw', 'ksh_cpi') }}
    where column_label = 'Összesen'
    order by section, period_label, column_label, _loaded_at desc
),

parsed as (
    select
        make_date(
            split_part(period_label, '.', 1)::int,
            array_position(array['január', 'február', 'március', 'április', 'május', 'június', 'július',
                                 'augusztus', 'szeptember', 'október', 'november', 'december'],
                           trim(split_part(period_label, '.', 2))),
            1)                                                as month,
        case
            when section like 'Előző hónap%'                  then 'mom'
            when section like 'Az előző év azonos időszaka%'  then 'yoy'
        end                                                   as series,
        {{ parse_amount('value') }}                           as index_value
    from src
    where period_label ~ '^\d{4}\. [^ –-]+$'
)

select
    month,
    max(index_value) filter (where series = 'mom')  as cpi_mom,
    max(index_value) filter (where series = 'yoy')  as cpi_yoy
from parsed
where series is not null and month is not null
group by month
