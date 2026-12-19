SELECT (SELECT COUNT(*) FROM dim_date) AS dates,
       (SELECT COUNT(*) FROM dim_vehicle) AS vehicles,
       (SELECT COUNT(*) FROM dim_plant) AS plants,
       (SELECT COUNT(*) FROM dim_dealer) AS dealers,
       (SELECT COUNT(*) FROM dim_defect) AS defect_members,
       (SELECT SUM(units_produced) FROM fact_production) AS produced,
       (SELECT SUM(units_sold) FROM fact_sales) AS sold,
       (SELECT SUM(net_sales_amount) FROM fact_sales) AS net_inr,
       (SELECT COUNT(*) FROM fact_production p WHERE NOT EXISTS
           (SELECT 1 FROM fact_sales s WHERE s.vin=p.vin AND s.units_sold>0)) AS unsold
