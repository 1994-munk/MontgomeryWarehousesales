PRAGMA foreign_keys = ON;

CREATE TABLE dim_month (
    month_key INTEGER PRIMARY KEY,
    month_start TEXT NOT NULL UNIQUE,
    year INTEGER NOT NULL,
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    quarter INTEGER NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    month_name TEXT NOT NULL,
    UNIQUE (year, month)
);

CREATE TABLE dim_supplier (
    supplier_id INTEGER PRIMARY KEY,
    supplier_name TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_product (
    product_id INTEGER PRIMARY KEY,
    item_code TEXT NOT NULL,
    supplier_id INTEGER NOT NULL REFERENCES dim_supplier(supplier_id),
    item_description TEXT NOT NULL,
    item_type TEXT NOT NULL,
    UNIQUE (item_code, supplier_id)
);

CREATE TABLE fact_monthly_sales (
    month_key INTEGER NOT NULL REFERENCES dim_month(month_key),
    product_id INTEGER NOT NULL REFERENCES dim_product(product_id),
    retail_sales_usd REAL,
    retail_transfers_units REAL,
    warehouse_sales_units REAL,
    PRIMARY KEY (month_key, product_id)
);

CREATE INDEX ix_fact_product ON fact_monthly_sales(product_id);

CREATE VIEW v_monthly_category_sales AS
SELECT
    m.month_start,
    m.year,
    m.month,
    m.quarter,
    p.item_type,
    SUM(f.retail_sales_usd) AS retail_sales_usd,
    SUM(f.retail_transfers_units) AS retail_transfers_units,
    SUM(f.warehouse_sales_units) AS warehouse_sales_units,
    COUNT(*) AS product_month_rows
FROM fact_monthly_sales AS f
JOIN dim_month AS m ON m.month_key = f.month_key
JOIN dim_product AS p ON p.product_id = f.product_id
GROUP BY m.month_key, p.item_type;

CREATE VIEW v_category_annual_sales AS
SELECT
    m.year,
    p.item_type,
    SUM(f.retail_sales_usd) AS retail_sales_usd,
    SUM(f.retail_transfers_units) AS retail_transfers_units,
    SUM(f.warehouse_sales_units) AS warehouse_sales_units
FROM fact_monthly_sales AS f
JOIN dim_month AS m ON m.month_key = f.month_key
JOIN dim_product AS p ON p.product_id = f.product_id
GROUP BY m.year, p.item_type;
