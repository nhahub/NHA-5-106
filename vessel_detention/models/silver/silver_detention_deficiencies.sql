{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        nullif(upper(trim(to_varchar("source_year"))), '') as source_year,
        nullif(trim(to_varchar("detention_id")), '') as detention_id,
        try_to_number(nullif(trim(to_varchar("imo")), '')) as imo,

        iff(
            upper(trim(to_varchar("code"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            trim(to_varchar("code"))
        ) as raw_code,

        iff(
            upper(trim(to_varchar("nature"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            trim(to_varchar("nature"))
        ) as def_nature,

        iff(
            upper(trim(to_varchar("ro"))) in ('', '-', '--', 'N/A', 'NA', 'NONE', 'NULL'),
            null,
            trim(to_varchar("ro"))
        ) as ro_responsibility
    from {{ ref('bronze_detention_deficiencies') }}
),

cleaned as (
    select
        source_year,
        detention_id,
        imo,
        -- إرجاع الصفر على الشمال للأكواد المكونة من أرقام لتصبح 5 خانات (مثل 3108 -> 03108)
        case
            when raw_code is null then null
            when regexp_like(raw_code, '^[0-9]+$') then lpad(raw_code, 5, '0')
            else upper(raw_code)
        end as def_code,
        nullif(upper(trim(split_part(def_nature, ' - ', 1))), '') as def_category,
        def_nature,
        ro_responsibility,
        case
            when ro_responsibility is null then null
            when lower(ro_responsibility) like 'no responsibility%' then false
            else true
        end as is_ro_responsible,
        loaded_at
    from source_data
    where detention_id is not null
      and raw_code is not null
)

select
    source_year,
    detention_id,
    imo,
    def_code,
    def_category,
    def_nature,
    ro_responsibility,
    is_ro_responsible
from cleaned
-- نضم def_nature و ro_responsibility في الـ partition لأن نفس الكود العام ممكن يتكرر مرتين بتفاصيل مختلفة في نفس الاحتجاز
qualify row_number() over (
    partition by detention_id, def_code, coalesce(def_nature, ''), coalesce(ro_responsibility, '')
    order by loaded_at desc
) = 1
