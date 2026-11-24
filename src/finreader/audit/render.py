"""Render validated findings and source references into the Markdown report."""

from __future__ import annotations

import os
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from ..filing_source import PdfSource, SecHtmlSource
from .checks import STATEMENTS, fact_label
from .models import Cell, Claim, Evidence, Finding

if TYPE_CHECKING:
    from .corrections import FactCorrection

_STATUS = {"verified": "核验一致", "difference": "有差异", "review": "待复核"}


def _text(value) -> str:
    text = " ".join(str(value).split())
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\|*_\[\]\x60])", r"\\\1", text)


def _code(value: object) -> str:
    safe = " ".join(str(value).split()).replace("`", "′").replace("|", r"\|")
    return f"`{safe}`"


def _amount(value: Decimal | None, unit: str, currency: str | None) -> str:
    if value is None:
        return "缺少值"
    units = {"currency": "元" if currency == "CNY" else currency or "币种待确认",
             "per_share": "元/股" if currency == "CNY" else f"{currency or '披露币种'}/股",
             "shares": "股", "pure": ""}
    return f"{value:,f} {units.get(unit, unit)}".strip()


class Footnotes:
    def __init__(self, source: PdfSource | SecHtmlSource, report_path: Path):
        self.relative = quote(os.path.relpath(source.path, report_path.parent), safe="/")
        self.sec_html = isinstance(source, SecHtmlSource)
        self.refs: dict[str, int] = {}
        self.entries: list[Evidence] = []

    def marker(self, evidence: tuple[Evidence, ...]) -> str:
        markers = []
        for ref in dict.fromkeys(evidence):
            if ref.id not in self.refs:
                self.entries.append(ref)
                self.refs[ref.id] = len(self.entries)
            markers.append(f"[^{self.refs[ref.id]}]")
        return "".join(markers)

    def definitions(self) -> list[str]:
        output = []
        for number, ref in enumerate(self.entries, start=1):
            section = f"，{_text(ref.section)}" if ref.section else ""
            column = f"，{_text(ref.column)}列" if ref.column else ""
            if self.sec_html:
                fragment = f"#{quote(ref.anchor, safe='')}" if ref.anchor else ""
                location = f"[SEC 10-K 原文]({self.relative}{fragment})"
                if not ref.column:
                    location += f"，HTML 分段 {ref.page}，提取行 {ref.line}"
                unit = f"，单位 {_text(ref.unit_label)}" if ref.unit_label else ""
                output.append(f"[^{number}]: {location}{section}{column}{unit}。{_text(ref.text[:300])}")
                continue
            link = f"[原年报第 {ref.page} 页]({self.relative}#page={ref.page})"
            header = ""
            if ref.header_page and ref.header_page != ref.page:
                header = f"，[列标题在第 {ref.header_page} 页]({self.relative}#page={ref.header_page})"
            unit = f"，单位 {_text(ref.unit_label)}" if ref.unit_label else ""
            if ref.unit_page and ref.unit_page not in {ref.page, ref.header_page}:
                unit += f"[见第 {ref.unit_page} 页]({self.relative}#page={ref.unit_page})"
            output.append(f"[^{number}]: {link}，提取行 {ref.line}{section}{column}{header}{unit}。{_text(ref.text[:300])}")
        return output


def _claim_line(claim: Claim, finding: Finding, fact: dict | None, cell: Cell | None, footnotes: Footnotes) -> str:
    mark = footnotes.marker(finding.evidence)
    if claim.kind == "narrative":
        if finding.status == "verified":
            return f"- {_text(claim.text)}{mark}"
        return f"- 待复核的文字主张「{_text(claim.text)}」{mark}。{_text(finding.reason)}"

    name = _text(fact_label(fact))
    if finding.status == "review" or finding.disclosed is None or cell is None:
        return f"- {name}{'同比' if claim.kind == 'growth' else ''}待复核{mark}。{_text(finding.reason)}"
    if claim.kind == "growth":
        label = f"{cell.year} 年{name}同比变动 {finding.disclosed:f}%"
    else:
        value = _amount(finding.disclosed, cell.unit, cell.currency)
        label = f"{cell.year} 年{name}为 {value}"
    note = "，原草稿差异见下方复核清单" if finding.status == "difference" else ""
    return f"- {label}{mark}{note}。"


