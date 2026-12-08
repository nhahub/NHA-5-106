{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        nullif(upper(trim(to_varchar("source_year"))), '') as source_year,
        nullif(trim(to_varchar("inspection_id")), '') as inspection_id,
        try_to_number(nullif(trim(to_varchar("cert_code")), '')) as cert_code,

        iff(
            upper(trim(to_varchar("cert_nature"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            trim(to_varchar("cert_nature"))
        ) as cert_nature,

        iff(
            upper(trim(to_varchar("issuing_authority"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            trim(to_varchar("issuing_authority"))
        ) as issuing_authority,

        try_to_date(nullif(trim(to_varchar("date_of_issue")), ''), 'DD.MM.YYYY') as date_of_issue,
        try_to_date(nullif(trim(to_varchar("date_of_expire")), ''), 'DD.MM.YYYY') as date_of_expire,

        iff(
            upper(trim(to_varchar("surveying_authority"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            trim(to_varchar("surveying_authority"))
        ) as surveying_authority,

        try_to_date(nullif(trim(to_varchar("date_of_survey")), ''), 'DD.MM.YYYY') as date_of_survey,

        iff(
            upper(trim(to_varchar("surveyed_port"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            upper(trim(to_varchar("surveyed_port")))
        ) as surveyed_port
    from {{ ref('bronze_certificates') }}
)

select
    source_year,
    inspection_id,
    cert_code,
    cert_nature,
    issuing_authority,
    date_of_issue,
    date_of_expire,
    surveying_authority,
    date_of_survey,
    surveyed_port
from source_data
where inspection_id is not null
  and cert_code is not null
qualify row_number() over (
    partition by inspection_id, cert_code, date_of_issue
    order by loaded_at desc
) = 1
