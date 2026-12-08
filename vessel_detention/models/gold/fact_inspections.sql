{{ config(materialized='table') }}

with inspections as (
    select * from {{ ref('silver_tokyo_mou_inspections') }}
),

details as (
    select * from {{ ref('silver_inspection_details') }}
),

ships as (
    select imo, keel_laid from {{ ref('dim_ship') }}
),

inspection_company as (
    select
        nullif(trim(to_varchar("inspection_id")), '') as inspection_id,
        try_to_number(nullif(trim(to_varchar("company_imo")), '')) as company_imo
    from {{ ref('bronze_company_details') }}
    where "inspection_id" is not null
    qualify row_number() over (
        partition by nullif(trim(to_varchar("inspection_id")), '')
        order by
            iff(try_to_number(nullif(trim(to_varchar("company_imo")), '')) > 0, 1, 2),
            loaded_at desc
    ) = 1
),

deficiencies_agg as (
    select
        inspection_id,
        count(*) as logged_deficiencies_count,
        sum(iff(is_ground_for_detention = true, 1, 0)) as detention_grounds_count
    from {{ ref('silver_deficiencies') }}
    group by inspection_id
),

certificates_agg as (
    select
        c.inspection_id,
        count(*) as total_certificates_count,
        sum(iff(c.date_of_expire is not null and i.insp_date is not null and c.date_of_expire < i.insp_date, 1, 0)) as expired_certificates_count
    from {{ ref('silver_certificates') }} c
    inner join inspections i
        on c.inspection_id = i.inspection_id
    group by c.inspection_id
),

detentions_dedup as (
    select
        imo,
        date_of_detention,
        detention_id,
        detention_days,
        date_of_release,
        related_ros
    from {{ ref('silver_detention') }}
    where imo is not null
      and date_of_detention is not null
    qualify row_number() over (
        partition by imo, date_of_detention
        order by detention_days desc nulls last
    ) = 1
),

enriched as (
    select
        i.inspection_id,
        i.source_year,
        i.insp_date,
        i.imo,
        ic.company_imo,
        coalesce(d.authority, nullif(upper(trim(split_part(split_part(i.place, '(', -1), ')', 1))), ''), 'UNKNOWN') as authority,
        coalesce(d.port, nullif(upper(trim(split_part(i.place, '(', 1))), ''), 'UNKNOWN') as port,
        coalesce(d.insp_type, i.insp_type, 'UNKNOWN') as insp_type,
        coalesce(i.risk_profile, 'UNKNOWN') as risk_profile,

        -- مقاييس التفتيش والعيوب
        coalesce(i.deficiencies_count, def.logged_deficiencies_count, 0) as deficiencies_count,
        coalesce(def.detention_grounds_count, 0) as detention_grounds_count,

        -- مقاييس الشهادات
        coalesce(cert.total_certificates_count, 0) as total_certificates_count,
        coalesce(cert.expired_certificates_count, 0) as expired_certificates_count,

        -- مقاييس الاحتجاز
        coalesce(d.is_detained, i.is_detained, false) as is_detained,
        iff(coalesce(d.is_detained, i.is_detained, false) = true, 1, 0) as detention_flag,
        det.detention_id,
        det.detention_days,
        det.date_of_release,
        det.related_ros,

        -- عمر السفينة بالسنين وقت التفتيش
        iff(
            s.keel_laid is not null and i.insp_date is not null and i.insp_date >= s.keel_laid,
            round(datediff('day', s.keel_laid, i.insp_date) / 365.25, 1),
            null
        ) as ship_age_years
    from inspections i
    left join details d
        on i.inspection_id = d.inspection_id
    left join ships s
        on i.imo = s.imo
    left join inspection_company ic
        on i.inspection_id = ic.inspection_id
    left join deficiencies_agg def
        on i.inspection_id = def.inspection_id
    left join certificates_agg cert
        on i.inspection_id = cert.inspection_id
    left join detentions_dedup det
        on i.imo = det.imo
       and i.insp_date = det.date_of_detention
)

select
    inspection_id,
    source_year,
    insp_date,
    imo,
    company_imo,
    md5(authority || '|' || port) as port_key,
    insp_type,
    risk_profile,
    ship_age_years,
    deficiencies_count,
    detention_grounds_count,
    total_certificates_count,
    expired_certificates_count,
    is_detained,
    detention_flag,
    detention_id,
    detention_days,
    date_of_release,
    related_ros
from enriched
