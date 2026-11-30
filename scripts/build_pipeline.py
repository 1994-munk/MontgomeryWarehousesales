from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib.animation import FuncAnimation, PillowWriter
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


ROOT = Path(__file__).resolve().parents[1]
RAW_DEFAULT = ROOT / "data" / "raw" / "montgomery retail sales.csv"
OUTPUT = ROOT / "data" / "processed"
DATABASE = OUTPUT / "beverage_supply_chain.sqlite"
FORECAST_MONTHS = 12
FIRST_FORECAST_YEAR = 2019

RAW_COLUMNS = {
    "YEAR": "year",
    "MONTH": "month",
    "SUPPLIER": "supplier_name",
    "ITEM CODE": "item_code",
    "ITEM DESCRIPTION": "item_description",
    "ITEM TYPE": "item_type",
    "RETAIL SALES": "retail_sales_usd",
    "RETAIL TRANSFERS": "retail_transfers_units",
    "WAREHOUSE SALES": "warehouse_sales_units",
}
MEASURES = [
    "retail_sales_usd",
    "retail_transfers_units",
    "warehouse_sales_units",
]
LABELS = {
    "retail_sales_usd": "Retail sales ($)",
    "retail_transfers_units": "Retail transfers (units)",
    "warehouse_sales_units": "Warehouse sales (units)",
}


def read_source(path: Path) -> tuple[pd.DataFrame, dict[str, int]]:
    if not path.is_file():
        raise FileNotFoundError(f"Source CSV not found: {path}")
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing_columns = sorted(set(RAW_COLUMNS) - set(raw.columns))
    if missing_columns:
        raise ValueError(f"Source CSV is missing required columns: {missing_columns}")

    frame = raw.rename(columns=RAW_COLUMNS).copy()
    frame["year"] = pd.to_numeric(frame["year"], errors="raise").astype("int16")
    frame["month"] = pd.to_numeric(frame["month"], errors="raise").astype("int8")
    if not frame["month"].between(1, 12).all():
        raise ValueError("Source contains months outside the range 1-12.")

    for column in ("supplier_name", "item_code", "item_description", "item_type"):
        frame[column] = frame[column].str.strip()
    frame["supplier_name"] = frame["supplier_name"].replace("", "(Unknown supplier)")
    frame["item_type"] = frame["item_type"].replace("", "(Unknown type)")
    frame["item_code"] = frame["item_code"].replace("", "(Unknown item code)")
    frame["item_description"] = frame["item_description"].replace(
        "", "(Unknown description)"
    )

    quality = {
        "source_rows": len(frame),
        "missing_supplier_rows": int(raw["SUPPLIER"].str.strip().eq("").sum()),
        "missing_item_type_rows": int(raw["ITEM TYPE"].str.strip().eq("").sum()),
        "missing_retail_sales_rows": 0,
        "missing_retail_transfers_rows": 0,
        "missing_warehouse_sales_rows": 0,
        "duplicate_source_rows": int(raw.duplicated().sum()),
    }
    for column in MEASURES:
        source_column = next(key for key, value in RAW_COLUMNS.items() if value == column)
        values = raw[source_column].str.strip().str.replace(",", "", regex=False)
        values = values.str.replace(r"^\((.*)\)$", r"-\1", regex=True)
        parsed = pd.to_numeric(values.replace("", pd.NA), errors="coerce")
        invalid = values.ne("") & parsed.isna()
        if invalid.any():
            examples = values[invalid].head(3).tolist()
            raise ValueError(f"Could not parse {source_column} values: {examples}")
        frame[column] = parsed.astype("float64")
        quality[f"missing_{column.removesuffix('_usd').removesuffix('_units')}_rows"] = (
            int(parsed.isna().sum())
        )
    return frame, quality


