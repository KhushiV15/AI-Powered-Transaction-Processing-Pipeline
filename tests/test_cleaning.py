import pandas as pd
import pytest
from datetime import date

from app.pipeline.cleaning import clean


def make_df(rows):
    columns = ["txn_id", "date", "merchant", "amount", "currency", "status", "category", "account_id", "notes"]
    return pd.DataFrame(rows, columns=columns)


def base_row(**kwargs):
    defaults = {
        "txn_id": "TXN001", "date": "04-09-2024", "merchant": "Amazon",
        "amount": "1000", "currency": "INR", "status": "SUCCESS",
        "category": "Shopping", "account_id": "ACC001", "notes": "",
    }
    defaults.update(kwargs)
    return defaults


class TestDateNormalisation:
    def test_dd_mm_yyyy(self):
        df, _ = clean(make_df([base_row(date="04-09-2024")]))
        assert df.iloc[0]["date"] == date(2024, 9, 4)

    def test_yyyy_slash_mm_slash_dd(self):
        df, _ = clean(make_df([base_row(date="2024/09/04")]))
        assert df.iloc[0]["date"] == date(2024, 9, 4)

    def test_yyyy_dash_mm_dash_dd(self):
        df, _ = clean(make_df([base_row(date="2024-09-04")]))
        assert df.iloc[0]["date"] == date(2024, 9, 4)

    def test_unparseable_date_becomes_none(self):
        df, _ = clean(make_df([base_row(date="not-a-date")]))
        assert df.iloc[0]["date"] is None


class TestAmountCleaning:
    def test_dollar_prefix_stripped(self):
        df, _ = clean(make_df([base_row(amount="$1234.56")]))
        assert float(df.iloc[0]["amount"]) == pytest.approx(1234.56)

    def test_plain_amount_preserved(self):
        df, _ = clean(make_df([base_row(amount="999.99")]))
        assert float(df.iloc[0]["amount"]) == pytest.approx(999.99)

    def test_amount_with_commas(self):
        df, _ = clean(make_df([base_row(amount="1,234.56")]))
        assert float(df.iloc[0]["amount"]) == pytest.approx(1234.56)


class TestCurrencyAndStatus:
    def test_lowercase_inr_uppercased(self):
        df, _ = clean(make_df([base_row(currency="inr")]))
        assert df.iloc[0]["currency"] == "INR"

    def test_lowercase_status_uppercased(self):
        df, _ = clean(make_df([base_row(status="success")]))
        assert df.iloc[0]["status"] == "SUCCESS"

    def test_mixed_case_status(self):
        df, _ = clean(make_df([base_row(status="Failed")]))
        assert df.iloc[0]["status"] == "FAILED"


class TestCategoryFilling:
    def test_blank_category_filled(self):
        df, _ = clean(make_df([base_row(category="")]))
        assert df.iloc[0]["category"] == "Uncategorised"

    def test_nan_category_filled(self):
        df, _ = clean(make_df([base_row(category=float("nan"))]))
        assert df.iloc[0]["category"] == "Uncategorised"

    def test_existing_category_preserved(self):
        df, _ = clean(make_df([base_row(category="Food")]))
        assert df.iloc[0]["category"] == "Food"


class TestDeduplication:
    def test_exact_duplicates_removed(self):
        row = base_row()
        df_in = make_df([row, row, row])
        df_out, raw = clean(df_in)
        assert raw == 3
        assert len(df_out) == 1

    def test_non_duplicate_rows_kept(self):
        rows = [base_row(txn_id="TXN001"), base_row(txn_id="TXN002")]
        df_out, raw = clean(make_df(rows))
        assert raw == 2
        assert len(df_out) == 2

    def test_raw_count_returned(self):
        rows = [base_row(), base_row()]
        _, raw = clean(make_df(rows))
        assert raw == 2


class TestTxnId:
    def test_blank_txn_id_becomes_none(self):
        df, _ = clean(make_df([base_row(txn_id="")]))
        assert df.iloc[0]["txn_id"] is None

    def test_valid_txn_id_preserved(self):
        df, _ = clean(make_df([base_row(txn_id="TXN123")]))
        assert df.iloc[0]["txn_id"] == "TXN123"
