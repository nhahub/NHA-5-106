{{ config(materialized='table') }}

with base_ships as (
    select
        imo,
        ship_name,
        mmsi,
        callsign,
        class_society,
        flag,
        ship_type,
        keel_laid,
        deadweight,
        tonnage
    from {{ ref('silver_ship_details') }}
),

missing_ships_from_inspections as (
    select
        imo,
        max_by(ship_name, insp_date) as ship_name,
        max_by(mmsi, insp_date) as mmsi,
        max_by(callsign, insp_date) as callsign,
        null as class_society,
        max_by(flag, insp_date) as flag,
        null as ship_type,
        null as keel_laid,
        null as deadweight,
        null as tonnage
    from {{ ref('silver_tokyo_mou_inspections') }}
    where imo is not null
      and imo not in (select imo from base_ships)
    group by imo
),

all_ships as (
    select * from base_ships
    union all
    select * from missing_ships_from_inspections
)

select
    imo,
    coalesce(ship_name, 'UNKNOWN') as ship_name,
    mmsi,
    callsign,
    coalesce(class_society, 'UNKNOWN') as class_society,
    coalesce(flag, 'UNKNOWN') as flag,
    coalesce(ship_type, 'UNKNOWN') as ship_type,
    keel_laid,
    year(keel_laid) as build_year,
    deadweight,
    tonnage,
    case
        when tonnage is null then 'Unknown'
        when tonnage < 5000 then 'Small (< 5k GT)'
        when tonnage < 25000 then 'Medium (5k - 25k GT)'
        when tonnage < 60000 then 'Large (25k - 60k GT)'
        else 'Very Large (60k+ GT)'
    end as ship_size_category
from all_ships
