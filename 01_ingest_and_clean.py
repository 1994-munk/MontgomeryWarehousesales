"""Ingest and clean the Montgomery beverage monthly sales source."""

import argparse
from pathlib import Path

from scripts.build_pipeline import RAW_DEFAULT, ingest_and_clean


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=RAW_DEFAULT,
        help="Path to the source monthly sales CSV.",
    )
    args = parser.parse_args()
    cleaned, quality = ingest_and_clean(args.input)
    print(f"Cleaned {len(cleaned):,} source rows.")
    print(f"Missing retail-sales values: {quality['missing_retail_sales_rows']:,}")
    print(f"Cleaned output: data/processed/cleaned_sales.csv.gz")
    print(f"Quality report: data/processed/data_quality.json")


if __name__ == "__main__":
    main()