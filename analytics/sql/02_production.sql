SELECT d.full_date, p.plant_name, v.model_name,
       SUM(f.units_produced) AS units,
       ROUND(SUM(CASE WHEN f.units_produced>0 THEN f.actual_hours END)
           /NULLIF(SUM(CASE WHEN f.units_produced>0 THEN f.units_produced END),0),2) AS hours_per_vehicle,
       ROUND(AVG(f.cycle_time_hours),2) AS mean_cycle_hours,
       COUNT(f.first_pass_flag) AS known_inspections,
       ROUND(100.0*SUM(f.first_pass_flag)/NULLIF(COUNT(f.first_pass_flag),0),2) AS known_first_pass_pct,
       SUM(f.defect_count) AS known_defects,
       CASE WHEN COUNT(f.defect_count)=COUNT(*) THEN ROUND(100.0*SUM(f.defect_count)/NULLIF(SUM(f.units_produced),0),2) END AS defects_per_100,
       CASE WHEN COUNT(f.rework_hours)=COUNT(*) THEN ROUND(SUM(f.rework_hours)/NULLIF(SUM(f.units_produced),0),2) END AS rework_hours_per_vehicle
FROM fact_production f
JOIN dim_date d ON d.date_key=f.date_key
JOIN dim_plant p ON p.plant_key=f.plant_key
JOIN dim_vehicle v ON v.vehicle_key=f.vehicle_key
GROUP BY d.full_date,p.plant_name,v.model_name ORDER BY 1,2,3
