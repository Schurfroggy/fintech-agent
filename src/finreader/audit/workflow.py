"""Run the post-export audit and publish the verified corrections and report."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..concepts import Taxonomy
from ..export.json_export import result_bytes, result_lock, stage_file, write_result
from ..filing_source import PdfSource, SecHtmlSource
from ..models import ReaderResult
from .checks import check_claim, check_fact, check_rules, collect_facts, default_plan, make_claims
from .config import load_vllm_config
from .corrections import apply_corrections, correct_fact
from .filing import Filing
from .models import AuditOutcome, Finding
from .planner import PlannerError, plan_audit, plan_draft
from .render import render_analysis
from .sec_filing import SecHtmlFiling

if TYPE_CHECKING:
    from ..graph.state import ReaderState


@dataclass(frozen=True)
class AuditReport:
    reader: ReaderResult
    markdown: str
    corrected: int
    differences: int
    review: int
    notes: list[str]


def run_auditor(
    reader: ReaderResult, source: PdfSource | SecHtmlSource, report_path: Path, taxonomy: Taxonomy
) -> AuditReport:
    """Draft, verify the original extraction, and prepare the corrected output."""
    facts = collect_facts(reader.model_dump(mode="json"))
    filing = SecHtmlFiling(source) if isinstance(source, SecHtmlSource) else Filing(source)
    notes: list[str] = []

    draft = default_plan(facts)
    config = None
    if draft is not None:
        company = reader.report.company_name or "当前公司"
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
    corrections = {}
    for fact in reader.report.all_facts:
        key = fact.fact_id
        correction = correct_fact(fact, factual[key], cells.get(key), filing, source)
        if correction is not None:
            corrections[key] = correction
    corrected = apply_corrections(reader, corrections, taxonomy)
    corrected_data = corrected.model_dump(mode="json")
    rules = check_rules(collect_facts(corrected_data), cells)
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
        corrected_data, source, report_path, facts=facts, corrections=corrections,
        cells=cells, claims=claims, factual=factual,
        analysis=analysis, rules=rules, disclosures=disclosures, notes=notes,
    )
    findings = [
        *(item for key, item in factual.items() if key not in corrections),
        *(analysis[claim.id] for claim in claims if claim.kind != "amount"),
        *(finding for _, _, finding in rules),
        *(finding for _, finding in disclosures.values()),
    ]
    return AuditReport(
        corrected, markdown, len(corrections),
        sum(item.status == "difference" for item in findings),
        sum(item.status == "review" for item in findings),
        notes,
    )


def _publish(reader_path: Path, original: bytes, report_path: Path, audit: AuditReport) -> None:
    """Commit the checked result under the same lock as the reader's export."""
    reader_path = reader_path.resolve()
    with result_lock(reader_path), ExitStack() as staged:
        if reader_path.read_bytes() != original:
            raise ValueError("审计期间目标 JSON 已被改写，请对该输出路径重新运行")
        report = staged.enter_context(stage_file(report_path, audit.markdown.encode("utf-8"), mode=0o600))
        if not audit.corrected:
            report.replace(report_path)
            return

        result = staged.enter_context(stage_file(reader_path, result_bytes(audit.reader)))
        previous_report = None
        if report_path.exists():
            previous_report = staged.enter_context(stage_file(report_path, report_path.read_bytes()))
        try:
            report.replace(report_path)
            result.replace(reader_path)
        except BaseException:
            if not report.exists() and result.exists():
                if previous_report is None:
                    report_path.unlink(missing_ok=True)
                else:
                    previous_report.replace(report_path)
            raise


def audit_after_export(state: ReaderState, *, taxonomy: Taxonomy) -> dict:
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
        if not options.output_path and not reader_path.exists():
            write_result(result, reader_path)
        original = reader_path.read_bytes()
        reader = ReaderResult.model_validate_json(original)
        if reader.run_id != result.run_id:
            raise ValueError("导出的 JSON 运行编号与本次原件记录不同")
        reader = reader.model_copy(update={"pipeline": result.pipeline})
        if isinstance(source, SecHtmlSource):
            source = source.snapshot(Path("out/finreporting") / result.run_id / "original")
        # A retry can see this run's corrected output after the first publication.
        # Use the pre-audit graph result to reconstruct the same change record in that case.
        audit = run_auditor(reader if reader == result else result, source, report_path, taxonomy)
        if reader != result and reader != audit.reader:
            raise ValueError("当前 JSON 与本次导出的结果或已核实的修正不一致")
        _publish(reader_path, original, report_path, audit)
    except Exception as exc:
        return {"audit": AuditOutcome("failed", f"{type(exc).__name__}: {str(exc)[:260]}", reader_path)}
    status = "partial" if audit.notes else "completed"
    message = f"JSON 已修正 {audit.corrected} 条事实，有差异 {audit.differences} 项，待复核 {audit.review} 项"
    if audit.notes:
        message += f"。{audit.notes[0]}"
    outcome = {"audit": AuditOutcome(status, message, reader_path, report_path)}
    if audit.corrected:
        outcome.update(
            result=audit.reader, status=audit.reader.status,
            facts=audit.reader.report.all_facts, document=audit.reader.report.document,
            issues=audit.reader.issues, coverage=audit.reader.metrics.coverage,
            stats={key: getattr(audit.reader.metrics, key, value) for key, value in state.get("stats", {}).items()},
        )
    return outcome
