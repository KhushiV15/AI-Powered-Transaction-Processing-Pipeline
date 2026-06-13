import pandas as pd
import pytest

from app.pipeline.anomaly import detect


def make_df(rows):
    columns = ["txn_id", "merchant", "amount", "currency", "account_id", "is_anomaly", "anomaly_reason"]
    return pd.DataFrame(rows, columns=columns)


def base_row(**kwargs):
    defaults = {
        "txn_id": "TXN001", "merchant": "Amazon", "amount": 1000.0,
        "currency": "INR", "account_id": "ACC001",
        "is_anomaly": False, "anomaly_reason": None,
    }
    defaults.update(kwargs)
    return defaults


class TestStatisticalOutlier:
    def test_3x_median_flagged(self):
        # Median of [1000, 1000, 1000, 1000] = 1000; 3500 > 3×1000
        rows = [
            base_row(txn_id="T1", amount=1000.0),
            base_row(txn_id="T2", amount=1000.0),
            base_row(txn_id="T3", amount=1000.0),
            base_row(txn_id="T4", amount=3500.0),
        ]
        df = detect(make_df(rows))
        assert df.loc[df["txn_id"] == "T4", "is_anomaly"].values[0] is True
        assert "3x" in df.loc[df["txn_id"] == "T4", "anomaly_reason"].values[0]

    def test_normal_rows_not_flagged(self):
        rows = [base_row(txn_id=f"T{i}", amount=1000.0) for i in range(4)]
        df = detect(make_df(rows))
        assert not df["is_anomaly"].any()

    def test_3x_boundary_not_flagged(self):
        # Exactly 3× median is NOT > 3×, so should NOT be flagged
        rows = [
            base_row(txn_id="T1", amount=1000.0),
            base_row(txn_id="T2", amount=1000.0),
            base_row(txn_id="T3", amount=3000.0),  # exactly 3x median of 1000
        ]
        df = detect(make_df(rows))
        assert not df.loc[df["txn_id"] == "T3", "is_anomaly"].values[0]

    def test_per_account_isolation(self):
        # ACC001 median=1000, ACC002 median=10000 — 3500 is outlier only for ACC001
        rows = [
            base_row(txn_id="T1", account_id="ACC001", amount=1000.0),
            base_row(txn_id="T2", account_id="ACC001", amount=1000.0),
            base_row(txn_id="T3", account_id="ACC001", amount=3500.0),
            base_row(txn_id="T4", account_id="ACC002", amount=10000.0),
            base_row(txn_id="T5", account_id="ACC002", amount=10000.0),
            base_row(txn_id="T6", account_id="ACC002", amount=3500.0),
        ]
        df = detect(make_df(rows))
        assert df.loc[df["txn_id"] == "T3", "is_anomaly"].values[0] is True
        assert not df.loc[df["txn_id"] == "T6", "is_anomaly"].values[0]


class TestUSDDomesticBrand:
    def test_usd_swiggy_flagged(self):
        rows = [base_row(txn_id="T1", merchant="Swiggy", currency="USD")]
        df = detect(make_df(rows))
        assert df.loc[0, "is_anomaly"] is True
        assert "domestic" in df.loc[0, "anomaly_reason"]

    def test_usd_amazon_not_flagged(self):
        # Amazon is not in the domestic brand set
        rows = [base_row(txn_id="T1", merchant="Amazon", currency="USD")]
        df = detect(make_df(rows))
        assert not df.loc[0, "is_anomaly"]

    def test_inr_domestic_brand_not_flagged(self):
        rows = [base_row(txn_id="T1", merchant="Swiggy", currency="INR")]
        df = detect(make_df(rows))
        assert not df.loc[0, "is_anomaly"]

    def test_domestic_brands_flagged(self):
        domestic = ["Swiggy", "Zomato", "Ola", "IRCTC", "Flipkart", "Jio Recharge", "HDFC ATM", "BookMyShow"]
        rows = [base_row(txn_id=f"T{i}", merchant=m, currency="USD") for i, m in enumerate(domestic)]
        df = detect(make_df(rows))
        assert df["is_anomaly"].all()


class TestCombinedReasons:
    def test_both_rules_fire_combined_reason(self):
        # Swiggy with USD + outlier amount
        rows = [
            base_row(txn_id="T1", merchant="Swiggy", currency="USD", amount=1000.0),
            base_row(txn_id="T2", merchant="Swiggy", currency="USD", amount=1000.0),
            base_row(txn_id="T3", merchant="Swiggy", currency="USD", amount=1000.0),
            base_row(txn_id="T4", merchant="Swiggy", currency="USD", amount=50000.0),
        ]
        df = detect(make_df(rows))
        reason = df.loc[df["txn_id"] == "T4", "anomaly_reason"].values[0]
        assert "3x" in reason
        assert "domestic" in reason
