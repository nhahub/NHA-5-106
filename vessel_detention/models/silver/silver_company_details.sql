{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        try_to_number(nullif(trim(to_varchar("source_year")), '')) as source_year,
        nullif(trim(to_varchar("inspection_id")), '') as inspection_id,
        try_to_number(nullif(trim(to_varchar("company_imo")), '')) as company_imo,

        iff(
            upper(trim(to_varchar("company_name"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("company_name")))
        ) as company_name,

        iff(
            upper(trim(to_varchar("company_residence"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("company_residence")))
        ) as company_residence,

        iff(
            upper(trim(to_varchar("company_registered"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', 'UNKNOWN'),
            null,
            upper(trim(to_varchar("company_registered")))
        ) as company_registered,

        iff(
            upper(trim(to_varchar("company_phone"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', '0'),
            null,
            trim(to_varchar("company_phone"))
        ) as company_phone,

        iff(
            upper(trim(to_varchar("company_fax"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL', '0'),
            null,
            trim(to_varchar("company_fax"))
        ) as company_fax,

        iff(
            upper(trim(to_varchar("company_email"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            lower(trim(to_varchar("company_email")))
        ) as company_email
    from {{ ref('bronze_company_details') }}
),

versioned_data as (
    select
        *,
        to_varchar(loaded_at, 'YYYY-MM-DD HH24:MI:SS.FF9')
            || '|' || lpad(to_varchar(coalesce(source_year, 0)), 4, '0')
            || '|' || coalesce(inspection_id, '') as record_version
    from source_data
    where company_imo is not null
      and company_imo > 0
),

canonical_company_details as (
    select
        company_imo,
        max_by(company_name, iff(company_name is not null, record_version, null)) as company_name,
        max_by(company_residence, iff(company_residence is not null, record_version, null)) as company_residence,
        max_by(company_registered, iff(company_registered is not null, record_version, null)) as company_registered,
        max_by(company_phone, iff(company_phone is not null, record_version, null)) as company_phone,
        max_by(company_fax, iff(company_fax is not null, record_version, null)) as company_fax,
        max_by(company_email, iff(company_email is not null, record_version, null)) as company_email
    from versioned_data
    group by company_imo
)

select
    company_imo,
    company_name,
    company_residence,
    company_registered,
    company_phone,
    company_fax,
    company_email
from canonical_company_details
