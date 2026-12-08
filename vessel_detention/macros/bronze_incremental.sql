{% macro bronze_incremental(source_name, table_name) %}

with source_data as (
    select
        s.*,
        hash(s.*) as row_hash,
        current_timestamp() as loaded_at
    from {{ source(source_name, table_name) }} s
)

select *
from source_data
{% if is_incremental() %}
where not exists (
    select 1
    from {{ this }} target
    where target.row_hash = source_data.row_hash
)
{% endif %}
qualify row_number() over (partition by row_hash order by loaded_at) = 1

{% endmacro %}
