import pandas as pd
from app.config import settings


def detect(df: pd.DataFrame) -> pd.DataFrame:
    """Add is_anomaly and anomaly_reason columns. Returns a copy."""
    df = df.copy()
    df["is_anomaly"] = False
    df["anomaly_reason"] = None

    # Rule 1: statistical outlier — amount > 3× per-account median
    medians = df.groupby("account_id")["amount"].median()
    for account_id, median in medians.items():
        mask = (df["account_id"] == account_id) & (df["amount"] > 3 * median)
        reason = f"amount exceeds 3x account median ({median:.2f})"
        df.loc[mask, "anomaly_reason"] = df.loc[mask, "anomaly_reason"].apply(
            lambda r: f"{r}; {reason}" if r else reason
        )
        df.loc[mask, "is_anomaly"] = True

    # Rule 2: USD currency with a domestic-only merchant
    domestic = settings.DOMESTIC_BRANDS
    usd_domestic_mask = (df["currency"] == "USD") & df["merchant"].isin(domestic)
    reason2 = "USD currency used with domestic-only merchant"
    df.loc[usd_domestic_mask, "anomaly_reason"] = df.loc[usd_domestic_mask, "anomaly_reason"].apply(
        lambda r: f"{r}; {reason2}" if r else reason2
    )
    df.loc[usd_domestic_mask, "is_anomaly"] = True

    return df
