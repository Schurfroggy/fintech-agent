"""Offline fixtures for CN text fallbacks; no extraction pipeline or network."""
import ast
import math
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Dict, List, Optional

import pytest


ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "vendor/finreporting/CN/export_three_statements_excel_cn.py"
NAMES = {
    "_parse_amount_token_candidates", "_pick_most_plausible", "_parse_first_amount_from_line",
    "_parse_first_eps_from_line", "_is_not_applicable_text", "_na_before_first_eps_number",
    "_is_table_like_statement_page", "_find_statement_page_range", "enrich_cf_map_from_pdf_text",
    "enrich_is_map_from_pdf_text", "_extract_bs_total_assets_from_lines", "_extract_bs_total_liabilities_from_lines",
}


@pytest.fixture
def helpers():
    definitions = [n for n in ast.parse(SOURCE.read_text()).body
                   if isinstance(n, ast.FunctionDef) and n.name in NAMES]
    assert {n.name for n in definitions} == NAMES
    namespace = {"re": re, "math": math, "Path": Path, "Dict": Dict, "List": List, "Optional": Optional,
                 "pdfplumber": SimpleNamespace()}
    exec(compile(ast.Module(body=definitions, type_ignores=[]), str(SOURCE), "exec"), namespace)
    return namespace


class FakePdf:
    def __init__(self, pages):
        self.pages = [SimpleNamespace(extract_text=lambda text=text: text) for text in pages]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def document(helpers, text, title="合并现金流量表"):
    header = title + "\n项目 2023年度 2022年度\n销售商品收到现金 1,234,567,890.12 1,234,567,890.12\n"
    helpers["pdfplumber"].open = lambda _: FakePdf([header + text])


@pytest.mark.parametrize("line,expected", [
    ("经营活动产生的现金流量净额 83,236,293.01 -298,199,284.99", 83236293.01),
    ("投资活动产生的现金流量净额 -6,771,006.85 68,914,294.85", -6771006.85),
    ("筹资活动产生的现金流量净额 -80,627,924.45 99,124,569.50", -80627924.45),
    ("投资活动产生的现金流量净额 -362,901,071.73 -548,893,293.73", -362901071.73),
    ("金额 (1,234,567.89) 1,234,567.80", -1234567.89),
    ("金额 （1，234，567．89） 1,234,567.80", -1234567.89),
    ("金额 −1,234,567.89 1,234,567.80", -1234567.89),
    ("金额 -6771006.85 68914294.85", -6771006.85),
    ("金额 12.50 1,234.50", 12.5),
    ("金额 0.00 1,234.50", 0),
    ("金额 0 1,234.50", 0),
    ("附注 七、79 1,306,135,337.59 647,233,450.51", 1306135337.59),
    ("金额 441,234,567 1,234,567", 441234567),
    ("金额 591,510,280.06 -131,972,878.29", 591510280.06),
    ("金额 5812,345,678.90 11,345,678.90", 12345678.9),
    ("金额 — 1,234,567.89", None),
    ("金额 - 1,234,567.89", None),
    ("金额 — —", None),
    ("金额 -6,771,006.8568,914,294.85", None),
])
def test_complete_amounts_signs_columns_and_note_compatibility(helpers, line, expected):
    assert helpers["_parse_first_amount_from_line"](line) == expected


def test_cf_reads_decimal_and_negative_current_columns(helpers):
    document(helpers, "经营活动产生的现金流量净额 83,236,293.01 -298,199,284.99\n"
             "投资活动产生的现金流量净额 -6,771,006.85 68,914,294.85\n"
             "筹资活动产生的现金流量净额 -80,627,924.45 99,124,569.50")
    assert helpers["enrich_cf_map_from_pdf_text"](Path("fixture.pdf"), {}) == {
        "MANANETR": 83236293.01, "INVNETCASHFLOW": -6771006.85, "FINNETCFLOW": -80627924.45}


def test_cf_joins_only_explicit_short_label_and_numeric_continuations(helpers):
    document(helpers, "经营活动产生的现金流 1,619,167,843.71 595,445,673.26\n量净额\n"
             "四、汇率变动对现金及现金等价物的影\n91,757,903.29 170,203,229.38\n响\n"
             "六、期末现金及现金等价物余 894,185,226.59 302,674,946.53\n额")
    assert helpers["enrich_cf_map_from_pdf_text"](Path("fixture.pdf"), {}) == {
        "MANANETR": 1619167843.71, "CHGEXCHGCHGS": 91757903.29, "FINALCASHBALA": 894185226.59}


def test_cf_note_marker_separate_amount_line_preserves_scope(helpers):
    document(helpers, "六、期末现金及现金等价物余额 七、\n2,115,739,784.98 1,819,868,738.47\n79\n"
             "母公司现金流量表\n六、期末现金及现金等价物余额 603,886,465.90 210,417,555.98")
    assert helpers["enrich_cf_map_from_pdf_text"](Path("fixture.pdf"), {})["FINALCASHBALA"] == 2115739784.98


def test_cf_wrapped_cash_change_keeps_legal_three_digit_first_group(helpers):
    document(helpers, "五、现金及现金等价物净增加 591,510,280.06 -131,972,878.29\n额")
    assert helpers["enrich_cf_map_from_pdf_text"](Path("fixture.pdf"), {})["CASHNETR"] == 591510280.06


def test_cf_missing_consolidated_value_never_borrows_parent_value(helpers):
    document(helpers, "六、期末现金及现金等价物余额\n公司负责人：某某\n母公司现金流量表\n"
             "六、期末现金及现金等价物余额 603,886,465.90 210,417,555.98")
    assert "FINALCASHBALA" not in helpers["enrich_cf_map_from_pdf_text"](Path("fixture.pdf"), {})


def test_cf_does_not_join_another_account_or_impute_blank_as_zero(helpers):
    document(helpers, "经营活动产生的现金流量净额\n投资活动产生的现金流量净额 1,234.50 2,345.60\n"
             "四、汇率变动对现金及现金等价物的影响 — —")
    result = helpers["enrich_cf_map_from_pdf_text"](Path("fixture.pdf"), {})
    assert result == {"INVNETCASHFLOW": 1234.5}


def test_existing_cf_map_is_not_mutated_or_overridden(helpers):
    document(helpers, "经营活动产生的现金流量净额 123,456.78 234,567.89")
    existing = {"MANANETR": 55.0}
    assert helpers["enrich_cf_map_from_pdf_text"](Path("fixture.pdf"), existing) == existing
    assert existing == {"MANANETR": 55.0}


def test_income_amount_call_keeps_original_column_spaces(helpers):
    document(helpers, "财务费用 -6,771,006.85 68,914,294.85", title="合并利润表")
    values, _ = helpers["enrich_is_map_from_pdf_text"](Path("fixture.pdf"), {})
    assert values["FINEXPE"] == -6771006.85


def test_balance_sheet_total_helpers_keep_decimals(helpers):
    assert helpers["_extract_bs_total_assets_from_lines"](["资产总计 123,456,789.12 124,456,789.20"]) == 123456789.12
    assert helpers["_extract_bs_total_liabilities_from_lines"]([
        "非流动负债合计 1,000.00 2,000.00", "负债合计 12,345,678.91 13,345,678.20", "所有者权益"
    ]) == 12345678.91


def test_eps_parser_is_unchanged(helpers):
    assert helpers["_parse_first_eps_from_line"]("基本每股收益 1.23 1.45") == 1.23
