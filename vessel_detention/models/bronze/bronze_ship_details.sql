{{ config(materialized='incremental', incremental_strategy='append') }}
{{ bronze_incremental('staging', 'ship_details') }}