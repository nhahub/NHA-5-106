{{ config(materialized='table') }}

select
    company_imo,
    coalesce(company_name, 'UNKNOWN') as company_name,
    coalesce(company_residence, 'UNKNOWN') as company_residence,
    coalesce(company_registered, 'UNKNOWN') as company_registered,
    company_phone,
    company_fax,
    company_email
from {{ ref('silver_company_details') }}
