{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        nullif(upper(trim(to_varchar("source_year"))), '') as source_year,
        nullif(trim(to_varchar("inspection_id")), '') as inspection_id,

        iff(
            upper(trim(to_varchar("type"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("type")))
        ) as insp_type,

        try_to_date(nullif(trim(to_varchar("date")), ''), 'DD.MM.YYYY') as insp_date,

        iff(
            upper(trim(to_varchar("place"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            trim(to_varchar("place"))
        ) as place,

        iff(
            upper(trim(to_varchar("flag_code"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("flag_code")))
        ) as flag_code,

        try_to_number(nullif(trim(to_varchar("imo")), '')) as imo,

        iff(
            upper(trim(to_varchar("ship_name"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("ship_name")))
        ) as ship_name,

        iff(
            upper(trim(to_varchar("callsign"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("callsign")))
        ) as callsign,

        try_to_number(nullif(trim(to_varchar("mmsi")), '')) as mmsi,

        iff(
            upper(trim(to_varchar("flag"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("flag")))
        ) as flag,

        try_to_number(nullif(trim(to_varchar("deficiencies")), '')) as deficiencies_count,

        case
            when upper(trim(to_varchar("detention"))) in ('YES', 'Y', 'TRUE', '1') then true
            when upper(trim(to_varchar("detention"))) in ('NO', 'N', 'FALSE', '0') then false
            else null
        end as is_detained,

        iff(
            upper(trim(to_varchar("risk_profile"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("risk_profile")))
        ) as risk_profile,

        try_to_number(nullif(trim(to_varchar("page")), '')) as source_page
    from {{ ref('bronze_tokyo_mou_inspections') }} 
)

select
    source_year,
    inspection_id,
    insp_type,
    insp_date,
    place,
    flag_code,
    imo,
    ship_name,
    callsign,
    mmsi,
    flag,
    deficiencies_count,
    is_detained,
    risk_profile,
    source_page
from source_data
where inspection_id is not null
qualify row_number() over (
    partition by inspection_id
    order by loaded_at desc
) = 1
