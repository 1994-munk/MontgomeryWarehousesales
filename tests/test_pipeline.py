import tempfile
import unittest
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_pipeline import build_monthly, make_forecasts, make_month_key, read_source


class PipelineTests(unittest.TestCase):
    def test_parser_handles_commas_parentheses_and_missing_values(self):
        source = (
            '"YEAR","MONTH","SUPPLIER","ITEM CODE","ITEM DESCRIPTION","ITEM TYPE",'
            '"RETAIL SALES","RETAIL TRANSFERS","WAREHOUSE SALES"\n'
            '"2019","1","S","001","A","WINE","1,200.50","(2.00)","3"\n'
            '"2019","2","","002","B","","","4","5"\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.csv"
            path.write_text(source, encoding="utf-8")
            frame, quality = read_source(path)

        self.assertEqual(frame.loc[0, "retail_sales_usd"], 1200.5)
        self.assertEqual(frame.loc[0, "retail_transfers_units"], -2.0)
        self.assertEqual(frame.loc[1, "supplier_name"], "(Unknown supplier)")
        self.assertEqual(frame.loc[1, "item_type"], "(Unknown type)")
        self.assertEqual(quality["missing_retail_sales_rows"], 1)

    def test_missing_month_is_marked_not_filled_as_zero(self):
        frame = pd.DataFrame(
            {
                "year": [2019, 2019],
                "month": [1, 3],
                "item_code": ["1", "1"],
                "item_type": ["WINE", "WINE"],
                "retail_sales_usd": [10.0, 30.0],
                "retail_transfers_units": [1.0, 3.0],
                "warehouse_sales_units": [2.0, 4.0],
            }
        )
        _, coverage = build_monthly(frame)

        self.assertEqual(len(coverage), 12)
        self.assertFalse(coverage.loc[coverage["month"].eq(2), "is_observed"].item())
        self.assertEqual(coverage.loc[coverage["month"].eq(2), "source_rows"].item(), 0)

    def test_month_key_avoids_overflow_for_small_integer_years(self):
        keys = make_month_key(
            pd.Series([2026], dtype="int16"),
            pd.Series([6], dtype="int8"),
        )

        self.assertEqual(keys.item(), 202606)

    def test_forecast_starts_after_latest_month_and_uses_category_fallback(self):
        monthly = pd.DataFrame(
            [
                {"year": 2018, "month": 1, "item_type": "WINE", "retail_sales_usd": 10.0,
                 "retail_transfers_units": 2.0, "warehouse_sales_units": 4.0},
                {"year": 2018, "month": 11, "item_type": "WINE", "retail_sales_usd": 30.0,
                 "retail_transfers_units": 6.0, "warehouse_sales_units": 8.0},
                {"year": 2019, "month": 1, "item_type": "WINE", "retail_sales_usd": 20.0,
                 "retail_transfers_units": 4.0, "warehouse_sales_units": 6.0},
            ]
        )
        forecast, _ = make_forecasts(monthly, latest_year=2019, latest_month=11)

        self.assertEqual(forecast.iloc[0]["forecast_month"], "2019-12-01")
        self.assertEqual(forecast.iloc[0]["forecast_retail_sales_usd"], 20.0)
        self.assertEqual(len(forecast), 12)


if __name__ == "__main__":
    unittest.main()