def ingest_and_clean(path: Path = RAW_DEFAULT) -> tuple[pd.DataFrame, dict[str, int]]:
    frame, quality = read_source(Path(path).resolve())
    OUTPUT.mkdir(parents=True, exist_ok=True)
    frame.to_csv(
        OUTPUT / "cleaned_sales.csv.gz",
        index=False,
        compression="gzip",
    )
    (OUTPUT / "data_quality.json").write_text(
        json.dumps(quality, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return frame, quality


def canonical_dimension(frame: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    keys = ["item_code", "supplier_name"]
    conflict_counts = frame.groupby(keys, dropna=False).agg(
        descriptions=("item_description", "nunique"),
        item_types=("item_type", "nunique"),
    )
    conflicting_products = int(
        ((conflict_counts["descriptions"] > 1) | (conflict_counts["item_types"] > 1)).sum()
    )
    products = (
        frame.groupby(keys, as_index=False, dropna=False)
        .agg(
            item_description=("item_description", lambda x: x.mode().sort_values().iloc[0]),
            item_type=("item_type", lambda x: x.mode().sort_values().iloc[0]),
        )
        .sort_values(keys)
        .reset_index(drop=True)
    )
    products.insert(0, "product_id", np.arange(1, len(products) + 1))
    return products, conflicting_products


def build_monthly(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    observed = (
        frame.groupby(["year", "month"], as_index=False)
        .agg(
            source_rows=("item_code", "size"),
            **{measure: (measure, "sum") for measure in MEASURES},
        )
        .sort_values(["year", "month"])
    )
    types = (
        frame.groupby(["year", "month", "item_type"], as_index=False, dropna=False)
        .agg(
            **{measure: (measure, "sum") for measure in MEASURES},
            source_rows=("item_code", "size"),
        )
    )
    observed_categories = (
        frame[["year", "month"]].drop_duplicates().assign(_join_key=1)
        .merge(
            frame[["item_type"]].drop_duplicates().assign(_join_key=1),
            on="_join_key",
        )
        .drop(columns="_join_key")
    )
    types = observed_categories.merge(
        types,
        on=["year", "month", "item_type"],
        how="left",
        validate="one_to_one",
    )
    types[MEASURES] = types[MEASURES].fillna(0)
    types["source_rows"] = types["source_rows"].fillna(0).astype("int64")
    all_months = pd.period_range(
        f"{frame['year'].min()}-01", f"{frame['year'].max()}-12", freq="M"
    )
    coverage = pd.DataFrame({"month_start": all_months.to_timestamp()})
    coverage["year"] = coverage["month_start"].dt.year
    coverage["month"] = coverage["month_start"].dt.month
    coverage = coverage.merge(observed, on=["year", "month"], how="left")
    coverage["source_rows"] = coverage["source_rows"].fillna(0).astype("int64")
    coverage["is_observed"] = coverage["source_rows"].gt(0)
    return types.sort_values(["year", "month", "item_type"]), coverage


def make_month_key(year: pd.Series, month: pd.Series) -> pd.Series:
    return year.astype("int64") * 100 + month.astype("int64")


def make_forecasts(
    monthly: pd.DataFrame, latest_year: int, latest_month: int
) -> tuple[pd.DataFrame, dict[str, dict[str, float | int | None]]]:
    records: list[dict[str, object]] = []
    evaluation: dict[str, dict[str, float | int | None]] = {}
    categories = sorted(monthly["item_type"].unique())

    test = monthly.loc[monthly["year"].eq(FIRST_FORECAST_YEAR)]
    train = monthly.loc[monthly["year"].lt(FIRST_FORECAST_YEAR)]
    for measure in MEASURES:
        errors: list[float] = []
        actuals: list[float] = []
        for item_type in categories:
            history = train.loc[train["item_type"].eq(item_type)]
            actual = test.loc[test["item_type"].eq(item_type)]
            if history.empty:
                continue
            category_mean = float(history[measure].mean())
            seasonal_mean = history.groupby("month")[measure].mean()
            for row in actual.itertuples(index=False):
                prediction = float(seasonal_mean.get(row.month, category_mean))
                errors.append(abs(float(getattr(row, measure)) - prediction))
                actuals.append(float(getattr(row, measure)))
        denom = float(sum(actuals))
        evaluation[measure] = {
            "holdout_year": FIRST_FORECAST_YEAR,
            "holdout_category_months": len(actuals),
            "weighted_mape_pct": round(sum(errors) / denom * 100, 2) if denom else None,
        }

    historical = monthly.loc[monthly["year"].le(latest_year)]
    history_by_category = {
        item_type: group for item_type, group in historical.groupby("item_type")
    }
    start = pd.Period(year=latest_year, month=latest_month, freq="M") + 1
    for item_type in categories:
        history = history_by_category[item_type]
        category_means = {m: float(history[m].mean()) for m in MEASURES}
        seasonal_means = history.groupby("month")[MEASURES].mean()
        for period in pd.period_range(start, periods=FORECAST_MONTHS, freq="M"):
            row: dict[str, object] = {
                "forecast_month": period.to_timestamp().strftime("%Y-%m-%d"),
                "year": period.year,
                "month": period.month,
                "item_type": item_type,
                "method": "Historical same-calendar-month average; category mean fallback",
            }
            for measure in MEASURES:
                row[f"forecast_{measure}"] = round(
                    float(seasonal_means.at[period.month, measure])
                    if period.month in seasonal_means.index
                    else category_means[measure],
                    2,
                )
            records.append(row)
    return pd.DataFrame(records), evaluation


def create_database(
    frame: pd.DataFrame, products: pd.DataFrame, coverage: pd.DataFrame
) -> None:
    schema = ROOT / "sql" / "schema.sql"
    if not schema.is_file():
        raise FileNotFoundError(f"SQL schema not found: {schema}")
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    if DATABASE.exists():
        DATABASE.unlink()
    with sqlite3.connect(DATABASE) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(schema.read_text(encoding="utf-8"))
        months = coverage.loc[coverage["is_observed"]].copy()
        months["month_key"] = make_month_key(months["year"], months["month"])
        months["month_name"] = months["month_start"].dt.strftime("%B")
        months["quarter"] = months["month_start"].dt.quarter
        months[["month_key", "month_start", "year", "month", "quarter", "month_name"]].to_sql(
            "dim_month", connection, if_exists="append", index=False
        )
        suppliers = (
            frame[["supplier_name"]]
            .drop_duplicates()
            .sort_values("supplier_name")
            .reset_index(drop=True)
        )
        suppliers.insert(0, "supplier_id", np.arange(1, len(suppliers) + 1))
        suppliers.to_sql("dim_supplier", connection, if_exists="append", index=False)
        products_db = products.merge(suppliers, on="supplier_name", validate="many_to_one")
        products_db[
            ["product_id", "item_code", "supplier_id", "item_description", "item_type"]
        ].to_sql("dim_product", connection, if_exists="append", index=False)

        product_keys = products[["product_id", "item_code", "supplier_name"]]
        fact = frame.merge(
            product_keys,
            on=["item_code", "supplier_name"],
            validate="many_to_one",
        )
        fact["month_key"] = make_month_key(fact["year"], fact["month"])
        fact[
            [
                "month_key",
                "product_id",
                "retail_sales_usd",
                "retail_transfers_units",
                "warehouse_sales_units",
            ]
        ].to_sql("fact_monthly_sales", connection, if_exists="append", index=False)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Database foreign-key check failed: {violations[:3]}")


def build_workbook(monthly: pd.DataFrame, forecast: pd.DataFrame, metrics: dict) -> None:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Executive Summary"
    summary.append(["Beverage Supply Chain & Demand Forecast"])
    summary.append(["Metric", "Value", "Definition"])
    for label, value, note in [
        ("Source rows", metrics["source"]["source_rows"], "Rows in the source monthly file"),
        ("Observed months", metrics["coverage"]["observed_months"], "Months with source records"),
        ("Missing months", metrics["coverage"]["missing_months"], "No source records; not imputed as zero"),
        ("Retail sales ($)", metrics["totals"]["retail_sales_usd"], "Retail sales dollars"),
        ("Retail transfers (units)", metrics["totals"]["retail_transfers_units"], "Recorded transfer quantity"),
        ("Warehouse sales (units)", metrics["totals"]["warehouse_sales_units"], "Recorded warehouse quantity"),
        ("Forecast horizon", FORECAST_MONTHS, "Months after the latest observed source month"),
    ]:
        summary.append([label, value, note])
    summary.append([])
    summary.append(["Forecast assumptions"])
    summary.append(
        ["Monthly seasonal-average baseline; no trend extrapolation. Holdout WMAPE uses 2019 and only pre-2019 training data."]
    )
    summary.append(
        ["Source months are incomplete; missing months are explicitly reported and are not treated as zero demand."]
    )

    actuals = workbook.create_sheet("Monthly Actuals")
    actuals.append(["Year", "Month", "Item type", *[LABELS[m] for m in MEASURES], "Source rows"])
    for row in monthly.itertuples(index=False):
        actuals.append(
            [
                row.year,
                row.month,
                row.item_type,
                *(None if pd.isna(getattr(row, m)) else float(getattr(row, m)) for m in MEASURES),
                row.source_rows,
            ]
        )

    predictions = workbook.create_sheet("12M Forecast")
    predictions.append(
        ["Forecast month", "Item type", *[LABELS[m] for m in MEASURES], "Method"]
    )
    for row in forecast.itertuples(index=False):
        predictions.append(
            [
                row.forecast_month,
                row.item_type,
                *(float(getattr(row, f"forecast_{m}")) for m in MEASURES),
                row.method,
            ]
        )

    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A3"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="17324D")
        for cell in sheet[2] if sheet == summary else []:
            cell.font = Font(bold=True, color="17324D")
        for column in sheet.columns:
            letter = get_column_letter(column[0].column)
            sheet.column_dimensions[letter].width = min(
                max(max(len(str(cell.value or "")) for cell in column) + 2, 12), 72
            )
        sheet.sheet_view.showGridLines = False

    chart = LineChart()
    chart.title = "Total monthly retail-sales forecast"
    chart.y_axis.title = "Retail sales ($)"
    chart.x_axis.title = "Forecast month"
    monthly_forecast = (
        forecast.groupby("forecast_month", as_index=False)["forecast_retail_sales_usd"]
        .sum()
        .sort_values("forecast_month")
    )
    predictions.cell(row=1, column=7, value="Forecast month")
    predictions.cell(row=1, column=8, value="Total retail sales forecast ($)")
    for index, row in enumerate(monthly_forecast.itertuples(index=False), start=2):
        predictions.cell(row=index, column=7, value=row.forecast_month)
        predictions.cell(row=index, column=8, value=float(row.forecast_retail_sales_usd))
    chart.add_data(
        Reference(predictions, min_col=8, max_col=8, min_row=1, max_row=len(monthly_forecast) + 1),
        titles_from_data=True,
    )
    chart.set_categories(Reference(predictions, min_col=7, min_row=2, max_row=len(monthly_forecast) + 1))
    chart.height = 8
    chart.width = 16
    predictions.add_chart(chart, "J2")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    workbook_path = ROOT / "excel_model" / "beverage_demand_model.xlsx"
    workbook_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(workbook_path)


def create_dashboard(monthly: pd.DataFrame, forecast: pd.DataFrame, metrics: dict) -> None:
    payload = {
        "metrics": metrics,
        "monthly": monthly.to_dict(orient="records"),
        "forecast": forecast.to_dict(orient="records"),
        "measureLabels": LABELS,
    }
    template = (ROOT / "dashboard" / "template.html").read_text(encoding="utf-8")
    html = template.replace("__DATA__", json.dumps(payload, allow_nan=False))
    (ROOT / "dashboard" / "index.html").write_text(html, encoding="utf-8")

    plt.rcParams.update(
        {
            "figure.facecolor": "#f5f7fa",
            "axes.facecolor": "#ffffff",
            "axes.edgecolor": "#d9e1ea",
            "axes.labelcolor": "#526174",
            "text.color": "#17324d",
            "xtick.color": "#526174",
            "ytick.color": "#526174",
            "font.family": "DejaVu Sans",
        }
    )
    fig = plt.figure(figsize=(15, 8.5))
    fig.suptitle(
        "BEVERAGE SUPPLY CHAIN | MONTHLY EXECUTIVE BRIEF",
        x=0.06,
        y=0.97,
        ha="left",
        fontsize=18,
        fontweight="bold",
    )
    fig.text(
        0.06,
        0.925,
        "Montgomery County beverage sales • observed months only • baseline forecast",
        color="#526174",
        fontsize=10,
    )
    grid = fig.add_gridspec(
        2,
        4,
        left=0.06,
        right=0.98,
        top=0.86,
        bottom=0.16,
        height_ratios=[0.7, 2.5],
        hspace=0.55,
        wspace=0.32,
    )
    cards = [
        ("RETAIL SALES", f"${metrics['totals']['retail_sales_usd']:,.0f}", "recorded dollars"),
        ("WAREHOUSE SALES", f"{metrics['totals']['warehouse_sales_units']:,.0f}", "recorded units"),
        ("OBSERVED MONTHS", f"{metrics['coverage']['observed_months']} / {metrics['coverage']['total_months']}", "gaps kept visible"),
        ("FORECAST WINDOW", f"{FORECAST_MONTHS} months", metrics["coverage"]["forecast_start"] + " onward"),
    ]
    for index, (title, value, subtitle) in enumerate(cards):
        ax = fig.add_subplot(grid[0, index])
        ax.set_axis_off()
        ax.add_patch(
            Rectangle(
                (0, 0),
                1,
                1,
                transform=ax.transAxes,
                facecolor="white",
                edgecolor="#e6ebf0",
                linewidth=1,
                clip_on=False,
            )
        )
        ax.text(0.08, 0.73, title, transform=ax.transAxes, fontsize=9, color="#526174", fontweight="bold")
        ax.text(0.08, 0.38, value, transform=ax.transAxes, fontsize=19, color="#17324d", fontweight="bold")
        ax.text(0.08, 0.15, subtitle, transform=ax.transAxes, fontsize=8, color="#526174")

    history_ax = fig.add_subplot(grid[1, :2])
    forecast_ax = fig.add_subplot(grid[1, 2:])
    observed_dates = pd.to_datetime(monthly[["year", "month"]].drop_duplicates().assign(day=1))
    complete_dates = pd.date_range(observed_dates.min(), observed_dates.max(), freq="MS")
    for item_type, group in monthly.groupby("item_type"):
        group = group.sort_values(["year", "month"])
        dates = pd.to_datetime(group[["year", "month"]].assign(day=1))
        series = pd.Series(group["retail_sales_usd"].to_numpy(), index=dates).reindex(complete_dates)
        history_ax.plot(complete_dates, series, marker="o", markersize=2, linewidth=1.2, label=item_type)
    history_ax.set_title("Recorded retail sales • $", loc="left", fontweight="bold")
    history_ax.set_ylabel("Retail sales ($)")
    history_ax.grid(axis="y", alpha=0.2)
    history_ax.tick_params(axis="x", rotation=25, labelsize=8)
    history_ax.legend(fontsize=7, ncol=2, frameon=True, framealpha=0.9, loc="upper right")

    for item_type, group in forecast.groupby("item_type"):
        group = group.sort_values(["year", "month"])
        forecast_ax.plot(
            pd.to_datetime(group["forecast_month"]),
            group["forecast_retail_sales_usd"],
            marker="o",
            markersize=3,
            linewidth=1.4,
            label=item_type,
        )
    forecast_ax.set_title("12-month seasonal baseline • $", loc="left", fontweight="bold")
    forecast_ax.set_ylabel("Forecast ($)")
    forecast_ax.grid(axis="y", alpha=0.2)
    forecast_ax.tick_params(axis="x", rotation=25, labelsize=8)
    forecast_ax.legend(fontsize=7, ncol=2, frameon=True, framealpha=0.9, loc="upper right")
    fig.text(
        0.07,
        0.035,
        "Retail sales are dollars; transfers and warehouse sales are units. Missing periods are not zero demand. Forecast is a historical monthly-average baseline, not a causal or trend model.",
        color="#526174",
        fontsize=7,
    )
    image = ROOT / "dashboard" / "screenshots" / "dashboard_overview.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(image, dpi=160, bbox_inches="tight")
    plt.close(fig)

    actual = monthly.groupby(["year", "month"], as_index=False)[
        "retail_sales_usd"
    ].sum()
    actual_dates = pd.to_datetime(
        actual[["year", "month"]].assign(day=1)
    )
    actual_series = pd.Series(actual["retail_sales_usd"].to_numpy(), index=actual_dates)
    complete_dates = pd.date_range(actual_dates.min(), actual_dates.max(), freq="MS")
    actual_series = actual_series.reindex(complete_dates)
    future = (
        forecast.groupby("forecast_month", as_index=False)["forecast_retail_sales_usd"]
        .sum()
        .sort_values("forecast_month")
    )
    future_dates = pd.to_datetime(future["forecast_month"])
    future_values = future["forecast_retail_sales_usd"].to_numpy()
    last_observed_date = actual_dates.max()
    last_observed_value = float(actual.loc[actual_dates.idxmax(), "retail_sales_usd"])
    gif_fig, gif_ax = plt.subplots(figsize=(10, 4.5))
    max_value = max(float(actual_series.max()), float(future_values.max())) * 1.18
    gif_ax.set_ylim(0, max_value)
    gif_ax.set_xlim(complete_dates.min(), future_dates.max())
    gif_ax.set_ylabel("Retail sales ($)")
    gif_ax.grid(axis="y", alpha=0.2)
    gif_ax.set_title("Recorded retail sales → 12-month seasonal baseline", loc="left", fontweight="bold")
    gif_ax.plot(
        actual_series.index,
        actual_series.values,
        color="#2864dc",
        linewidth=2,
        label="Recorded sales",
    )
    gif_ax.axvline(last_observed_date, color="#8a97a6", linewidth=1, linestyle=":")
    forecast_line, = gif_ax.plot(
        [],
        [],
        color="#e08b36",
        linewidth=2.2,
        linestyle="--",
        marker="o",
        markersize=4,
        label="Forecast baseline",
    )
    gif_ax.legend(frameon=False, loc="upper left")
    gif_fig.autofmt_xdate()

    def reveal_forecast(frame_index: int):
        count = max(0, frame_index)
        if count:
            forecast_line.set_data(
                np.concatenate([[last_observed_date], future_dates.iloc[:count].to_numpy()]),
                np.concatenate([[last_observed_value], future_values[:count]]),
            )
        else:
            forecast_line.set_data([], [])
        gif_ax.set_xlabel(
            f"Forecast horizon: {min(count, FORECAST_MONTHS)} of {FORECAST_MONTHS} months"
        )
        return (forecast_line,)

    animation = FuncAnimation(
        gif_fig,
        reveal_forecast,
        frames=range(2, FORECAST_MONTHS + 1),
        interval=550,
        blit=True,
        repeat=True,
    )
    animation.save(
        ROOT / "dashboard" / "screenshots" / "forecast_animation.gif",
        writer=PillowWriter(fps=2),
    )
    plt.close(gif_fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the beverage sales analytics pipeline.")
    parser.add_argument("--input", type=Path, default=RAW_DEFAULT, help="Path to the source monthly CSV.")
    args = parser.parse_args()
    frame, quality = ingest_and_clean(args.input)
    products, conflicting_products = canonical_dimension(frame)
    monthly, coverage = build_monthly(frame)
    latest = coverage.loc[coverage["is_observed"]].iloc[-1]
    forecast, backtest = make_forecasts(monthly, int(latest["year"]), int(latest["month"]))
    q4 = monthly.assign(quarter=((monthly["month"] - 1) // 3) + 1)
    insights: dict[str, object] = {}
    for category, group in q4.groupby("item_type"):
        observed_q4 = group.loc[group["quarter"].eq(4)]
        observed_other = group.loc[~group["quarter"].eq(4)]
        retail_q4 = float(observed_q4["retail_sales_usd"].mean()) if not observed_q4.empty else 0
        retail_other = float(observed_other["retail_sales_usd"].mean()) if not observed_other.empty else 0
        warehouse_q4 = float(observed_q4["warehouse_sales_units"].mean()) if not observed_q4.empty else 0
        warehouse_other = float(observed_other["warehouse_sales_units"].mean()) if not observed_other.empty else 0
        insights[category] = {
            "retail_q4_vs_non_q4_pct": round((retail_q4 / retail_other - 1) * 100, 1) if retail_other else None,
            "warehouse_q4_vs_non_q4_pct": round((warehouse_q4 / warehouse_other - 1) * 100, 1) if warehouse_other else None,
        }

    observed_coverage = coverage.loc[coverage["is_observed"]]
    first_observed = observed_coverage.iloc[0]
    total_retail = float(frame["retail_sales_usd"].sum())
    category_totals = monthly.groupby("item_type")["retail_sales_usd"].sum().sort_values(ascending=False)
    forecast_start = pd.Period(year=int(latest["year"]), month=int(latest["month"]), freq="M") + 1
    metrics = {
        "source": {
            **quality,
            "file_name": args.input.name,
            "date_start": f"{int(first_observed['year'])}-{int(first_observed['month']):02d}",
            "date_end": f"{int(latest['year'])}-{int(latest['month']):02d}",
            "distinct_suppliers": int(frame["supplier_name"].nunique()),
            "distinct_item_codes": int(frame["item_code"].nunique()),
            "product_label_conflict_pairs": conflicting_products,
        },
        "coverage": {
            "observed_months": int(coverage["is_observed"].sum()),
            "total_months": len(coverage),
            "missing_months": int((~coverage["is_observed"]).sum()),
            "missing_periods": coverage.loc[~coverage["is_observed"], "month_start"].dt.strftime("%Y-%m").tolist(),
            "forecast_start": forecast_start.strftime("%Y-%m"),
        },
        "totals": {
            measure: round(float(frame[measure].sum()), 2)
            for measure in MEASURES
        },
        "retail_sales_by_category": {
            category: round(float(value), 2) for category, value in category_totals.items()
        },
        "top_category_retail_share_pct": round(
            float(category_totals.iloc[0] / total_retail * 100), 1
        ) if total_retail else None,
        "seasonality": insights,
        "backtest": backtest,
        "forecast": {
            "months": FORECAST_MONTHS,
            "method": "Mean of observed same-calendar-month category totals; category mean fallback when no matching month exists.",
            "retail_sales_usd_next_12m": round(float(forecast["forecast_retail_sales_usd"].sum()), 2),
        },
    }

    OUTPUT.mkdir(parents=True, exist_ok=True)
    monthly.to_csv(OUTPUT / "monthly_category_actuals.csv", index=False)
    coverage.to_csv(OUTPUT / "monthly_coverage.csv", index=False)
    forecast.to_csv(OUTPUT / "category_forecast_12m.csv", index=False)
    (OUTPUT / "pipeline_metrics.json").write_text(
        json.dumps(metrics, indent=2, allow_nan=False), encoding="utf-8"
    )
    create_database(frame, products, coverage)
    build_workbook(monthly, forecast, metrics)
    create_dashboard(monthly, forecast, metrics)
    print(json.dumps(metrics, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
