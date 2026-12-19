SELECT COUNT(*) AS completed, COUNT(first_pass_flag) AS known_inspections,
       COUNT(*)-COUNT(first_pass_flag) AS unknown_inspections,
       SUM(defect_count) AS known_defects,
       ROUND(100.0*SUM(first_pass_flag)/NULLIF(COUNT(first_pass_flag),0),2) AS known_first_pass_pct,
       SUM(rework_hours) AS known_rework_hours
FROM fact_production
