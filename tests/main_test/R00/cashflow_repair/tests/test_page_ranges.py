"""Offline regression tests for PDF page-range handling; no experiment runs."""

from contextlib import nullcontext
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import pandas as pd
import pytest


ROOT = Path(__file__).resolve().parents[4]
VENDOR = ROOT / "vendor/finreporting"
sys.path.insert(0, str(VENDOR))
SPEC = importlib.util.spec_from_file_location("page_range_repair_under_test", VENDOR / "extract_consolidated_statements.py")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def pdf_context(texts):
    return nullcontext(SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda text=text: text)
                                             for text in texts]))


@pytest.mark.parametrize("flavor", ["lattice", "stream", "auto"])
def test_request_8_to_13_preserves_valid_pages_of_ten_page_pdf(monkeypatch, flavor):
    monkeypatch.setattr(MODULE.pdfplumber, "open", lambda _: pdf_context([""] * 10))
    calls = []

    def read_pdf(path, *, pages, flavor):
        calls.append((pages, flavor))
        assert pages == "8,9,10"
        return [SimpleNamespace(df=pd.DataFrame([["项目", "2023年度"], ["现金净额", "123"]]), page=8)]

    monkeypatch.setattr(MODULE.camelot, "read_pdf", read_pdf)
    result = MODULE.extract_statement_tables("mock.pdf", 8, 13, flavor=flavor)
    assert len(result) == 1
    assert result[0].attrs["page"] == 8
    assert calls == [("8,9,10", "stream" if flavor == "stream" else "lattice")]


@pytest.mark.parametrize("start,end", [(8, 7), (0, 8), (-1, 8), (11, 13), (True, 8), (1, "8")])
def test_invalid_ranges_do_not_call_camelot(monkeypatch, start, end):
    monkeypatch.setattr(MODULE.pdfplumber, "open", lambda _: pdf_context([""] * 10))
    monkeypatch.setattr(MODULE.camelot, "read_pdf", lambda *a, **kw: pytest.fail("Invalid range reached Camelot"))
    assert MODULE.extract_statement_tables("mock.pdf", start, end) == []


def test_unreadable_pdf_does_not_dispatch_unvalidated_pages(monkeypatch):
    def unreadable(_):
        raise OSError("unreadable fixture")

    monkeypatch.setattr(MODULE.pdfplumber, "open", unreadable)
    monkeypatch.setattr(MODULE.camelot, "read_pdf", lambda *a, **kw: pytest.fail("Unvalidated PDF reached Camelot"))
    assert MODULE.extract_statement_tables("mock.pdf", 1, 5) == []


@pytest.mark.parametrize("section", [None, {}, {"start_page": 1, "end_page": 9999},
                                     {"start_page": 8, "end_page": 13}])
def test_search_estimate_stops_at_real_pdf_end(monkeypatch, section):
    texts = [""] * 10
    texts[7] = "合并现金流量表\n项目 附注 2023年度 2022年度\n经营活动产生的现金流量净额 123 456"
    monkeypatch.setattr(MODULE.pdfplumber, "open", lambda _: pdf_context(texts))
    assert MODULE.search_consolidated_statements("mock.pdf", section, {}) == {"现金流量表": (8, 10)}


def test_search_respects_earlier_financial_section_end(monkeypatch):
    texts = [""] * 10
    texts[7] = "合并现金流量表\n项目 2023年度 2022年度"
    monkeypatch.setattr(MODULE.pdfplumber, "open", lambda _: pdf_context(texts))
    assert MODULE.search_consolidated_statements("mock.pdf", {"end_page": 9}, {}) == {"现金流量表": (8, 9)}


def test_search_sanitizes_previously_located_ranges_without_mutating_input(monkeypatch):
    monkeypatch.setattr(MODULE.pdfplumber, "open", lambda _: pdf_context([""] * 10))
    found = {"现金流量表": (8, 13), "利润表": (11, 14), "资产负债表": (0, 3)}
    assert MODULE.search_consolidated_statements("mock.pdf", None, found) == {"现金流量表": (8, 10)}
    assert found == {"现金流量表": (8, 13), "利润表": (11, 14), "资产负债表": (0, 3)}


def test_empty_pdf_produces_no_page_requests(monkeypatch):
    monkeypatch.setattr(MODULE.pdfplumber, "open", lambda _: pdf_context([]))
    monkeypatch.setattr(MODULE.camelot, "read_pdf", lambda *a, **kw: pytest.fail("Empty PDF reached Camelot"))
    assert MODULE.extract_statement_tables("mock.pdf", 1, 5) == []
    assert MODULE.search_consolidated_statements("mock.pdf", None, {"现金流量表": (1, 5)}) == {}
