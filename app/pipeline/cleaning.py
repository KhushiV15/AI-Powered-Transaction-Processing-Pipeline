import re
from datetime import date
from typing import Tuple

import pandas as pd

_DATE_FORMATS = ["%d-%m-%Y", "%Y/%m/%d", "%Y-%m-%d"]


def _parse_date(raw: str) -> date | None:
    if not raw or pd.isna(raw):
        return None
    raw = str(raw).strip()
    for fmt in _DATE_FORMATS:
        try:
            return pd.to_datetime(raw, format=fmt).date()
        except (ValueError, TypeError):
            continue
    return None


def _clean_amount(raw) -> float | None:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    cleaned = re.sub(r"[^\d.]", "", str(raw).strip())
    try:
        return float(cleaned)
    except ValueError:
        return None


def clean(df: pd.DataFrame) -> Tuple[pd.DataFrame, int]:
    """Return (cleaned_df, raw_row_count). Mutates a copy."""
    raw_count = len(df)

    df = df.copy()

    # Normalise dates
    df["date"] = df["date"].apply(_parse_date)

    # Strip currency symbols and cast amounts
    df["amount"] = df["amount"].apply(_clean_amount)
    df = df.dropna(subset=["amount"])

    # Uppercase currency and status
    df["currency"] = df["currency"].apply(
        lambda x: str(x).strip().upper() if pd.notna(x) else x
    )
    df["status"] = df["status"].apply(
        lambda x: str(x).strip().upper() if pd.notna(x) else x
    )

    # Fill missing category
    df["category"] = df["category"].apply(
        lambda x: "Uncategorised" if (pd.isna(x) or str(x).strip() == "") else str(x).strip()
    )

    # Normalise txn_id (blank → None)
    df["txn_id"] = df["txn_id"].apply(
        lambda x: None if (pd.isna(x) or str(x).strip() == "") else str(x).strip()
    )

    # Normalise notes
    df["notes"] = df["notes"].apply(
        lambda x: None if (pd.isna(x) or str(x).strip() == "") else str(x).strip()
    )

    # Drop exact duplicate rows (all columns identical)
    df = df.drop_duplicates()

    # Reset index for downstream processing
    df = df.reset_index(drop=True)

    return df, raw_count
