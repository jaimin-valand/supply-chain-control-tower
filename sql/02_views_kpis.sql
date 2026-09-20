-- ============================================================================
-- Aquaforce Supply Chain BI - KPI view layer
--
-- One view per dashboard tile. Tableau (or Power BI, or a notebook) connects to
-- these views, not to the raw tables, so the business logic lives in exactly
-- one place. Change a threshold here and every tool that reads the model agrees.
--
-- Every view is period-agnostic: it derives the reporting year from the data
-- itself, so loading a different dataset shifts the whole dashboard with it.
-- ============================================================================

DROP VIEW IF EXISTS v_shipments;
CREATE VIEW v_shipments AS
SELECT
    s.shipment_id, s.order_id, s.ship_date, s.delivery_date, s.order_date,
    -- two time bases, deliberately: service KPIs are measured on the order
    -- cohort (an order placed in December is judged in December even if it
    -- lands in January), physical activity is measured on despatch date.
    CAST(substr(s.order_date, 1, 4) AS INTEGER)       AS year,
    substr(s.order_date, 1, 7)                        AS year_month,
    CAST(substr(s.order_date, 6, 2) AS INTEGER)       AS month_no,
    CAST(substr(s.ship_date, 1, 4) AS INTEGER)        AS ship_year,
    substr(s.ship_date, 1, 7)                         AS ship_year_month,
    s.qty_ordered, s.qty_shipped, s.freight_cost, s.carrier,
    s.lead_time_days, s.is_delivered, s.on_time_flag, s.in_full_flag, s.otif_flag,
    s.qty_shipped * p.unit_cost                       AS cogs_value,
    p.product_id, p.product_name, p.category, p.subcategory, p.abc_class, p.unit_cost,
    l.location_id, l.warehouse, l.city, l.region, l.country,
    v.vendor_id, v.vendor_name, v.vendor_tier, v.promised_lead_time_days
FROM fact_shipments s
JOIN dim_product  p ON p.product_key  = s.product_key
JOIN dim_location l ON l.location_key = s.location_key
LEFT JOIN dim_vendor v ON v.vendor_key = s.vendor_key;

DROP VIEW IF EXISTS v_orders;
CREATE VIEW v_orders AS
SELECT
    o.order_id, o.order_date, o.requested_delivery_date,
    CAST(substr(o.order_date, 1, 4) AS INTEGER)  AS year,
    substr(o.order_date, 1, 7)                   AS year_month,
    CAST(substr(o.order_date, 6, 2) AS INTEGER)  AS month_no,
    o.qty_ordered, o.unit_price, o.order_value,
    p.product_id, p.product_name, p.category, p.abc_class,
    l.location_id, l.warehouse, l.region,
    v.vendor_id, v.vendor_name, v.vendor_tier
FROM fact_orders o
JOIN dim_product  p ON p.product_key  = o.product_key
JOIN dim_location l ON l.location_key = o.location_key
LEFT JOIN dim_vendor v ON v.vendor_key = o.vendor_key;

DROP VIEW IF EXISTS v_inventory;
CREATE VIEW v_inventory AS
SELECT
    i.snapshot_date,
    CAST(substr(i.snapshot_date, 1, 4) AS INTEGER) AS year,
    substr(i.snapshot_date, 1, 7)                  AS year_month,
    i.on_hand_qty, i.in_transit_qty, i.safety_stock, i.unit_cost,
    i.inventory_value, i.avg_daily_demand, i.days_of_stock,
    i.below_safety_flag, i.risk_level, i.stock_status,
    p.product_id, p.product_name, p.category, p.abc_class,
    l.location_id, l.warehouse, l.region
FROM fact_inventory_snapshots i
JOIN dim_product  p ON p.product_key  = i.product_key
JOIN dim_location l ON l.location_key = i.location_key;

-- Reporting period taken from the data, never hard-coded -------------------
DROP VIEW IF EXISTS v_reporting_period;
CREATE VIEW v_reporting_period AS
-- the order book defines the reporting calendar, so a shipment that lands in
-- the following January cannot invent a new reporting year
SELECT
    MAX(year)     AS current_year,
    MAX(year) - 1 AS prior_year,
    (SELECT MAX(snapshot_date) FROM fact_inventory_snapshots) AS latest_snapshot_date
FROM v_orders;

