"""Post-export regression tests using actual PDF evidence and the Mini runtime."""

from __future__ import annotations

import json
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace

import pandas as pd
import pytest

from finreader.adapters import finreporting
from finreader.audit import planner
from finreader.audit.config import load_vllm_config
from finreader.audit.filing import Filing
from finreader.config import Settings
from finreader.filing_source import PdfSource, pdf_fingerprint
from finreader.graph import RunOptions, run_reader
from finreader.models import ReaderResult


def test_config_accepts_both_sampling_spellings(tmp_path, monkeypatch) -> None:
    path = tmp_path / "vllm_config.yaml"
    path.write_text(
        "base_url: http://127.0.0.1:8000/v1\n"
        "model: financial-audit\n"
        "topk: 40\n"
        "topp: 0.9\n"
        "top_k: 24\n"
        "top_p: 0.8\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FINREADER_VLLM_CONFIG", str(path))
    config = load_vllm_config()
    assert (config.top_k, config.top_p) == (24, 0.8)


def test_config_reports_bad_keys_without_values(tmp_path, monkeypatch) -> None:
    path = tmp_path / "vllm_config.yaml"
    path.write_text(
        "base_url: http://127.0.0.1:8000/v1\n"
        "model: financial-audit\n"
        "top_p: 0\n"
        "api_key: sensitive-fixture-value\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FINREADER_VLLM_CONFIG", str(path))
    with pytest.raises(ValueError) as caught:
        load_vllm_config()
    message = str(caught.value)
    assert "top_p" in message and "greater_than" in message
    assert "api_key 未识别的配置字段" in message
    assert "sensitive-fixture-value" not in message
    assert caught.value.__suppress_context__


@pytest.fixture
def original(tmp_path) -> Path:
    import pymupdf

    path = tmp_path / "annual report.pdf"
    pages = [
        [
            "示例公司 2025年年度报告", "本公司以人民币为记账本位币。",
            "1、合并资产负债表", "2025年12月31日", "单位：千元",
            "项目 期初余额 期末余额",
            "资产总计 98 100", "负债合计 60 70", "所有者权益合计 38 30", "负债和所有者权益总计 98 100",
        ],
        [
            "3、合并利润表", "单位：千元", "项目 2025年度 2024年度",
            "营业总收入 120 100", "营业收入 120 100", "利润总额 30 20", "所得税费用 5 3", "净利润 25 17",
            "5、合并现金流量表", "单位：千元", "项目 2025年度 2024年度",
            "经营活动产生的现金流量净额 20 10", "投资活动产生的现金流量净额 -5 -4",
            "筹资活动产生的现金流量净额 -4 -2", "汇率变动对现金及现金等价物的影响 0 0",
            "现金及现金等价物净增加额 11 4", "期初现金及现金等价物余额 10 6", "期末现金及现金等价物余额 21 10",
        ],
        [
            "财务报表附注",
            "管理层说明收入增长来自产品组合改善。",
            "公司2025年度实现营业收入 120千元，较上年增长20%。",
        ],
    ]
    with pymupdf.open() as doc:
        for lines in pages:
            page = doc.new_page()
            page.insert_text((48, 68), "\n".join(lines), fontname="china-s", fontsize=12)
        doc.save(path)
    return path


@pytest.fixture
def workbook(tmp_path) -> Path:
    path = tmp_path / "reader.xlsx"
    common = {
        "symbol": "300750", "fiscal_year_end_date": "2025-12-31",
        "form_type": "annual report", "currency": "CNY", "reported_unit": "千元",
    }
    with pd.ExcelWriter(path, engine="openpyxl") as sheet:
        rows = {
            "BS": {"total_assets": 98, "total_liabilities": 70, "total_shareholders_equity": 30,
                   "total_liabilities_and_shareholders_equity": 100},
            "IS": {"total_revenue": 120, "operating_revenue": 120, "net_income": 25,
                   "income_before_income_taxes": 30, "provision_for_income_taxes": 5},
            "CF": {"net_cash_operating": 20, "net_cash_investing": -5, "net_cash_financing": -4,
                   "effect_of_exchange_rates_on_cash": 0, "net_change_in_cash": 11,
                   "cash_beginning_of_period": 10, "cash_end_of_period": 21},
        }
        for statement, values in rows.items():
            row = {**common, **values}
            if statement == "BS":
                row["reported_unit"] = "元"
            pd.DataFrame([row]).to_excel(sheet, sheet_name=f"CN_FIN_{statement}", index=False)
    return path


