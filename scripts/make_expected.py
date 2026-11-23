"""Hand-labelled ground truth for the sample filings.

The sample PDF/XBRL files are *authored* (synthetic but internally consistent), so
the expected values are transcribed from the authored source rather than produced
by the Reader. This is what makes the score meaningful: no model output is ever
used as its own ground truth.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "data" / "eval"

CANON = {
    # balance sheet
    "Cash and cash equivalents": "cash_and_cash_equivalents",
    "Accounts receivable, net": "accounts_receivable",
    "Inventories": "inventory",
    "Total current assets": "total_current_assets",
    "Property, plant and equipment, net": "property_plant_and_equipment_net",
    "Goodwill": "goodwill",
    "Total assets": "total_assets",
    "Accounts payable": "accounts_payable",
    "Accrued liabilities": "accrued_liabilities",
    "Total current liabilities": "total_current_liabilities",
    "Long-term debt": "long_term_debt",
    "Total liabilities": "total_liabilities",
    "Common stock": "common_stock",
    "Additional paid-in capital": "additional_paid_in_capital",
    "Retained earnings": "retained_earnings",
    "Total stockholders' equity": "total_equity",
    "Total liabilities and stockholders' equity": "total_liabilities_and_equity",
    # income statement
    "Net revenues": "revenue",
    "Cost of revenues": "cost_of_revenue",
    "Gross profit": "gross_profit",
    "Research and development": "research_and_development_expense",
    "Selling, general and administrative": "selling_general_and_administrative_expense",
    "Total operating expenses": "operating_expenses",
    "Operating income": "operating_income",
    "Interest expense": "interest_expense",
    "Other income, net": "other_income_expense_net",
    "Income before income taxes": "income_before_tax",
    "Income tax expense": "income_tax_expense",
    "Net income": "net_income",
    "Basic earnings per share": "earnings_per_share_basic",
    "Diluted earnings per share": "earnings_per_share_diluted",
    # cash flow
    "Depreciation and amortization": "depreciation_and_amortization",
    "Stock-based compensation": "stock_based_compensation",
    "Changes in operating assets and liabilities": "changes_in_working_capital",
    "Net cash provided by operating activities": "net_cash_from_operating_activities",
    "Purchases of property and equipment": "capital_expenditures",
    "Net cash used in investing activities": "net_cash_from_investing_activities",
    "Dividends paid": "dividends_paid",
    "Repurchases of common stock": "share_repurchases",
    "Repayments of long-term debt": "long_term_debt_repaid",
    "Net cash used in financing activities": "net_cash_from_financing_activities",
    "Effect of exchange rate changes on cash": "effect_of_exchange_rate_on_cash",
    "Net increase in cash and cash equivalents": "net_change_in_cash",
    "Cash and cash equivalents at beginning of period": "cash_beginning_of_period",
    "Cash and cash equivalents at end of period": "cash_end_of_period",
}

PER_SHARE = {"Basic earnings per share", "Diluted earnings per share"}


def _amount(text: str) -> str | None:
    text = text.strip()
    if text in {"-", "\u2014", ""}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    cleaned = text.strip("()").replace(",", "")
    return f"-{cleaned}" if negative else cleaned


def _rows(values: list[tuple[str, str, str]], columns):
    out = []
    for label, a, b in values:
        for idx, raw in enumerate((a, b)):
            column = columns[idx]
            canonical = CANON[label]
            if column["statement"] == "cash_flow_statement" and label == "Net income":
                canonical = "cash_flow_net_income"
            amount = _amount(raw)
            scale = 1 if label in PER_SHARE else 1_000_000
            out.append(
                {
                    "statement": column["statement"],
                    "canonical_name": canonical,
                    "original_name": label,
                    "period_type": column["period_type"],
                    "period_end": column["period_end"],
                    "value": (str(Decimal(amount) * scale) if amount is not None else None),
                    "currency": "USD",
                    "unit": "per_share" if label in PER_SHARE else "currency",
                    "page": column["page"],
                    "scale": scale,
                }
            )
    return out


def build_pdf_case() -> dict:
    from make_fixtures import BS, CF, IS

    cols_bs = [
        {"statement": "balance_sheet", "period_type": "instant", "period_end": "2025-12-31", "page": 2},
        {"statement": "balance_sheet", "period_type": "instant", "period_end": "2024-12-31", "page": 2},
    ]
    cols_is = [
        {"statement": "income_statement", "period_type": "duration", "period_end": "2025-12-31", "page": 3},
        {"statement": "income_statement", "period_type": "duration", "period_end": "2024-12-31", "page": 3},
    ]
    cols_cf = [
        {"statement": "cash_flow_statement", "period_type": "duration", "period_end": "2025-12-31", "page": 4},
        {"statement": "cash_flow_statement", "period_type": "duration", "period_end": "2024-12-31", "page": 4},
    ]
    facts = _rows(BS, cols_bs) + _rows(IS, cols_is) + _rows(CF, cols_cf)
    return {
        "case_id": "acme_10k_2025_pdf",
        "file": "data/samples/acme_10k_2025.pdf",
        "format": "pdf",
        "statements": ["balance_sheet", "income_statement", "cash_flow_statement"],
        "facts": facts,
        "review_expected": [],
        "notes": "Synthetic 10-K-like PDF; text layer, three statements, two periods each.",
    }


def build_xbrl_case() -> dict:
    instant_2025 = {"statement": "balance_sheet", "period_type": "instant", "period_end": "2025-12-31", "page": None}
    instant_2024 = {"statement": "balance_sheet", "period_type": "instant", "period_end": "2024-12-31", "page": None}
    duration_2025 = {"statement": "income_statement", "period_type": "duration", "period_end": "2025-12-31", "page": None}
    cf_2025 = {"statement": "cash_flow_statement", "period_type": "duration", "period_end": "2025-12-31", "page": None}
    cf_2025_instant = {"statement": "cash_flow_statement", "period_type": "instant", "period_end": "2025-12-31", "page": None}

    def f(col, canonical, original, value, unit="currency"):
        return {
            "statement": col["statement"],
            "canonical_name": canonical,
            "original_name": original,
            "period_type": col["period_type"],
            "period_end": col["period_end"],
            "value": value,
            "currency": ("USD" if unit == "currency" else None),
            "unit": unit,
            "page": None,
            "scale": 1,
        }

    facts = [
        f(instant_2025, "total_assets", "Assets", "110000000000"),
        f(instant_2024, "total_assets", "Assets", "100000000000"),
        f(instant_2025, "total_current_assets", "AssetsCurrent", "55000000000"),
        f(instant_2025, "cash_and_cash_equivalents", "CashAndCashEquivalentsAtCarryingValue", "25000000000"),
        f(instant_2025, "goodwill", "Goodwill", "15000000000"),
        f(instant_2025, "total_liabilities", "Liabilities", "45000000000"),
        f(instant_2025, "total_current_liabilities", "LiabilitiesCurrent", "15000000000"),
        f(instant_2025, "total_liabilities_and_equity", "LiabilitiesAndStockholdersEquity", "110000000000"),
        f(instant_2025, "retained_earnings", "RetainedEarningsAccumulatedDeficit", "35000000000"),
        f(instant_2025, "total_equity", "StockholdersEquity", "65000000000"),
        f(duration_2025, "revenue", "RevenueFromContractWithCustomerExcludingAssessedTax", "120000000000"),
        f(duration_2025, "cost_of_revenue", "CostOfRevenue", "72000000000"),
        f(duration_2025, "operating_income", "OperatingIncomeLoss", "30000000000"),
        f(duration_2025, "net_income", "NetIncomeLoss", "23500000000"),
        f(duration_2025, "income_tax_expense", "IncomeTaxExpenseBenefit", "6000000000"),
        f(duration_2025, "earnings_per_share_basic", "EarningsPerShareBasic", "2.35", unit="per_share"),
        f(duration_2025, "earnings_per_share_diluted", "EarningsPerShareDiluted", "2.30", unit="per_share"),
        f(duration_2025, "weighted_average_shares_basic", "WeightedAverageNumberOfSharesOutstandingBasic", "10000000000", unit="shares"),
        f(cf_2025, "net_cash_from_operating_activities", "NetCashProvidedByUsedInOperatingActivities", "28000000000"),
        f(cf_2025, "net_cash_from_investing_activities", "NetCashProvidedByUsedInInvestingActivities", "-6000000000"),
        f(cf_2025, "net_cash_from_financing_activities", "NetCashProvidedByUsedInFinancingActivities", "-17000000000"),
        f(cf_2025, "net_change_in_cash", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect", "5000000000"),
        f(cf_2025_instant, "cash_end_of_period", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "25000000000"),
    ]
    return {
        "case_id": "acme_2025_xbrl",
        "file": "data/samples/acme_2025.xbrl",
        "format": "xbrl",
        "statements": ["balance_sheet", "income_statement", "cash_flow_statement"],
        "facts": facts,
        "review_expected": [],
        "notes": "Synthetic US-GAAP instance document with two contexts and three unit types.",
    }


def write_case(case: dict) -> None:
    out_dir = EVAL / case["case_id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "expected.json").write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out_dir / 'expected.json'} ({len(case['facts'])} facts)")


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).parent))
    write_case(build_pdf_case())
    write_case(build_xbrl_case())
