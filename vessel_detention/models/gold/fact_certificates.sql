{{ config(materialized='table') }}

with cert as (
    select * from {{ ref('silver_certificates') }}
),

insp as (
    select
        inspection_id,
        insp_date,
        imo,
        company_imo,
        port_key,
        is_detained
    from {{ ref('fact_inspections') }}
)

select
    md5(c.inspection_id || '|' || to_varchar(c.cert_code) || '|' || coalesce(to_varchar(c.date_of_issue), '')) as certificate_key,
    c.inspection_id,
    i.insp_date,
    i.imo,
    i.company_imo,
    i.port_key,
    c.cert_code,
    coalesce(c.issuing_authority, 'UNKNOWN') as issuing_authority,
    c.date_of_issue,
    c.date_of_expire,
    c.surveying_authority,
    c.date_of_survey,
    c.surveyed_port,
    iff(c.date_of_expire is not null and i.insp_date is not null and c.date_of_expire < i.insp_date, true, false) as is_expired_at_inspection,
    iff(c.date_of_expire is not null and i.insp_date is not null, datediff('day', i.insp_date, c.date_of_expire), null) as days_to_expiry
from cert c
inner join insp i
    on c.inspection_id = i.inspection_id
