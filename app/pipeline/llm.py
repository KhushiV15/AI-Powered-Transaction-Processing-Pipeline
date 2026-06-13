import json
import logging
import time
from typing import Any, Dict, List, Optional

import pandas as pd
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.config import settings

logger = logging.getLogger(__name__)

VALID_CATEGORIES = {
    "Food", "Shopping", "Travel", "Transport",
    "Utilities", "Cash Withdrawal", "Entertainment", "Other",
}

# Merchant → category heuristic for the fallback classifier
_MERCHANT_FALLBACK: Dict[str, str] = {
    "swiggy": "Food", "zomato": "Food",
    "amazon": "Shopping", "flipkart": "Shopping",
    "makemytrip": "Travel", "irctc": "Travel",
    "ola": "Transport",
    "jio recharge": "Utilities",
    "hdfc atm": "Cash Withdrawal",
    "bookmyshow": "Entertainment",
}


def _fallback_category(merchant: str) -> str:
    return _MERCHANT_FALLBACK.get(merchant.lower(), "Other")


def _get_model():
    import google.generativeai as genai
    genai.configure(api_key=settings.GEMINI_API_KEY)
    return genai.GenerativeModel("gemini-1.5-flash")


@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
def _call_gemini(prompt: str) -> str:
    model = _get_model()
    response = model.generate_content(prompt)
    return response.text


def classify_uncategorised(df: pd.DataFrame) -> pd.DataFrame:
    """
    For rows with category='Uncategorised', call the LLM to assign a category.
    Updates df in-place (on a copy) and returns it.
    Sets llm_category and llm_failed.
    """
    df = df.copy()
    df["llm_category"] = None
    df["llm_raw_response"] = None
    df["llm_failed"] = False

    uncategorised_idx = df.index[df["category"] == "Uncategorised"].tolist()
    if not uncategorised_idx:
        return df

    if not settings.GEMINI_API_KEY:
        logger.warning("GEMINI_API_KEY not set; using fallback classifier")
        for idx in uncategorised_idx:
            df.at[idx, "llm_category"] = _fallback_category(df.at[idx, "merchant"])
            df.at[idx, "llm_failed"] = True
        return df

    batch_size = settings.LLM_BATCH_SIZE
    for batch_start in range(0, len(uncategorised_idx), batch_size):
        batch_idx = uncategorised_idx[batch_start: batch_start + batch_size]
        rows_info = [
            {"index": i, "merchant": df.at[i, "merchant"], "amount": float(df.at[i, "amount"])}
            for i in batch_idx
        ]
        prompt = (
            "You are a financial transaction classifier.\n"
            "Classify each transaction into EXACTLY ONE of these categories: "
            "Food, Shopping, Travel, Transport, Utilities, Cash Withdrawal, Entertainment, Other.\n\n"
            "Return ONLY a valid JSON array in this exact format, no markdown, no extra text:\n"
            '[{"index": <original_index>, "category": "<category>"}]\n\n'
            f"Transactions:\n{json.dumps(rows_info, indent=2)}"
        )
        try:
            raw = _call_gemini(prompt)
            df = _apply_classification(df, batch_idx, raw)
        except Exception as exc:
            logger.error("LLM classification failed after retries: %s", exc)
            for idx in batch_idx:
                df.at[idx, "llm_category"] = _fallback_category(df.at[idx, "merchant"])
                df.at[idx, "llm_failed"] = True

    return df


def _apply_classification(df: pd.DataFrame, batch_idx: List[int], raw: str) -> pd.DataFrame:
    # Strip markdown code fences if present
    text = raw.strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:])
        text = text.rstrip("`").strip()

    try:
        results: List[Dict] = json.loads(text)
        result_map = {item["index"]: item["category"] for item in results}
    except (json.JSONDecodeError, KeyError) as exc:
        logger.error("Failed to parse LLM classification response: %s", exc)
        for idx in batch_idx:
            df.at[idx, "llm_category"] = _fallback_category(df.at[idx, "merchant"])
            df.at[idx, "llm_raw_response"] = raw
            df.at[idx, "llm_failed"] = True
        return df

    for idx in batch_idx:
        category = result_map.get(idx)
        if category not in VALID_CATEGORIES:
            category = _fallback_category(df.at[idx, "merchant"])
            df.at[idx, "llm_failed"] = True
        df.at[idx, "llm_category"] = category
        df.at[idx, "llm_raw_response"] = raw

    return df


def generate_narrative(df: pd.DataFrame, anomaly_count: int) -> Dict[str, Any]:
    """
    Generate a structured JSON narrative summary via a single LLM call.
    Returns a dict with keys: spend_by_currency, top_3_merchants,
    anomaly_count, narrative, risk_level.
    Falls back to a computed template if LLM is unavailable.
    """
    spend_by_currency = (
        df.groupby("currency")["amount"].sum().apply(float).to_dict()
    )
    merchant_totals = (
        df.groupby("merchant")["amount"].sum()
        .sort_values(ascending=False)
        .head(10)
        .apply(float)
        .to_dict()
    )
    top_merchants_list = [
        {"merchant": m, "total": v} for m, v in merchant_totals.items()
    ]

    fallback = {
        "spend_by_currency": spend_by_currency,
        "top_3_merchants": top_merchants_list[:3],
        "anomaly_count": anomaly_count,
        "narrative": (
            f"The account processed transactions across {len(spend_by_currency)} currency(ies). "
            f"{anomaly_count} anomalies were detected. "
            "Top spending merchant is "
            f"{top_merchants_list[0]['merchant'] if top_merchants_list else 'unknown'}."
        ),
        "risk_level": "high" if anomaly_count > 5 else ("medium" if anomaly_count > 1 else "low"),
        "llm_failed": True,
    }

    if not settings.GEMINI_API_KEY:
        logger.warning("GEMINI_API_KEY not set; using fallback narrative")
        return fallback

    category_breakdown = (
        df.groupby("category")["amount"].sum().apply(float).to_dict()
    )
    stats = {
        "spend_by_currency": spend_by_currency,
        "top_merchants": top_merchants_list[:10],
        "category_breakdown": category_breakdown,
        "anomaly_count": anomaly_count,
        "total_transactions": len(df),
    }
    prompt = (
        "You are a financial analyst. Given the following transaction statistics, "
        "produce a structured JSON summary.\n\n"
        "Return ONLY valid JSON (no markdown), with these exact keys:\n"
        "  spend_by_currency: object mapping currency code to total amount\n"
        "  top_3_merchants: array of top 3 {merchant, total} objects\n"
        "  anomaly_count: integer\n"
        "  narrative: 2-3 sentence spending narrative\n"
        '  risk_level: "low", "medium", or "high"\n\n'
        f"Statistics:\n{json.dumps(stats, indent=2)}"
    )
    try:
        raw = _call_gemini(prompt)
        text = raw.strip()
        if text.startswith("```"):
            text = "\n".join(text.split("\n")[1:])
            text = text.rstrip("`").strip()
        result = json.loads(text)
        result["llm_failed"] = False
        return result
    except Exception as exc:
        logger.error("LLM narrative generation failed after retries: %s", exc)
        return fallback
