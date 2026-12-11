-- Calendar from 2017 (KSH CPI history) to the end of next year (forecast), Hungarian labels and holidays.
-- date_key = yyyymmdd (integer), the usual date key format for Power BI.

{%- set last_year = modules.datetime.date.today().year + 1 %}

with spine as (
    {{ dbt_utils.date_spine(datepart="day",
                            start_date="cast('2017-01-01' as date)",
                            end_date="cast('" ~ (last_year + 1) ~ "-01-01' as date)") }}
),

days as (
    select date_day::date as date from spine
),

-- Easter Sunday per year (anonymous Gregorian algorithm) for the moving holidays
years as (
    select distinct extract(year from date)::int as y from days
),

easter as (
    select
        y,
        make_date(y, (h + l - 7 * m + 114) / 31, ((h + l - 7 * m + 114) % 31) + 1) as easter_sunday
    from (
        select y, h, l, (a + 11 * h + 22 * l) / 451 as m
        from (
            select y, a, h, (32 + 2 * e + 2 * i - h - k) % 7 as l
            from (
                select y, a, e, i, k, (19 * a + b - d - g + 15) % 30 as h
                from (
                    select y, y % 19 as a, y / 100 as b, (y % 100) / 4 as i, (y % 100) % 4 as k,
                           (y / 100) / 4 as d, (y / 100) % 4 as e,
                           ((y / 100) - ((y / 100) + 8) / 25 + 1) / 3 as g
                    from years
                ) s1
            ) s2
        ) s3
    ) s4
),

holidays as (
    select make_date(y, md / 100, md % 100) as date, name
    from years
    cross join (values (101, 'Újév'), (315, 'Nemzeti ünnep'), (501, 'A munka ünnepe'), (820, 'Államalapítás ünnepe'),
                       (1023, 'Nemzeti ünnep'), (1101, 'Mindenszentek'), (1225, 'Karácsony'), (1226, 'Karácsony'))
         as f(md, name)
    union all
    select easter_sunday - 2, 'Nagypéntek' from easter
    union all
    select easter_sunday + 1, 'Húsvéthétfő' from easter
    union all
    select easter_sunday + 50, 'Pünkösdhétfő' from easter
)

select
    (extract(year from d.date) * 10000 + extract(month from d.date) * 100 + extract(day from d.date))::int as date_key,
    d.date,
    extract(year from d.date)::int                                         as year,
    extract(quarter from d.date)::int                                      as quarter,
    extract(year from d.date)::int || '. Q' || extract(quarter from d.date)::int as year_quarter,
    extract(month from d.date)::int                                        as month,
    (array['január', 'február', 'március', 'április', 'május', 'június', 'július', 'augusztus',
           'szeptember', 'október', 'november', 'december'])[extract(month from d.date)::int]   as month_name,
    (array['jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.',
           'dec.'])[extract(month from d.date)::int]                       as month_short,
    to_char(d.date, 'YYYY-MM')                                             as year_month,
    extract(year from d.date)::int || '. '
      || (array['jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.',
                'dec.'])[extract(month from d.date)::int]                  as year_month_label,
    (extract(year from d.date) * 100 + extract(month from d.date))::int    as year_month_sort,
    date_trunc('month', d.date)::date                                      as month_start,
    extract(day from d.date)::int                                          as day_of_month,
    extract(day from (date_trunc('month', d.date) + interval '1 month - 1 day'))::int as days_in_month,
    extract(isodow from d.date)::int                                       as weekday_number,   -- 1 = hétfő
    (array['hétfő', 'kedd', 'szerda', 'csütörtök', 'péntek', 'szombat', 'vasárnap'])[extract(isodow from d.date)::int]
                                                                           as weekday_name,
    (array['H', 'K', 'Sze', 'Cs', 'P', 'Szo', 'V'])[extract(isodow from d.date)::int] as weekday_short,
    extract(week from d.date)::int                                         as iso_week,
    extract(isodow from d.date) >= 6                                       as is_weekend,
    h.name is not null                                                     as is_holiday,
    h.name                                                                 as holiday_name,
    extract(isodow from d.date) < 6 and h.name is null                     as is_workday,
    d.date <= current_date                                                 as is_past,
    date_trunc('month', d.date) = date_trunc('month', current_date)        as is_current_month
from days d
left join (select distinct on (date) date, name from holidays order by date, name) h using (date)
