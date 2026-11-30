# Beverage Supply Chain & Demand Forecasting

An end-to-end analytics project built from monthly beverage retail, transfer, and warehouse data. It ingests the source CSV, cleans and models records into a relational SQLite star schema, produces a transparent category-level 12-month forecast, and publishes an interactive dashboard and Excel model.

## Explore the dashboard

[Open the interactive dashboard](dashboard/index.html) · [Run the analysis notebook](montgomerysales.ipynb) · [Download the Excel model](excel_model/beverage_demand_model.xlsx)

Click the animated preview to open the dashboard:

[![Animated preview of the 12-month beverage demand forecast](dashboard/screenshots/forecast_animation.gif)](dashboard/index.html)

![Executive dashboard showing recorded retail sales by category, 12-month seasonal baseline, data coverage, and retail mix](dashboard/screenshots/dashboard_overview.png)

## Quantified takeaways

The figures below are calculated from the source records by `scripts/build_pipeline.py`; Q4 comparisons are averages over observed months only. Source periods are incomplete, so they should not be read as a complete-year comparison.

- **Leading category:** see the category share and sales in `data/processed/pipeline_metrics.json`.
- **Observed Q4 retail pattern:** category-level Q4 versus non-Q4 monthly retail differences are recorded in the same metrics file. Retail sales are dollars; warehouse sales and transfers are units.
- **Coverage caveat:** the source includes long calendar gaps. Missing periods are surfaced in the dashboard and are never imputed as zero demand.
- **Forecast outlook:** the 12-month retail-sales baseline and 2019 holdout weighted-MAPE scores are included in the generated metrics. This is a seasonal-average benchmark, not an inventory recommendation.

## Repository layout

```text
data/
  raw/                     Source CSV
  processed/               Monthly actuals, coverage, forecasts, metrics, SQLite database
dashboard/
  index.html               Generated interactive dashboard
  screenshots/             README-ready dashboard image
excel_model/
  beverage_demand_model.xlsx
notebooks/
  forecasting_walkthrough.ipynb
scripts/
  build_pipeline.py
sql/
  schema.sql
tests/
  test_pipeline.py
```

## Run locally

Requires Python 3.10 or later. From the repository root:

```powershell
python -m pip install -r requirements.txt
python scripts/build_pipeline.py
python -m unittest discover -s tests -v
```

To use a different input file:

```powershell
python scripts/build_pipeline.py --input "C:\path\to\monthly-sales.csv"
```

The build produces:

- `data/processed/monthly_category_actuals.csv`, `monthly_coverage.csv`, and `category_forecast_12m.csv`
- `data/processed/cleaned_sales.csv.gz`, `data_quality.json`, `pipeline_metrics.json`, and `beverage_supply_chain.sqlite`
- `dashboard/index.html` and `dashboard/screenshots/dashboard_overview.png`
- `dashboard/screenshots/forecast_animation.gif`
- `excel_model/beverage_demand_model.xlsx`

## Data model and method

The SQLite star schema has `dim_month`, `dim_supplier`, `dim_product`, and `fact_monthly_sales`, with category-month and annual summary views in `sql/schema.sql`. Product codes are stored as text to preserve identifiers. Inconsistent labels for the same item/supplier pair are resolved to the most frequent label for the product dimension; the number of conflicting pairs is reported in the quality metrics.

Retail sales are dollars. Retail transfers and warehouse sales are reported as units and are kept as separate measures. Empty numeric values stay null in the fact table and are excluded from sums; empty supplier and item-type labels use explicit unknown dimension members.

The forecast uses the mean of historical observed category totals for the same calendar month; if that calendar month has no history, it falls back to the category's overall observed-month mean. A 2019 holdout backtest trains only on earlier years. Because the file has large gaps and only selected months in some years, this baseline is intended to demonstrate an auditable workflow—not to claim production forecast accuracy. Review coverage and backtest scores before operational use.
