-- Aging proxy as of the supplied DAY3 processing date. Active positive invoices only.
SELECT p.vin,v.model_name,p.completion_date,
       date_diff('day',CAST(p.completion_date AS DATE),DATE '2026-12-17') AS days_since_completion
FROM fact_production p JOIN dim_vehicle v ON v.vehicle_key=p.vehicle_key
WHERE NOT EXISTS (SELECT 1 FROM fact_sales s WHERE s.vin=p.vin AND s.units_sold>0)
ORDER BY days_since_completion DESC
