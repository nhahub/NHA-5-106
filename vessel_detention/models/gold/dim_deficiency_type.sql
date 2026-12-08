{{ config(materialized='table') }}

with all_def_records as (
    select
        case
            when regexp_like(def_code, '^[0-9]+$') then lpad(def_code, 5, '0')
            else def_code
        end as def_code,
        iff(def_nature like '% - %', nullif(upper(trim(split_part(def_nature, ' - ', 1))), ''), null) as parsed_category,
        def_nature
    from {{ ref('silver_deficiencies') }}
    where def_code is not null

    union all

    select
        def_code,
        def_category as parsed_category,
        def_nature
    from {{ ref('silver_detention_deficiencies') }}
    where def_code is not null
),

code_stats as (
    select
        def_code,
        parsed_category,
        def_nature,
        count(*) as usage_count
    from all_def_records
    group by def_code, parsed_category, def_nature
)

select
    def_code,
    coalesce(parsed_category, 'UNCLASSIFIED') as def_category,
    coalesce(def_nature, 'UNKNOWN DEFICIENCY (' || def_code || ')') as standard_def_nature
from code_stats
qualify row_number() over (
    partition by def_code
    order by
        iff(parsed_category is not null, 1, 2),
        iff(def_nature is not null, 1, 2),
        usage_count desc
) = 1
