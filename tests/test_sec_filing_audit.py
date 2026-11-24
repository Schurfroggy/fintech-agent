"""Exercise the packaged SEC source path through the existing post-export node."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from finreader.adapters import finreporting
from finreader.audit import planner
from finreader.cli import main
from finreader.filing_source import SecHtmlSource


@pytest.fixture
def sec_source(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    html = tmp_path / "test-10-k.html"
    html.write_text(
        """<html xmlns="http://www.w3.org/1999/xhtml" xmlns:us-gaap="urn:test-gaap"
            xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" xmlns:dei="urn:test-dei"
            xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:iso4217="urn:test-iso">
          <body>
            <div style="display:none">
              <xbrli:context id="instant">
                <xbrli:entity><xbrli:identifier>0000000001</xbrli:identifier></xbrli:entity>
                <xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period>
              </xbrli:context>
              <xbrli:context id="year">
                <xbrli:entity><xbrli:identifier>0000000001</xbrli:identifier></xbrli:entity>
                <xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate>
                  <xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period>
              </xbrli:context>
              <xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
            </div>
            <div>
              <ix:nonNumeric name="dei:DocumentType">10-K</ix:nonNumeric>
              <ix:nonNumeric name="dei:EntityCentralIndexKey">0000000001</ix:nonNumeric>
              <ix:nonNumeric name="dei:DocumentPeriodEndDate">December 31, 2025</ix:nonNumeric>
            </div>
            <h2>Consolidated Balance Sheets</h2>
            <div><table><tr><td>Total assets</td><td>
              <ix:nonFraction id="assets" name="us-gaap:Assets" contextRef="instant"
                unitRef="usd" scale="6">100</ix:nonFraction>
            </td></tr></table></div>
            <h2>Consolidated Statements of Income</h2>
            <div><table><tr><td>Revenues</td><td>
              <ix:nonFraction id="revenue" name="us-gaap:Revenues" contextRef="year"
                unitRef="usd" scale="6">50</ix:nonFraction>
            </td></tr></table></div>
            <h2>Consolidated Statements of Cash Flows</h2>
            <div><table><tr><td>Cash used in investing activities</td><td>(
              <ix:nonFraction id="investing" name="us-gaap:NetCashProvidedByUsedInInvestingActivities"
                contextRef="year" unitRef="usd" scale="6" sign="-">10</ix:nonFraction>
            )</td></tr></table></div>
            <hr style="page-break-after:always" />
            <div id="discussion">Stronger demand supported net sales growth.</div>
            <h2>Notes</h2>
            <div><table><tr><td>Illustrative asset amount</td><td>
              <ix:nonFraction id="note-assets" name="us-gaap:Assets" contextRef="instant"
                unitRef="usd" scale="6">99</ix:nonFraction>
            </td></tr></table></div>
          </body>
        </html>""",
        encoding="utf-8",
    )
    workbook = tmp_path / "fixture.xlsx"
    common = {"symbol": "TEST", "fiscal_year_end_date": "2025-12-31", "form_type": "10-K", "currency": "USD"}
    with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
        for name, fields in (
            ("BS", {"total_assets": 99_000_000}),
            ("IS", {"total_revenue": 50_000_000}),
            ("CF", {"net_cash_investing": -10_000_000}),
        ):
            pd.DataFrame([common | fields]).to_excel(writer, sheet_name=f"US_FIN_{name}", index=False)
    monkeypatch.setattr(finreporting, "run_extraction", lambda *_args, **_kwargs: workbook)
    return SecHtmlSource(
        html, hashlib.sha256(html.read_bytes()).hexdigest(), "0000000001-26-000001",
        "0000000001", "2025-12-31", "2026-02-01", "https://www.sec.gov/filing.htm",
    )


def test_sec_html_audit_writes_number_and_narrative_anchors(sec_source, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MSWEA_GLOBAL_CONFIG_DIR", str(tmp_path / "mini"))
    monkeypatch.setenv("MSWEA_SILENT_STARTUP", "1")
    config_path = tmp_path / "vllm_config.yaml"
    config_path.write_text("base_url: http://127.0.0.1:9981/v1\nmodel: fixture-model\n")
    monkeypatch.setenv("FINREADER_VLLM_CONFIG", str(config_path))
    actions = iter([
        {"op": "submit_draft", "plan": {
            "amounts": ["FR-BS-total_assets", "FR-IS-total_revenue", "FR-CF-net_cash_investing"],
            "narratives": [{"text": "公司披露需求增长带动销售增长。", "query": "demand net sales"}],
        }},
        {"op": "search", "query": "demand net sales"},
        {"op": "record_narrative", "review": {
            "claim_id": "C004", "status": "verified", "evidence_ids": ["h2-l1"], "reason": "原文确认",
        }},
        {"op": "submit_audit"},
    ])

    def reply(_url, **kwargs):
        action = next(actions)
        if action["op"] == "record_narrative":
            observation = kwargs["json"]["messages"][-1]["content"]
            assert "discussion" in observation and "Stronger demand" in observation
        return SimpleNamespace(status_code=200, json=lambda: {
            "choices": [{"message": {"content": json.dumps(action)}}],
        })

    monkeypatch.setattr(planner.requests, "post", reply)
    out = Path("results/test.json")
    assert main(["edgar", "TEST", "--out", str(out)], sec_source=sec_source) == 0
    assert "audit completed" in capsys.readouterr().out
    reader = json.loads(out.read_text())
    report = out.with_suffix(".analysis.md").read_text()
    assert sec_source.accession in report and sec_source.sha256 in report
    assert all(f"test-10-k.html#{anchor})" in report for anchor in ("assets", "revenue", "investing", "discussion"))
    assert "#note-assets" not in report
    assert "99,000,000 USD | 100,000,000 USD" in report
    assert "-10,000,000 USD | -10,000,000 USD" in report
    snapshot = Path("out/finreporting") / reader["run_id"] / "original" / sec_source.path.name
    assert snapshot.read_bytes() == sec_source.path.read_bytes()


@pytest.mark.parametrize(("changes", "reason"), [
    ({"sha256": "0" * 64}, "指纹与读表记录不同"),
    ({"cik": "0000000002"}, "CIK 或期末与配对记录不同"),
])
def test_sec_html_source_failure_preserves_reader_json(sec_source, capsys, changes, reason):
    invalid = replace(sec_source, **changes)
    out = Path("results/test.json")
    assert main(["edgar", "TEST", "--out", str(out)], sec_source=invalid) == 1
    assert out.is_file()
    assert not out.with_suffix(".analysis.md").exists()
    assert reason in capsys.readouterr().out
