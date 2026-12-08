{{ config(materialized='table') }}

with cert_counts as (
    select
        cert_code,
        cert_nature,
        count(*) as usage_count
    from {{ ref('silver_certificates') }}
    where cert_code is not null
    group by cert_code, cert_nature
)

select
    cert_code,
    coalesce(cert_nature, 'UNKNOWN CERTIFICATE (' || to_varchar(cert_code) || ')') as cert_nature
from cert_counts
qualify row_number() over (
    partition by cert_code
    order by
        iff(cert_nature is not null, 1, 2),
        usage_count desc
) = 1
