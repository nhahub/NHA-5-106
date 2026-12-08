{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        nullif(upper(trim(to_varchar("source_year"))), '') as source_year,
        nullif(trim(to_varchar("inspection_id")), '') as inspection_id,
        try_to_number(nullif(trim(to_varchar("def_no")), '')) as def_no,

        iff(
            upper(trim(to_varchar("def_code"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            upper(trim(to_varchar("def_code")))
        ) as def_code,

        iff(
            upper(trim(to_varchar("def_nature"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            trim(to_varchar("def_nature"))
        ) as def_nature,

        case
            when upper(trim(to_varchar("ground_for_detention"))) in ('YES', 'Y', 'TRUE', '1') then true
            when upper(trim(to_varchar("ground_for_detention"))) in ('NO', 'N', 'FALSE', '0') then false
            else null
        end as is_ground_for_detention
    from {{ ref('bronze_deficiencies') }}
)

select
    source_year,
    inspection_id,
    def_no,
    def_code,
    def_nature,
    is_ground_for_detention
from source_data
where inspection_id is not null
  and (def_no is not null or def_code is not null)
qualify row_number() over (
    partition by inspection_id, coalesce(to_varchar(def_no), def_code, '')
    order by loaded_at desc
) = 1