-- Tile: five headline KPI cards, each with its vs-PY delta ------------------
DROP VIEW IF EXISTS v_kpi_headline;
CREATE VIEW v_kpi_headline AS
WITH per AS (SELECT * FROM v_reporting_period),
svc AS (
    SELECT year,
           AVG(otif_flag)                                     AS otif_rate,
           1.0 * SUM(qty_shipped) / NULLIF(SUM(qty_ordered),0) AS fill_rate,
           COUNT(DISTINCT shipment_id)                        AS total_shipments,
           SUM(cogs_value)                                    AS cogs
    FROM v_shipments GROUP BY year
),
ord AS (SELECT year, COUNT(DISTINCT order_id) AS total_orders FROM v_orders GROUP BY year),
inv AS (
    SELECT year, AVG(daily_value) AS avg_inventory_value FROM (
        SELECT year, snapshot_date, SUM(inventory_value) AS daily_value
        FROM v_inventory GROUP BY year, snapshot_date
    ) GROUP BY year
)
SELECT
    'OTIF Delivery Rate' AS kpi, 'percent' AS fmt,
    (SELECT otif_rate FROM svc WHERE year=(SELECT current_year FROM per)) AS current_value,
    (SELECT otif_rate FROM svc WHERE year=(SELECT prior_year   FROM per)) AS prior_value
UNION ALL SELECT 'Total Orders', 'number',
    (SELECT total_orders FROM ord WHERE year=(SELECT current_year FROM per)),
    (SELECT total_orders FROM ord WHERE year=(SELECT prior_year   FROM per))
UNION ALL SELECT 'Total Shipments', 'number',
    (SELECT total_shipments FROM svc WHERE year=(SELECT current_year FROM per)),
    (SELECT total_shipments FROM svc WHERE year=(SELECT prior_year   FROM per))
UNION ALL SELECT 'Fill Rate', 'percent',
    (SELECT fill_rate FROM svc WHERE year=(SELECT current_year FROM per)),
    (SELECT fill_rate FROM svc WHERE year=(SELECT prior_year   FROM per))
UNION ALL SELECT 'Inventory Turnover', 'times',
    (SELECT s.cogs / NULLIF(i.avg_inventory_value,0) FROM svc s JOIN inv i ON i.year=s.year
      WHERE s.year=(SELECT current_year FROM per)),
    (SELECT s.cogs / NULLIF(i.avg_inventory_value,0) FROM svc s JOIN inv i ON i.year=s.year
      WHERE s.year=(SELECT prior_year FROM per));

-- Tile: OTIF delivery rate trend -------------------------------------------
DROP VIEW IF EXISTS v_otif_trend;
CREATE VIEW v_otif_trend AS
SELECT year, year_month, month_no,
       AVG(otif_flag)     AS otif_rate,
       AVG(on_time_flag)  AS on_time_rate,
       AVG(in_full_flag)  AS in_full_rate,
       COUNT(*)           AS shipments
FROM v_shipments
GROUP BY year, year_month, month_no
ORDER BY year_month;

-- Tile: on-time vs late donut ----------------------------------------------
DROP VIEW IF EXISTS v_on_time_vs_late;
CREATE VIEW v_on_time_vs_late AS
SELECT year,
       SUM(CASE WHEN on_time_flag = 1 THEN 1 ELSE 0 END) AS on_time_shipments,
       SUM(CASE WHEN on_time_flag = 0 THEN 1 ELSE 0 END) AS late_shipments,
       SUM(CASE WHEN is_delivered = 0 THEN 1 ELSE 0 END) AS in_transit_shipments,
       COUNT(*)                                          AS total_shipments
FROM v_shipments GROUP BY year;

-- Tile: inventory status split, latest snapshot only ------------------------
DROP VIEW IF EXISTS v_inventory_latest;
CREATE VIEW v_inventory_latest AS
SELECT * FROM v_inventory
WHERE snapshot_date = (SELECT latest_snapshot_date FROM v_reporting_period);

DROP VIEW IF EXISTS v_inventory_status;
CREATE VIEW v_inventory_status AS
SELECT stock_status,
       SUM(inventory_value) AS inventory_value,
       SUM(on_hand_qty)     AS units,
       COUNT(*)             AS sku_locations,
       1.0 * SUM(inventory_value) / (SELECT SUM(inventory_value) FROM v_inventory_latest) AS pct_of_value
FROM v_inventory_latest GROUP BY stock_status;

