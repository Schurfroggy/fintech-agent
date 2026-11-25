"""Run the fixed post-export audit and keep its outcome outside ReaderResult."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from ..export.json_export import write_result
from ..filing_source import PdfSource, SecHtmlSource
from .checks import check_claim, check_fact, check_rules, collect_facts, default_plan, make_claims
from .config import load_vllm_config
from .filing import Filing
from .models import AuditOutcome, Finding
from .planner import PlannerError, plan_audit, plan_draft
from .render import render_analysis, write_analysis
from .sec_filing import SecHtmlFiling

if TYPE_CHECKING:
    from ..graph.state import ReaderState


def run_auditor(reader: dict, source: PdfSource | SecHtmlSource, report_path: Path) -> tuple[list[str], int, int]:
    """Draft, check the reader facts and draft, and render the two sets of findings."""
    if reader.get("schema_version") != "reader.v1.0":
        raise ValueError("审计输入需要 reader.v1.0")
    facts = collect_facts(reader)
    filing = SecHtmlFiling(source) if isinstance(source, SecHtmlSource) else Filing(source)
    notes: list[str] = []

    draft = default_plan(facts)
    config = None
    if draft is not None:
        company = reader["report"].get("company_name") or "当前公司"
        try:
            config = load_vllm_config()
            draft = plan_draft(config, filing, facts, company)
        except (ValueError, PlannerError) as exc:
            config = None
            notes.append(f"计划模型未完成草稿，已用结构化科目生成草稿并运行数值复核。{exc}")
    else:
        notes.append("Reader 缺少可形成正文的本期数值，报告保留抽取复核结果。")

    claims = make_claims(draft, facts) if draft is not None else []
    factual = {}
    cells = {}
    for key, fact in facts.items():
        finding, cell = check_fact(filing, fact)
        factual[key] = finding
        if cell is not None:
            cells[key] = cell
    rules = check_rules(facts, cells)
    analysis = {
        claim.id: check_claim(claim, facts[claim.fact_id], filing, factual[claim.fact_id], cells.get(claim.fact_id))
        for claim in claims if claim.fact_id is not None
    }
    disclosures = {}
    if config is not None:
        try:
            narrative, disclosures = plan_audit(config, filing, facts, claims, factual, analysis, cells)
            analysis.update(narrative)
        except PlannerError as exc:
            notes.append(f"计划模型未完成文字查证，数值核验结果仍已记录。{exc}")
    for claim in claims:
        if claim.id not in analysis:
            analysis[claim.id] = Finding("review", "文字主张缺少已提交的原件核验")
    markdown = render_analysis(
        reader, source, report_path, facts=facts, cells=cells, claims=claims, factual=factual,
        analysis=analysis, rules=rules, disclosures=disclosures, notes=notes,
    )
    write_analysis(report_path, markdown)
    findings = [*factual.values(), *analysis.values(), *(finding for _, _, finding in rules),
                *(finding for _, finding in disclosures.values())]
    return notes, sum(item.status == "difference" for item in findings), sum(item.status == "review" for item in findings)


def audit_after_export(state: ReaderState) -> dict:
    """The graph invokes this node on every return from export_result."""
    result = state.get("result")
    if result is None or result.status.value not in {"success", "partial"}:
        return {"audit": AuditOutcome("skipped", "Reader 未产出可复核的抽取结果")}
    source = state.get("pdf_source") or state.get("sec_source")
    if source is None:
        return {"audit": AuditOutcome("skipped", "本次读取没有可配对的原始年报")}

    options = state["options"]
    reader_path = Path(options.output_path) if options.output_path else Path("out/audit") / result.run_id / "ReaderResult.json"
    report_path = (
        reader_path.with_name(f"{reader_path.stem}.analysis.md")
        if options.output_path else reader_path.with_name("analysis.md")
    )
    try:
        if not options.output_path:
            write_result(result, reader_path)
        reader = json.loads(reader_path.read_text(encoding="utf-8"))
        if reader.get("run_id") != result.run_id:
            raise ValueError("导出的 JSON 运行编号与本次原件记录不同")
        if isinstance(source, SecHtmlSource):
            source = source.snapshot(Path("out/finreporting") / result.run_id / "original")
        notes, differences, review = run_auditor(reader, source, report_path)
    except Exception as exc:
        return {"audit": AuditOutcome("failed", f"{type(exc).__name__}: {str(exc)[:260]}", reader_path)}
    status = "partial" if notes else "completed"
    message = f"有差异 {differences} 项，待复核 {review} 项"
    if notes:
        message += f"。{notes[0]}"
    return {"audit": AuditOutcome(status, message, reader_path, report_path)}
