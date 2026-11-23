"""Generate synthetic-but-internally-consistent sample filings for tests/demos.

These are NOT real companies. Every number below is invented, and the three
statements articulate (assets = liabilities + equity, cash roll-forward ties).

Run:  python scripts/make_fixtures.py
"""

from __future__ import annotations

from pathlib import Path

import fitz  # PyMuPDF

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "samples"

COMPANY = "ACME INDUSTRIES, INC."
TICKER = "ACME"

BS = [
    ("Cash and cash equivalents", "25,000", "20,000"),
    ("Accounts receivable, net", "18,000", "16,000"),
    ("Inventories", "12,000", "11,000"),
    ("Total current assets", "55,000", "47,000"),
    ("Property, plant and equipment, net", "40,000", "38,000"),
    ("Goodwill", "15,000", "15,000"),
    ("Total assets", "110,000", "100,000"),
    ("Accounts payable", "9,000", "8,000"),
    ("Accrued liabilities", "6,000", "5,000"),
    ("Total current liabilities", "15,000", "13,000"),
    ("Long-term debt", "30,000", "32,000"),
    ("Total liabilities", "45,000", "45,000"),
    ("Common stock", "10,000", "10,000"),
    ("Additional paid-in capital", "20,000", "20,000"),
    ("Retained earnings", "35,000", "25,000"),
    ("Total stockholders' equity", "65,000", "55,000"),
    ("Total liabilities and stockholders' equity", "110,000", "100,000"),
]

IS = [
    ("Net revenues", "120,000", "110,000"),
    ("Cost of revenues", "72,000", "66,000"),
    ("Gross profit", "48,000", "44,000"),
    ("Research and development", "8,000", "7,000"),
    ("Selling, general and administrative", "10,000", "9,000"),
    ("Total operating expenses", "18,000", "16,000"),
    ("Operating income", "30,000", "28,000"),
    ("Interest expense", "(1,000)", "(900)"),
    ("Other income, net", "500", "400"),
    ("Income before income taxes", "29,500", "27,500"),
    ("Income tax expense", "6,000", "5,500"),
    ("Net income", "23,500", "22,000"),
    ("Basic earnings per share", "2.35", "2.20"),
    ("Diluted earnings per share", "2.30", "2.15"),
]

CF = [
    ("Net income", "23,500", "22,000"),
    ("Depreciation and amortization", "5,000", "4,500"),
    ("Stock-based compensation", "1,500", "1,200"),
    ("Changes in operating assets and liabilities", "(2,000)", "(1,500)"),
    ("Net cash provided by operating activities", "28,000", "26,200"),
    ("Purchases of property and equipment", "(6,000)", "(5,500)"),
    ("Net cash used in investing activities", "(6,000)", "(5,500)"),
    ("Dividends paid", "(3,000)", "(2,500)"),
    ("Repurchases of common stock", "(2,000)", "(1,000)"),
    ("Repayments of long-term debt", "(12,000)", "-"),
    ("Net cash used in financing activities", "(17,000)", "(3,500)"),
    ("Effect of exchange rate changes on cash", "0", "(200)"),
    ("Net increase in cash and cash equivalents", "5,000", "17,200"),
    ("Cash and cash equivalents at beginning of period", "20,000", "2,800"),
    ("Cash and cash equivalents at end of period", "25,000", "20,000"),
]

LEFT = 72.0
COL1 = 430.0
COL2 = 505.0
LINE = 14.0


def _cover(doc: fitz.Document) -> None:
    page = doc.new_page(width=612, height=792)
    y = 90
    for line in [
        "UNITED STATES",
        "SECURITIES AND EXCHANGE COMMISSION",
        "Washington, D.C. 20549",
        "",
        "FORM 10-K",
        "",
        "(Mark One)",
        "ANNUAL REPORT PURSUANT TO SECTION 13 OR 15(d) OF THE SECURITIES EXCHANGE ACT OF 1934",
        "For the fiscal year ended December 31, 2025",
        "",
        "Commission File Number: 001-99999",
        "",
        COMPANY,
        "(Exact name of registrant as specified in its charter)",
        "",
        "Delaware",
        "13-9999999",
        "",
    ]:
        page.insert_text((72, y), line, fontsize=11 if line == COMPANY else 9)
        y += 18


