select
    imo,
    count(*) as duplicate_count
from {{ ref('silver_ship_details') }}
group by imo
having count(*) > 1
