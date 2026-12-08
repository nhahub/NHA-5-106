{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        nullif(upper(trim(to_varchar("source_year"))), '') as source_year,
        nullif(trim(to_varchar("detention_id")), '') as detention_id,
        try_to_number(nullif(trim(to_varchar("month")), '')) as detention_month,
        try_to_number(nullif(trim(to_varchar("imo")), '')) as imo,

        iff(
            upper(trim(to_varchar("ship_name"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("ship_name")))
        ) as ship_name,

        iff(
            upper(trim(to_varchar("flag"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("flag")))
        ) as flag,

        nullif(trim(to_varchar("year_of_build")), '') as raw_year_of_build,
        try_to_number(nullif(trim(to_varchar("gross_tonnage")), '')) as gross_tonnage,

        iff(
            upper(trim(to_varchar("ship_type"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("ship_type")))
        ) as ship_type,

        iff(
            upper(trim(to_varchar("class_society"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            trim(to_varchar("class_society"))
        ) as class_society,

        iff(
            upper(trim(rtrim(to_varchar("related_ros"), '; '))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            trim(rtrim(to_varchar("related_ros"), '; '))
        ) as related_ros,

        iff(
            upper(trim(to_varchar("company"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("company")))
        ) as company_name,

        iff(
            upper(trim(to_varchar("place_of_detention"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            trim(to_varchar("place_of_detention"))
        ) as place_of_detention,

        try_to_date(nullif(trim(to_varchar("date_of_detention")), ''), 'DD.MM.YYYY') as date_of_detention,
        try_to_date(nullif(trim(to_varchar("date_of_release")), ''), 'DD.MM.YYYY') as date_of_release,
        try_to_number(nullif(trim(to_varchar("detention_days")), '')) as raw_detention_days,
        nullif(trim(to_varchar("deficiencies_raw")), '') as deficiencies_raw
    from {{ ref('bronze_detentions') }}
),

cleaned as (
    select
        source_year,
        detention_id,
        detention_month,
        imo,
        ship_name,
        flag,
        coalesce(
            try_to_date(raw_year_of_build, 'YYYY-MM-DD'),
            try_to_date(raw_year_of_build, 'DD.MM.YYYY')
        ) as build_date,
        coalesce(
            year(try_to_date(raw_year_of_build, 'YYYY-MM-DD')),
            year(try_to_date(raw_year_of_build, 'DD.MM.YYYY')),
            try_to_number(raw_year_of_build)
        ) as year_of_build,
        gross_tonnage,
        ship_type,
        class_society,
        related_ros,
        company_name,
        place_of_detention,
        nullif(upper(trim(split_part(place_of_detention, ',', -1))), '') as country_of_detention,
        date_of_detention,
        date_of_release,
        coalesce(
            raw_detention_days,
            datediff('day', date_of_detention, date_of_release)
        ) as detention_days,
        deficiencies_raw,
        loaded_at
    from source_data
    where detention_id is not null
)

select
    source_year,
    detention_id,
    detention_month,
    imo,
    ship_name,
    flag,
    build_date,
    year_of_build,
    gross_tonnage,
    ship_type,
    class_society,
    related_ros,
    company_name,
    place_of_detention,
    country_of_detention,
    date_of_detention,
    date_of_release,
    detention_days,
    deficiencies_raw
from cleaned
qualify row_number() over (
    partition by detention_id
    order by loaded_at desc
) = 1