@pytest.fixture
def simulated_plan_model(monkeypatch, tmp_path):
    monkeypatch.setenv("MSWEA_GLOBAL_CONFIG_DIR", str(tmp_path / "mini"))
    monkeypatch.setenv("MSWEA_SILENT_STARTUP", "1")
    monkeypatch.setenv("VLLM_API_KEY", "test-only")
    config = tmp_path / "vllm_config.yaml"
    config.write_text(
        "base_url: http://127.0.0.1:9981/v1\n"
        "model: fixture-model\n"
        "api_key_env: VLLM_API_KEY\n"
        "temperature: 0.3\n"
        "max_tokens: 32768\n"
        "topk: 40\n"
        "topp: 0.9\n"
    )
    monkeypatch.setenv("FINREADER_VLLM_CONFIG", str(config))
    calls = []

    def reply(url, *, json, headers, timeout, allow_redirects):
        assert url == "http://127.0.0.1:9981/v1/chat/completions"
        assert headers == {"Authorization": "Bearer test-only"}
        assert json["model"] == "fixture-model"
        assert json["max_tokens"] == 32768
        assert json["top_k"] == 40 and json["top_p"] == 0.9
        assert "topk" not in json and "topp" not in json
        assert not allow_redirects
        messages = json["messages"]
        calls.append(messages)
        if "name: draft-financial-analysis" in messages[0]["content"]:
            action = {
                "op": "submit_draft",
                "plan": {
                    "amounts": ["FR-BS-total_assets", "FR-IS-operating_revenue", "FR-CF-net_cash_operating"],
                    "growth": ["FR-IS-operating_revenue"],
                    "narratives": [{"text": "管理层将收入增长归因为产品组合改善。", "query": "产品组合改善"}],
                },
            }
        else:
            observed = [item["content"] for item in messages if item["content"].startswith("工具结果\n")]
            step = len(observed)
            if step == 0:
                action = {"op": "search", "query": "产品组合改善"}
            elif step == 1:
                evidence = json_load(observed[-1])["evidence"]
                assert evidence[0]["page"] == 3
                action = {"op": "record_narrative", "review": {
                    "claim_id": "C005", "status": "verified", "reason": "年报明确披露该原因",
                    "evidence_ids": [evidence[0]["id"]],
                }}
            elif step == 2:
                assert json_load(observed[-1]) == {"accepted": "C005"}
                action = {"op": "search", "query": "实现营业收入"}
            elif step == 3:
                evidence = json_load(observed[-1])["evidence"]
                action = {"op": "check_disclosure", "fact_id": "FR-IS-operating_revenue",
                          "evidence_id": evidence[0]["id"]}
            else:
                assert json_load(observed[-1])["status"] == "verified"
                action = {"op": "submit_audit"}
        payload = {"choices": [{"message": {"content": json_dump(action)}}]}
        return SimpleNamespace(status_code=200, json=lambda: payload)

    monkeypatch.setattr(planner.requests, "post", reply)
    return calls


def json_load(observation: str) -> dict:
    return json.loads(observation.split("\n", 1)[1])


def json_dump(action: dict) -> str:
    return json.dumps(action, ensure_ascii=False)


@pytest.mark.parametrize("download", [False, True])
def test_fixed_post_export_audit(tmp_path, monkeypatch, original, workbook, simulated_plan_model, download) -> None:
    monkeypatch.chdir(tmp_path)

    def vendor_run(command, **kwargs):
        output = Path(command[command.index("--out") + 1])
        if download:
            pinned = Path(command[command.index("--download-pdf-to") + 1])
            pinned.parent.mkdir(parents=True, exist_ok=True)
            copyfile(original, pinned)
        else:
            pinned = Path(command[command.index("--pdf") + 1])
            assert pinned != original
        assert pinned.read_bytes() == original.read_bytes()
        copyfile(workbook, output)
        metadata = {"pdf_path": str(pinned), "source_filing_id": "123" if download else "LOCAL_example"}
        return SimpleNamespace(returncode=0, stdout=f"[OK] Filing metadata: {json.dumps(metadata)}", stderr="")

    monkeypatch.setattr(finreporting, "subprocess", SimpleNamespace(run=vendor_run))
    options = RunOptions(
        market="cn", symbol="300750", pdf=None if download else str(original),
        output_path=str(tmp_path / "reader.json") if download else None,
    )
    state = run_reader("300750", options=options, settings=Settings(use_llm="off", _env_file=None))
    assert state["result"].status.value == "success"
    assert len(simulated_plan_model) == 6
    assert state["pdf_source"].sha256 == pdf_fingerprint(original)
    assert state["pdf_source"].announcement_id == ("123" if download else None)
    outcome = state["audit"]
    assert outcome.status == "completed", outcome.message

    exported = ReaderResult.model_validate_json(outcome.reader_path.read_bytes())
    assert exported == state["result"]
    asset = next(fact for fact in exported.report.all_facts if fact.canonical_name == "total_assets")
    assert asset.value == 100_000
    assert asset.raw_value == 100 and asset.raw_value_text == "100" and asset.scale == 1000
    assert asset.value == asset.raw_value * asset.scale
    assert asset.source.page == 1 and asset.evidence[0].extraction_method.value == "pdf_text_row"
    report = outcome.report_path.read_text()
    assert "资产总计为 100,000 元[^" in report
    assert "营业收入同比变动 20.00%" in report
    assert "管理层将收入增长归因为产品组合改善。[^" in report
    assert "原年报文字与表格对照" in report
    assert "表格值 120,000" in report
    assert "| 98 元 | 100,000 元 | 99,902 | 已修正" in report
    assert "## ReaderResult JSON 修正记录" in report
    assert "| `value` | `98` | `100000` | [^" in report
    assert "| `scale` | `1` | `1000` | [^" in report
    assert "JSON 数值差额 0" in report
    assert "原年报第 3 页" in report


def test_original_fingerprint_mismatch_is_blocking(original: Path) -> None:
    source = PdfSource(original, "0" * 64)
    with pytest.raises(ValueError, match="原件指纹"):
        Filing(source)