def _statement_page(
    doc: fitz.Document,
    title: str,
    unit_note: str,
    period_heading: str,
    col_labels: tuple[str, str],
    rows: list[tuple[str, str, str]],
    footer: str = "See accompanying notes to consolidated financial statements.",
    show_title: bool = True,
) -> None:
    page = doc.new_page(width=612, height=792)
    y = 80.0
    if show_title:
        page.insert_text((LEFT, y), title, fontsize=11)
    y += LINE
    page.insert_text((LEFT, y), unit_note, fontsize=8)
    y += LINE * 1.6
    page.insert_text((LEFT, y), period_heading, fontsize=9)
    page.insert_text((COL1 - 20, y), col_labels[0], fontsize=9)
    page.insert_text((COL2 - 20, y), col_labels[1], fontsize=9)
    y += LINE
    page.draw_line((LEFT, y), (560, y), width=0.6)
    y += LINE * 0.9
    for label, a, b in rows:
        page.insert_text((LEFT, y), label, fontsize=9)
        page.insert_text((COL1, y), a, fontsize=9)
        page.insert_text((COL2, y), b, fontsize=9)
        y += LINE
    y += LINE * 1.4
    page.insert_text((LEFT, y), footer, fontsize=7)


def make_pdf(path: Path) -> None:
    doc = fitz.open()
    _cover(doc)
    _statement_page(
        doc,
        "CONSOLIDATED BALANCE SHEETS",
        "($ in millions, except per share data)",
        "December 31,",
        ("2025", "2024"),
        BS,
    )
    _statement_page(
        doc,
        "CONSOLIDATED STATEMENTS OF OPERATIONS",
        "($ in millions, except per share data)",
        "Years Ended December 31,",
        ("2025", "2024"),
        IS,
    )
    _statement_page(
        doc,
        "CONSOLIDATED STATEMENTS OF CASH FLOWS",
        "($ in millions)",
        "Years Ended December 31,",
        ("2025", "2024"),
        CF,
    )
    doc.set_metadata({"title": "ACME INDUSTRIES, INC. 2025 Annual Report", "author": "synthetic fixture"})
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


