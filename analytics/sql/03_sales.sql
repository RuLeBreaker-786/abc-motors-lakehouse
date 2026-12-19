SELECT substr(d.full_date,1,7) AS sales_month, dl.region,dl.dealer_name,v.model_name,
       SUM(s.units_sold) AS units_sold, SUM(s.net_sales_amount) AS net_inr,
       ROUND(SUM(CASE WHEN s.units_sold>0 THEN s.net_sales_amount END)
           /NULLIF(SUM(CASE WHEN s.units_sold>0 THEN s.units_sold END),0),2) AS asp_inr,
       ROUND(100.0*SUM(s.discount_amount)/NULLIF(SUM(s.gross_amount),0),2) AS discount_pct,
       ROUND(AVG(s.production_to_sale_days),2) AS mean_lead_days
FROM fact_sales s
JOIN dim_date d ON d.date_key=s.date_key
JOIN dim_dealer dl ON dl.dealer_key=s.dealer_key
JOIN dim_vehicle v ON v.vehicle_key=s.vehicle_key
GROUP BY substr(d.full_date,1,7),dl.region,dl.dealer_name,v.model_name ORDER BY 1,2,3,4