def render_analysis(
    reader: dict,
    source: PdfSource | SecHtmlSource,
    report_path: Path,
    *,
    facts: dict[str, dict],
    corrections: dict[str, FactCorrection],
    cells: dict[str, Cell],
    claims: list[Claim],
    factual: dict[str, Finding],
    analysis: dict[str, Finding],
    rules: list[tuple[str, str, Finding]],
    disclosures: dict[str, tuple[str, Finding]],
    notes: list[str],
) -> str:
    company = reader["report"].get("company_name") or "财报"
    footnotes = Footnotes(source, report_path)
    source_label = "本次读取配对的 SEC 10-K HTML" if footnotes.sec_html else "本次读取的原始 PDF"
    identifier = (
        f"SEC 申报编号 {_code(source.accession)}"
        if isinstance(source, SecHtmlSource)
        else f"公告编号 {_text(source.announcement_id or '本地原件未提供')}"
    )
    lines = [
        f"# {_text(company)}财务分析与复核",
        "",
        f"- Reader 运行编号 {_code(reader['run_id'])}",
        f"- [{source_label}]({footnotes.relative})",
        f"- 原件 SHA-256 {_code(source.sha256)}",
        f"- {identifier}",
        f"- Reader 状态 {_code(reader['status'])}",
    ]
    if source.filing_date:
        lines.append(f"- 披露日 {_text(source.filing_date)}")
    if source.url:
        label = "SEC 披露的原始 10-K" if footnotes.sec_html else "披露页面的原始 PDF"
        lines.append(f"- [{label}]({quote(source.url, safe=':/?&=%')})")
    if notes:
        lines.extend(["", "## 运行状态", ""] + [f"- {_text(note)}" for note in notes])

    lines.extend(["", "## 分析报告", ""])
    for statement, title in STATEMENTS.items():
        lines.extend([f"### {title}", ""])
        matching = [claim for claim in claims if claim.fact_id and facts[claim.fact_id]["statement"] == statement]
        for claim in matching:
            lines.append(_claim_line(claim, analysis[claim.id], facts[claim.fact_id], cells.get(claim.fact_id), footnotes))
        if not matching:
            lines.append("- 缺少可纳入草稿的本期数据。")
        lines.append("")
    narrative = [claim for claim in claims if claim.kind == "narrative"]
    if narrative:
        lines.extend(["### 经营披露", ""])
        lines.extend(_claim_line(claim, analysis[claim.id], None, None, footnotes) for claim in narrative)
        lines.append("")

    counts = Counter(item.status for item in factual.values())
    lines.extend([
        "## ReaderResult 复核",
        "",
        f"共 {len(facts)} 条事实。核验一致 {counts['verified']} 条，已修正 {len(corrections)} 条，"
        f"有差异 {counts['difference'] - len(corrections)} 条，待复核 {counts['review']} 条。",
        "",
        "| 事实 ID | 科目 | 抽取值 | 原件值 | 差额 | 复核结果 |",
        "| --- | --- | --- | --- | --- | --- |",
    ])
    for key, fact in facts.items():
        finding = factual[key]
        cell = cells.get(key)
        original = _amount(finding.original, fact.get("unit"), fact.get("currency"))
        observed = _amount(finding.disclosed, cell.unit, cell.currency) if cell else "待确认"
        delta = f"{finding.difference:,f}" if finding.difference is not None else "—"
        mark = footnotes.marker(finding.evidence)
        status = "已修正" if key in corrections else _STATUS[finding.status]
        lines.append(
            f"| {_code(key)} | {_text(fact_label(fact))} | {_text(original)} | {_text(observed)} | "
            f"{delta} | {status}。{_text(finding.reason)}{mark} |"
        )

    if corrections:
        lines.extend([
            "", "## ReaderResult JSON 修正记录", "",
            "| 事实 ID | 科目 | 字段 | 原值 | 修正值 | 证据 |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for key, correction in corrections.items():
            mark = footnotes.marker((cells[key].evidence,))
            for field, (old, new) in correction.changes.items():
                before = _code("null" if old is None else old)
                after = _code("null" if new is None else new)
                lines.append(
                    f"| {_code(key)} | {_text(fact_label(facts[key]))} | {_code(field)} | "
                    f"{before} | {after} | {mark} |"
                )

    lines.extend(["", "## 三表勾稽（回写后）", ""])
    for code, title, finding in rules:
        mark = footnotes.marker(finding.evidence)
        lines.append(f"- `{code}` {title}{mark}。{_STATUS[finding.status]}，{_text(finding.reason)}。")

    lines.extend(["", "## 草稿复核", ""])
    for claim in claims:
        finding = analysis[claim.id]
        name = fact_label(facts[claim.fact_id]) if claim.fact_id else claim.text
        values = ""
        if finding.status == "difference" and finding.disclosed is not None:
            original = f"{finding.original:,f}" if finding.original is not None else "缺失"
            units = "%" if claim.kind == "growth" else "（基础单位）"
            values = f" 草稿 {original}{units}，复核值 {finding.disclosed:,f}{units}。"
        mark = footnotes.marker(finding.evidence)
        kind = "同比" if claim.kind == "growth" else ""
        lines.append(f"- `{claim.id}` {_text(name)}{kind}{mark}。{_STATUS[finding.status]}，{_text(finding.reason)}。{values}")

    if disclosures:
        lines.extend(["", "## 原年报文字与表格对照", ""])
        for name, finding in disclosures.values():
            mark = footnotes.marker(finding.evidence)
            lines.append(f"- {_text(name)}{mark}。{_STATUS[finding.status]}，文字值 {finding.original:,f}，表格值 {finding.disclosed:,f}。")

    if footnotes.entries:
        lines.extend(["", "## 原件证据", ""])
        lines.extend(footnotes.definitions())
    return "\n".join(lines) + "\n"