XBRL = """<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl
  xmlns:xbrli="http://www.xbrl.org/2003/instance"
  xmlns:link="http://www.xbrl.org/2003/linkbase"
  xmlns:xlink="http://www.w3.org/1999/xlink"
  xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
  xmlns:dei="http://xbrl.sec.gov/dei/2025"
  xmlns:us-gaap="http://fasb.org/us-gaap/2025">
  <link:schemaRef xlink:type="simple" xlink:href="https://xbrl.fasb.org/us-gaap/2025/us-gaap-2025.xsd"/>
  <xbrli:context id="c-2025-instant">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000999999</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:context id="c-2024-instant">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000999999</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:context id="c-2025-duration">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000999999</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
  <xbrli:unit id="usdPerShare"><xbrli:divide><xbrli:unitNumerator><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unitNumerator><xbrli:unitDenominator><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unitDenominator></xbrli:divide></xbrli:unit>
  <xbrli:unit id="shares"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>

  <dei:EntityRegistrantName contextRef="c-2025-instant">ACME INDUSTRIES, INC.</dei:EntityRegistrantName>
  <dei:DocumentType contextRef="c-2025-instant">10-K</dei:DocumentType>
  <dei:DocumentPeriodEndDate contextRef="c-2025-instant">2025-12-31</dei:DocumentPeriodEndDate>
  <dei:DocumentFiscalYearFocus contextRef="c-2025-duration">2025</dei:DocumentFiscalYearFocus>
  <dei:TradingSymbol contextRef="c-2025-instant">ACME</dei:TradingSymbol>

  <us-gaap:Assets contextRef="c-2025-instant" unitRef="usd" decimals="-6">110000000000</us-gaap:Assets>
  <us-gaap:Assets contextRef="c-2024-instant" unitRef="usd" decimals="-6">100000000000</us-gaap:Assets>
  <us-gaap:Liabilities contextRef="c-2025-instant" unitRef="usd" decimals="-6">45000000000</us-gaap:Liabilities>
  <us-gaap:StockholdersEquity contextRef="c-2025-instant" unitRef="usd" decimals="-6">65000000000</us-gaap:StockholdersEquity>
  <us-gaap:LiabilitiesAndStockholdersEquity contextRef="c-2025-instant" unitRef="usd" decimals="-6">110000000000</us-gaap:LiabilitiesAndStockholdersEquity>
  <us-gaap:CashAndCashEquivalentsAtCarryingValue contextRef="c-2025-instant" unitRef="usd" decimals="-6">25000000000</us-gaap:CashAndCashEquivalentsAtCarryingValue>
  <us-gaap:AssetsCurrent contextRef="c-2025-instant" unitRef="usd" decimals="-6">55000000000</us-gaap:AssetsCurrent>
  <us-gaap:Goodwill contextRef="c-2025-instant" unitRef="usd" decimals="-6">15000000000</us-gaap:Goodwill>
  <us-gaap:RetainedEarningsAccumulatedDeficit contextRef="c-2025-instant" unitRef="usd" decimals="-6">35000000000</us-gaap:RetainedEarningsAccumulatedDeficit>
  <us-gaap:LiabilitiesCurrent contextRef="c-2025-instant" unitRef="usd" decimals="-6">15000000000</us-gaap:LiabilitiesCurrent>
  <us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents contextRef="c-2025-instant" unitRef="usd" decimals="-6">25000000000</us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents>

  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="c-2025-duration" unitRef="usd" decimals="-6">120000000000</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:CostOfRevenue contextRef="c-2025-duration" unitRef="usd" decimals="-6">72000000000</us-gaap:CostOfRevenue>
  <us-gaap:OperatingIncomeLoss contextRef="c-2025-duration" unitRef="usd" decimals="-6">30000000000</us-gaap:OperatingIncomeLoss>
  <us-gaap:NetIncomeLoss contextRef="c-2025-duration" unitRef="usd" decimals="-6">23500000000</us-gaap:NetIncomeLoss>
  <us-gaap:IncomeTaxExpenseBenefit contextRef="c-2025-duration" unitRef="usd" decimals="-6">6000000000</us-gaap:IncomeTaxExpenseBenefit>
  <us-gaap:EarningsPerShareBasic contextRef="c-2025-duration" unitRef="usdPerShare" decimals="2">2.35</us-gaap:EarningsPerShareBasic>
  <us-gaap:EarningsPerShareDiluted contextRef="c-2025-duration" unitRef="usdPerShare" decimals="2">2.30</us-gaap:EarningsPerShareDiluted>
  <us-gaap:WeightedAverageNumberOfSharesOutstandingBasic contextRef="c-2025-duration" unitRef="shares" decimals="0">10000000000</us-gaap:WeightedAverageNumberOfSharesOutstandingBasic>

  <us-gaap:NetCashProvidedByUsedInOperatingActivities contextRef="c-2025-duration" unitRef="usd" decimals="-6">28000000000</us-gaap:NetCashProvidedByUsedInOperatingActivities>
  <us-gaap:NetCashProvidedByUsedInInvestingActivities contextRef="c-2025-duration" unitRef="usd" decimals="-6">-6000000000</us-gaap:NetCashProvidedByUsedInInvestingActivities>
  <us-gaap:NetCashProvidedByUsedInFinancingActivities contextRef="c-2025-duration" unitRef="usd" decimals="-6">-17000000000</us-gaap:NetCashProvidedByUsedInFinancingActivities>
  <us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect contextRef="c-2025-duration" unitRef="usd" decimals="-6">5000000000</us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect>
</xbrli:xbrl>
"""


def make_missing_heading_pdf(path: Path) -> None:
    """Same filing, but the balance-sheet heading is gone (e.g. a cropped scan).

    The deterministic pipeline finds only 2 of 3 statements; the agent has to
    notice and locate the third one by its *content*.
    """
    doc = fitz.open()
    _cover(doc)
    _statement_page(
        doc,
        "CONSOLIDATED BALANCE SHEETS",
        "($ in millions, except per share data)",
        "December 31,",
        ("2025", "2024"),
        BS,
        show_title=False,
    )
    _statement_page(
        doc,
        "CONSOLIDATED STATEMENTS OF OPERATIONS",
        "($ in millions, except per share data)",
        "Years Ended December 31,",
        ("2025", "2024"),
        IS,
    )
    _statement_page(
        doc,
        "CONSOLIDATED STATEMENTS OF CASH FLOWS",
        "($ in millions)",
        "Years Ended December 31,",
        ("2025", "2024"),
        CF,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


def make_xbrl(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(XBRL, encoding="utf-8")


if __name__ == "__main__":
    pdf_path = SAMPLES / "acme_10k_2025.pdf"
    xbrl_path = SAMPLES / "acme_2025.xbrl"
    missing_path = SAMPLES / "acme_missing_heading.pdf"
    make_pdf(pdf_path)
    make_missing_heading_pdf(missing_path)
    make_xbrl(xbrl_path)
    print(f"wrote {missing_path} ({missing_path.stat().st_size} bytes)")
    print(f"wrote {pdf_path} ({pdf_path.stat().st_size} bytes)")
    print(f"wrote {xbrl_path} ({xbrl_path.stat().st_size} bytes)")
