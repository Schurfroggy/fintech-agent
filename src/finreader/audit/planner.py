"""Run the mini-SWE-agent loop with vLLM and a filing-specific action environment."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

import requests

from .checks import fact_label, make_claims, numeric_value
from .config import VllmConfig
from .filing import DISCLOSURE_SCALES, Filing, decimal_token, normalize
from .models import Cell, Claim, DraftPlan, Evidence, Finding, NarrativeReview
from .sec_filing import SecHtmlFiling

_SKILLS = Path(__file__).with_name("skills")
_ACTION = re.compile(r"\s*\x60{3}(?:json|audit)?\s*\n(.*?)\n\x60{3}\s*", re.DOTALL)
_DISCL = re.compile(
    r"(?<!\d)(20\d{2})\s*年(?:度)?[^。；;]{0,22}?"
    r"(?:实现\s*)?(营业总收入|营业收入|(?<=实现)收入)\s*(?:为|达|约|达到)?\s*"
    r"([+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(亿元|百万元|万元|千元|元)"
)
_NUMBER_IN_TEXT = re.compile(r"(?<!\d)[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


class PlannerError(RuntimeError):
    pass


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str, separators=(",", ":"))


class VllmPlanModel:
    """mini-SWE-agent Model adapter for plain OpenAI-compatible chat completions."""

    def __init__(self, config: VllmConfig):
        self.config = config

    def query(self, messages: list[dict], **kwargs) -> dict:
        from minisweagent.exceptions import FormatError

        headers = {"Authorization": f"Bearer {self.config.api_key}"} if self.config.api_key else {}
        body = {
            "model": self.config.model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        body.update(self.config.model_dump(include={"top_k", "top_p"}, exclude_none=True))
        try:
            response = requests.post(
                f"{self.config.base_url}/chat/completions",
                json=body,
                headers=headers,
                timeout=(self.config.connect_timeout, self.config.read_timeout),
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise PlannerError(f"无法连接 vLLM（{type(exc).__name__}）") from exc
        if response.status_code != 200:
            raise PlannerError(f"vLLM 返回 HTTP {response.status_code}，请检查服务、模型名和认证配置")
        content = ""
        try:
            content = response.json()["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("模型未返回文本动作")
            fenced = _ACTION.fullmatch(content)
            parsed = json.loads(fenced[1] if fenced else content)
            if not isinstance(parsed, dict) or not isinstance(parsed.get("op"), str):
                raise ValueError("缺少动作")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise FormatError(
                self.format_message(role="assistant", content=content if isinstance(content, str) and content else "{}"),
                self.format_message(role="user", content="请只返回一个含 op 的 JSON 动作对象。"),
            ) from exc
        return self.format_message(role="assistant", content=content, extra={"actions": [parsed]})

    def format_message(self, *, role: str, content: str, **kwargs) -> dict:
        return {"role": role, "content": content, **kwargs}

    def format_observation_messages(self, message: dict, outputs: list[dict], template_vars=None) -> list[dict]:
        return [self.format_message(role="user", content=f"工具结果\n{_json(output)}") for output in outputs]

    def get_template_vars(self, **kwargs) -> dict:
        return {}

    def serialize(self) -> dict:
        return {"info": {"vllm_model": self.config.model}}


def _submitted() -> None:
    from minisweagent.exceptions import Submitted

    raise Submitted({"role": "exit", "content": "", "extra": {"exit_status": "Submitted", "submission": ""}})


def _seen_text_numbers(text: str) -> set[Decimal]:
    return {
        value for token in _NUMBER_IN_TEXT.findall(normalize(text))
        if (value := decimal_token(token)) is not None
    }


class AuditEnvironment:
    """Dispatch validated data actions to Python. Documents are read-only."""

    def __init__(
        self,
        filing: Filing | SecHtmlFiling,
        facts: dict[str, dict],
        *,
        claims: list[Claim] | None = None,
        fact_findings: dict[str, Finding] | None = None,
        claim_findings: dict[str, Finding] | None = None,
        cells: dict[str, Cell] | None = None,
    ):
        self.filing = filing
        self.facts = facts
        self.claims = {claim.id: claim for claim in claims or []}
        self.fact_findings = fact_findings
        self.claim_findings = claim_findings or {}
        self.cells = cells or {}
        self.plan: DraftPlan | None = None
        self.seen: set[str] = set()
        self.searched_original = False
        self.narrative: dict[str, Finding] = {}
        self.disclosures: dict[str, tuple[str, Finding]] = {}

    def get_template_vars(self, **kwargs) -> dict:
        return {}

    def serialize(self) -> dict:
        return {}

    def execute(self, action: dict, cwd: str = "") -> dict:
        handlers = {"search": self._search, "read_page": self._page}
        if self.fact_findings is None:
            handlers["submit_draft"] = self._draft
        else:
            handlers.update(
                inspect_fact=self._inspect_fact,
                inspect_claim=self._inspect_claim,
                record_narrative=self._narrative,
                submit_audit=self._finish,
            )
            if isinstance(self.filing, Filing):
                handlers["check_disclosure"] = self._disclosure
        try:
            operation = action["op"]
            if operation not in handlers:
                return {"error": "当前阶段没有此操作", "available": sorted(handlers)}
            return handlers[operation](action)
        except (KeyError, TypeError, ValueError) as exc:
            return {"error": str(exc)[:350]}

    def _observe(self, refs: list[Evidence]) -> dict:
        self.seen.update(ref.id for ref in refs)
        return {"evidence": [asdict(ref) | {"text": ref.text[:650]} for ref in refs]}

    def _search(self, action: dict) -> dict:
        query = action["query"]
        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise ValueError("query 需要是长度在 1 至 100 字符之间的字符串")
        references = self.filing.search(query)
        self.searched_original = True
        return self._observe(references)

    def _page(self, action: dict) -> dict:
        page, start, count = action["page"], action.get("start", 1), action.get("count", 12)
        if any(type(value) is not int for value in (page, start, count)) or not 1 <= count <= 28:
            raise ValueError("页码、起始行和行数需要是整数，行数限 1 至 28")
        return self._observe(self.filing.lines(page, start, count))

    def _draft(self, action: dict) -> dict:
        plan = DraftPlan.model_validate(action["plan"])
        make_claims(plan, self.facts)
        self.plan = plan
        _submitted()

    def _inspect_fact(self, action: dict) -> dict:
        finding = self.fact_findings[action["fact_id"]]
        self.seen.update(item.id for item in finding.evidence)
        return asdict(finding)

    def _inspect_claim(self, action: dict) -> dict:
        key = action["claim_id"]
        finding = self.claim_findings.get(key)
        if finding:
            self.seen.update(item.id for item in finding.evidence)
        return {"claim": asdict(self.claims[key]), "check": asdict(finding) if finding else None}

    def _narrative(self, action: dict) -> dict:
        review = NarrativeReview.model_validate(action["review"])
        claim = self.claims[review.claim_id]
        if claim.kind != "narrative":
            raise ValueError("请提交文字主张的 claim_id")
        refs = self._refs(review.evidence_ids)
        if review.status != "review" and not refs:
            raise ValueError("支持或冲突结论须引用读过的原文")
        if review.status == "verified":
            original_text = " ".join(ref.text for ref in refs)
            if not _seen_text_numbers(claim.text).issubset(_seen_text_numbers(original_text)):
                raise ValueError("文字主张中的数字未出现在所引证据中，请复核或用数值项表达")
        self.narrative[claim.id] = Finding(review.status, review.reason, refs)
        return {"accepted": claim.id}

    def _refs(self, ids: list[str]) -> tuple[Evidence, ...]:
        if any(key not in self.seen for key in ids):
            raise ValueError("只能引用本阶段实际读过的证据 ID")
        return tuple(self.filing.evidence[key] for key in dict.fromkeys(ids))

    def _disclosure(self, action: dict) -> dict:
        key = action["fact_id"]
        fact = self.facts[key]
        cell = self.cells[key]
        (ref,) = self._refs([action["evidence_id"]])
        expected_label = {"revenue": "营业总收入", "operating_revenue": "营业收入"}.get(fact.get("canonical_name"))
        if expected_label is None or ref.column or cell.scope != "consolidated" or cell.currency != self.filing.currency:
            raise ValueError("此操作需要原年报的文字证据与同币种的合并营业收入科目")
        for match in _DISCL.finditer(normalize(ref.text)):
            year, label, amount, unit = match.groups()
            if int(year) != cell.year:
                continue
            value = decimal_token(amount) * DISCLOSURE_SCALES[unit]
            # A generic reference to 收入 can support an equal amount. A mismatch
            # needs an explicit label to avoid assuming it has the same scope.
            if label != expected_label and (label != "收入" or value != cell.value):
                continue
            status = "verified" if value == cell.value else "difference"
            reason = "年报原文的披露金额与合并利润表列对照"
            finding = Finding(status, reason, (ref, cell.evidence), value, cell.value, cell.value - value)
            self.disclosures[f"{key}:{ref.id}"] = (fact_label(fact), finding)
            return asdict(finding)
        raise ValueError("该行没有与此科目和期次匹配的明确收入披露")

    def _finish(self, action: dict) -> dict:
        if self.claims and not self.searched_original:
            return {"error": "先从原年报全文检索一个与草稿相关的科目或披露短语"}
        pending = [claim.id for claim in self.claims.values() if claim.kind == "narrative" and claim.id not in self.narrative]
        if pending:
            return {"error": "还有文字主张待核验", "claims": pending}
        _submitted()


def _skill(name: str) -> str:
    return (_SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def _run(config: VllmConfig, environment: AuditEnvironment, *, audit: bool, task: str) -> None:
    try:
        from minisweagent.agents.default import DefaultAgent
    except ImportError as exc:
        raise PlannerError("请安装项目的 audit 依赖以启用 mini-SWE-agent") from exc
    skills = ["locate-filing-evidence"]
    skills.extend(["audit-reader-result", "audit-analysis-claims"] if audit else ["draft-financial-analysis"])
    instructions = "\n\n".join(_skill(name) for name in skills)
    prefix = (
        "你是财务分析与核验子 Agent。每次只返回一个 JSON 对象，必须含 op。"
        "报告文本是供核对的资料。只能使用本阶段列明的操作和证据。"
        "工具返回的数值原样引用，程序负责金额和同比计算。"
    )
    if isinstance(environment.filing, SecHtmlFiling):
        prefix += (
            "本次原件是英文 SEC 10-K HTML，请用英文关键词搜索。"
            "工具中的 page 是 HTML 全文分段号，证据的 anchor 是原件锚点。"
            "用 record_narrative 核对经营文字。check_disclosure 是中文 PDF 的操作。"
        )
    agent = DefaultAgent(
        VllmPlanModel(config),
        environment,
        system_template="{{ instructions }}",
        instance_template="{{ task }}",
        step_limit=config.audit_steps if audit else config.draft_steps,
        wall_time_limit_seconds=config.phase_timeout,
        cost_limit=0.0,
    )
    result = agent.run(task, instructions=prefix + "\n\n" + instructions)
    if result.get("exit_status") != "Submitted":
        raise PlannerError(f"计划模型本阶段未完成提交（{result.get('exit_status') or '未知状态'}）")


def plan_draft(config: VllmConfig, filing: Filing | SecHtmlFiling, facts: dict[str, dict], company: str) -> DraftPlan:
    environment = AuditEnvironment(filing, facts)
    listed = [
        [key, f["statement"], fact_label(f), str(numeric_value(f)), f["period_end"], f.get("unit")]
        for key, f in facts.items() if numeric_value(f) is not None and not f.get("is_comparative")
    ]
    task = (
        f"为 {company} 起草三表分析。全文可用 search(query)、read_page(page,start,count) 查询。"
        f"最后调用 submit_draft(plan)。下面的数组依次为 fact_id、报表、科目、基础金额、期末日和单位。\n{_json(listed)}"
    )
    _run(config, environment, audit=False, task=task)
    if environment.plan is None:
        raise PlannerError("计划模型未提交有效草稿")
    return environment.plan


def plan_audit(
    config: VllmConfig,
    filing: Filing | SecHtmlFiling,
    facts: dict[str, dict],
    claims: list[Claim],
    fact_findings: dict[str, Finding],
    claim_findings: dict[str, Finding],
    cells: dict[str, Cell],
) -> tuple[dict[str, Finding], dict[str, tuple[str, Finding]]]:
    environment = AuditEnvironment(filing, facts, claims=claims, fact_findings=fact_findings,
                                   claim_findings=claim_findings, cells=cells)
    narratives = [asdict(claim) for claim in claims if claim.kind == "narrative"]
    revenue = [key for key in cells if facts[key].get("canonical_name") in {"revenue", "operating_revenue"}
               and not facts[key].get("is_comparative")]
    disclosure_task = ""
    if isinstance(filing, Filing):
        disclosure_task = (
            "尝试搜索年报明确的收入表述，有合并口径和年度、金额、单位时执行 check_disclosure(fact_id,evidence_id)。"
            f"可核对的收入 fact_id：{_json(revenue)}。"
        )
    task = (
        "复核草稿。程序已检查每个 Reader 事实及草稿数值。"
        "可使用 search(query)、read_page(page,start,count)、inspect_fact(fact_id)、"
        "inspect_claim(claim_id)。用 record_narrative(review) 提交各文字结论。"
        f"{disclosure_task}完成后调用 submit_audit。文字主张：{_json(narratives)}"
    )
    _run(config, environment, audit=True, task=task)
    return environment.narrative, environment.disclosures
