{{ config(materialized='table') }}

with def as (
    select
        *,
        case
            when regexp_like(def_code, '^[0-9]+$') then lpad(def_code, 5, '0')
            else def_code
        end as normalized_def_code
    from {{ ref('silver_deficiencies') }}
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
),

det_def as (
    select
        imo,
        try_to_date(split_part(detention_id, '_', -1), 'DD.MM.YYYY') as detention_date,
        def_code,
        max(ro_responsibility) as ro_responsibility,
        boolor_agg(is_ro_responsible) as is_ro_responsible
    from {{ ref('silver_detention_deficiencies') }}
    group by imo, detention_date, def_code
)

select
    md5(d.inspection_id || '|' || coalesce(to_varchar(d.def_no), d.normalized_def_code, '')) as deficiency_key,
    d.inspection_id,
    i.insp_date,
    i.imo,
    i.company_imo,
    i.port_key,
    d.def_no,
    d.normalized_def_code as def_code,
    d.def_nature as specific_def_nature,
    coalesce(d.is_ground_for_detention, false) as is_ground_for_detention,
    i.is_detained as inspection_is_detained,
    dd.ro_responsibility,
    dd.is_ro_responsible
from def d
inner join insp i
    on d.inspection_id = i.inspection_id
left join det_def dd
    on i.imo = dd.imo
   and i.insp_date = dd.detention_date
   and d.normalized_def_code = dd.def_code
