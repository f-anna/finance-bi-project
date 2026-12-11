{#- Batches that count: for every landing file only its latest load (a re-exported file replaces the old one). -#}
{% macro current_batches(log_source) -%}
    select distinct on (file_path) batch_id
    from {{ source('raw', 'load_log') }}
    where source = '{{ log_source }}'
    order by file_path, loaded_at desc
{%- endmacro %}


{#- "-12 345" (Erste: NBSP thousands separator), "1 234,5" or "-1234.56" -> numeric -#}
{% macro parse_amount(expr) -%}
    nullif(replace(replace(replace({{ expr }}, chr(160), ''), ' ', ''), ',', '.'), '')::numeric
{%- endmacro %}


{#- Lower case, accents removed, Erste's apostrophe accents ("MA'V") dropped. -#}
{% macro fold(expr) -%}
    translate(replace(lower(coalesce({{ expr }}, '')), '''', ''),
              'áéíóöőúüűäàâãçèêëîïôõûùÿ', 'aeiooouuuaaaaceeeiioouuy')
{%- endmacro %}


{#- Sorted name tokens: "ÁKOS KOVÁCS" and "Kovács Ákos" give the same array. -#}
{% macro name_tokens(expr) -%}
    array(select t from unnest(regexp_split_to_array({{ fold(expr) }}, '[^a-z0-9]+')) as t
          where t <> '' order by t)
{%- endmacro %}


{#- Merchant key for grouping: folded, legal forms and store numbers removed. -#}
{% macro merchant_key(expr) -%}
    nullif(regexp_replace(
        regexp_replace({{ fold(expr) }}, '\m(kft|zrt|nyrt|bt|gmbh|uab|ltd|inc|kereskedelmi|korlatolt felelossegu tarsasag)\M\.?', '', 'g'),
        '[^a-z]+', '', 'g'), '')
{%- endmacro %}


{#-
  One-to-one matching of candidate pairs, nearest first ("greedy" in rounds):
  in each round a pair is taken when it is the best candidate for both sides; matched
  rows are removed and the next round runs on the rest.
  `candidates` must have a_key, b_key and score (lower = better).
  Produces CTEs <prefix>_round_1 .. _n and <prefix>_matched (a_key, b_key, score, match_round).
-#}
{% macro mutual_best_rounds(candidates, prefix, rounds) -%}
{%- for i in range(1, rounds + 1) %}
{{ prefix }}_round_{{ i }} as (
    select a_key, b_key, score, {{ i }} as match_round
    from (
        select c.*,
               row_number() over (partition by a_key order by score, b_key) as rank_a,
               row_number() over (partition by b_key order by score, a_key) as rank_b
        from {{ candidates }} c
        {%- if i > 1 %}
        where not exists (select 1 from (
            {%- for j in range(1, i) %}
            select a_key, b_key from {{ prefix }}_round_{{ j }}{% if not loop.last %} union all{% endif %}
            {%- endfor %}
        ) m where m.a_key = c.a_key or m.b_key = c.b_key)
        {%- endif %}
    ) ranked
    where rank_a = 1 and rank_b = 1
),
{%- endfor %}
{{ prefix }}_matched as (
    {%- for i in range(1, rounds + 1) %}
    select * from {{ prefix }}_round_{{ i }}{% if not loop.last %} union all{% endif %}
    {%- endfor %}
)
{%- endmacro %}
