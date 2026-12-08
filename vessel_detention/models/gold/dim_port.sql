{{ config(materialized='table') }}

with inspection_ports as (
    select distinct
        coalesce(d.authority, nullif(upper(trim(split_part(split_part(i.place, '(', -1), ')', 1))), ''), 'UNKNOWN') as authority,
        coalesce(d.port, nullif(upper(trim(split_part(i.place, '(', 1))), ''), 'UNKNOWN') as port
    from {{ ref('silver_tokyo_mou_inspections') }} i
    left join {{ ref('silver_inspection_details') }} d
        on i.inspection_id = d.inspection_id
)

select
    md5(authority || '|' || port) as port_key,
    authority,
    port
from inspection_ports
