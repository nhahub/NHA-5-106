{{ config(materialized='incremental', incremental_strategy='append') }}
{{ bronze_incremental('staging', 'tokyo_mou_inspections') }}