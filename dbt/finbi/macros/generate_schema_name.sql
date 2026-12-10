{#
  Use the configured +schema as-is (stage, dwh, mart) instead of dbt's default
  "<target_schema>_<custom_schema>" naming, so every layer is its own schema.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
