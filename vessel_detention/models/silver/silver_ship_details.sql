{{ config(materialized='table') }}

with source_data as (
    select
        loaded_at,
        try_to_number(nullif(trim(to_varchar("imo")), '')) as imo,
        nullif(upper(trim("ship_name")), '') as ship_name,
        try_to_number(nullif(trim(to_varchar("mmsi")), '')) as mmsi,
        nullif(upper(trim("callsign")), '') as callsign,
        nullif(upper(trim("class_society")), '') as class_society,
        nullif(upper(trim("flag")), '') as flag,
        nullif(upper(trim("ship_type")), '') as ship_type,
        try_to_date(nullif(trim(to_varchar("keel_laid")), '')) as keel_laid,
        try_to_number(nullif(trim(to_varchar("deadweight")), '')) as deadweight,
        try_to_number(nullif(trim(to_varchar("tonnage")), '')) as tonnage
    from {{ ref('bronze_ship_details') }}
),

canonical_ship_details as (
    select
        imo,
        max_by(ship_name, iff(ship_name is not null, loaded_at, null)) as ship_name,
        max_by(mmsi, iff(mmsi is not null, loaded_at, null)) as mmsi,
        max_by(callsign, iff(callsign is not null, loaded_at, null)) as callsign,
        max_by(class_society, iff(class_society is not null, loaded_at, null)) as class_society,
        max_by(flag, iff(flag is not null, loaded_at, null)) as flag,
        max_by(ship_type, iff(ship_type is not null, loaded_at, null)) as ship_type,
        max_by(keel_laid, iff(keel_laid is not null, loaded_at, null)) as keel_laid,
        max_by(deadweight, iff(deadweight is not null, loaded_at, null)) as deadweight,
        max_by(tonnage, iff(tonnage is not null, loaded_at, null)) as tonnage
    from source_data
    where imo is not null
    group by imo
)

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
from canonical_ship_details