-- Tile: stockout risk alerts ------------------------------------------------
DROP VIEW IF EXISTS v_stockout_risk;
CREATE VIEW v_stockout_risk AS
SELECT product_id, product_name, category, warehouse, region,
       on_hand_qty, safety_stock, in_transit_qty,
       ROUND(avg_daily_demand, 1)              AS avg_daily_demand,
       CAST(ROUND(MIN(days_of_stock, 999)) AS INTEGER) AS days_of_stock,
       risk_level, below_safety_flag,
       CASE risk_level WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END AS risk_sort
FROM v_inventory_latest
WHERE avg_daily_demand > 0
ORDER BY risk_sort, days_of_stock;

-- Tile: inventory turnover trend (annualised, monthly) ----------------------
DROP VIEW IF EXISTS v_inventory_turnover_trend;
CREATE VIEW v_inventory_turnover_trend AS
WITH cogs AS (
    SELECT year, year_month, month_no, SUM(cogs_value) AS monthly_cogs
    FROM v_shipments GROUP BY year, year_month, month_no
),
val AS (
    SELECT year_month, AVG(daily_value) AS avg_inventory_value FROM (
        SELECT year_month, snapshot_date, SUM(inventory_value) AS daily_value
        FROM v_inventory GROUP BY year_month, snapshot_date
    ) GROUP BY year_month
)
SELECT c.year, c.year_month, c.month_no, c.monthly_cogs, v.avg_inventory_value,
       ROUND(12.0 * c.monthly_cogs / NULLIF(v.avg_inventory_value, 0), 2) AS turnover_annualised
FROM cogs c JOIN val v ON v.year_month = c.year_month
ORDER BY c.year_month;

-- Tile: vendor lead time + vendor scorecard ---------------------------------
DROP VIEW IF EXISTS v_vendor_performance;
CREATE VIEW v_vendor_performance AS
SELECT year, vendor_id, vendor_name, vendor_tier,
       ROUND(AVG(lead_time_days), 1)                        AS avg_lead_time_days,
       MAX(promised_lead_time_days)                         AS promised_lead_time_days,
       ROUND(AVG(lead_time_days) - MAX(promised_lead_time_days), 1) AS lead_time_variance,
       ROUND(AVG(otif_flag), 4)                             AS otif_rate,
       ROUND(1.0 * SUM(qty_shipped) / NULLIF(SUM(qty_ordered), 0), 4) AS fill_rate,
       COUNT(DISTINCT shipment_id)                          AS shipments,
       ROUND(SUM(freight_cost), 2)                          AS freight_cost
FROM v_shipments
WHERE is_delivered = 1
GROUP BY year, vendor_id, vendor_name, vendor_tier;

-- Tile: orders vs shipments over time ---------------------------------------
DROP VIEW IF EXISTS v_orders_vs_shipments;
CREATE VIEW v_orders_vs_shipments AS
SELECT ym AS year_month,
       MAX(orders)    AS orders,
       MAX(shipments) AS shipments
FROM (
    SELECT year_month AS ym, COUNT(DISTINCT order_id) AS orders, 0 AS shipments FROM v_orders GROUP BY year_month
    UNION ALL
    SELECT ship_year_month, 0, COUNT(DISTINCT shipment_id) FROM v_shipments GROUP BY ship_year_month
)
GROUP BY ym ORDER BY ym;

-- Extra: category and warehouse scorecards for drill-down -------------------
DROP VIEW IF EXISTS v_category_scorecard;
CREATE VIEW v_category_scorecard AS
SELECT year, category,
       COUNT(DISTINCT shipment_id) AS shipments,
       ROUND(AVG(otif_flag), 4)    AS otif_rate,
       ROUND(1.0 * SUM(qty_shipped) / NULLIF(SUM(qty_ordered), 0), 4) AS fill_rate,
       ROUND(SUM(cogs_value), 2)   AS cogs
FROM v_shipments GROUP BY year, category;

DROP VIEW IF EXISTS v_warehouse_scorecard;
CREATE VIEW v_warehouse_scorecard AS
SELECT s.year, s.warehouse, s.region,
       COUNT(DISTINCT s.shipment_id) AS shipments,
       ROUND(AVG(s.otif_flag), 4)    AS otif_rate,
       ROUND(AVG(s.lead_time_days), 1) AS avg_lead_time_days
FROM v_shipments s GROUP BY s.year, s.warehouse, s.region;
