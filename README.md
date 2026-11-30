# Beverage Supply Chain & Demand Forecasting

An end-to-end analytics project built from monthly beverage retail, transfer, and warehouse data. It ingests the source CSV, cleans and models records into a relational SQLite star schema, produces a transparent category-level 12-month forecast, and publishes an interactive dashboard and Excel model.

## Explore the dashboard

[Open the interactive dashboard](dashboard/index.html) · [Run the analysis notebook](montgomerysales.ipynb) · [Download the Excel model](excel_model/beverage_demand_model.xlsx)

Click the animated preview to open the dashboard:

[![Animated preview of the 12-month beverage demand forecast](dashboard/screenshots/forecast_animation.gif)](dashboard/index.html)

![Executive dashboard showing recorded retail sales by category, 12-month seasonal baseline, data coverage, and retail mix](dashboard/screenshots/dashboard_overview.png)

## Quantified takeaways

The figures below are calculated from the source records by `scripts/build_pipeline.py`. There are **28 observed months out of 120** between June 2017 and September 2026; Q4 comparisons use the five Q4 months that have source records and are not complete-year comparisons.

- **Liquor leads:** **$936,755** in recorded retail sales, or **38.5%** of the **$2.44M** total.
- **Liquor's observed Q4 pattern:** monthly retail dollars averaged **16.0% higher** than its non-Q4 observed months, while warehouse units averaged **33.3% lower**.
- **Wine also lifted:** Q4 observed-month retail dollars averaged **38.9% higher**, with warehouse units **15.8% higher** than non-Q4 observed months.
- **Baseline outlook:** **$1.08M** in retail sales forecast for Oct 2026–Sep 2027. The 2019 holdout baseline WMAPE was **8.2% for retail dollars** and **11.4% for warehouse units** across 99 category-months.

These are descriptive signals, not causal findings. **92 of 120 calendar months have no source records**; those periods are surfaced as gaps and never imputed as zero demand. The forecast/backtest should not be used as an inventory recommendation without validating complete, continuous source history.

## Repository layout

```text
data/
  raw/                     Source CSV
  processed/               Monthly actuals, coverage, forecasts, metrics, SQLite database
01_ingest_and_clean.py     Standalone source-ingestion and cleaning command
montgomerysales.ipynb      Executable end-to-end notebook with cleaning steps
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
