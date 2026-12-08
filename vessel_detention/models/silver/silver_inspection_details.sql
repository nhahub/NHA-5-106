{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        nullif(upper(trim(to_varchar("source_year"))), '') as source_year,
        nullif(trim(to_varchar("inspection_id")), '') as inspection_id,
        try_to_date(nullif(trim(to_varchar("insp_date")), ''), 'DD.MM.YYYY') as insp_date,

        iff(
            upper(trim(to_varchar("authority"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("authority")))
        ) as authority,

        iff(
            upper(trim(to_varchar("port"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("port")))
        ) as port,

        iff(
            upper(trim(to_varchar("insp_type"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("insp_type")))
        ) as insp_type,

        case
            when upper(trim(to_varchar("detention"))) in ('YES', 'Y', 'TRUE', '1') then true
            when upper(trim(to_varchar("detention"))) in ('NO', 'N', 'FALSE', '0') then false
            else null
        end as is_detained
    from {{ ref('bronze_inspection_details') }}
)

select
    source_year,
    inspection_id,
    insp_date,
    authority,
    port,
    insp_type,
    is_detained
from source_data
where inspection_id is not null
qualify row_number() over (
    partition by inspection_id
    order by loaded_at desc
) = 1
