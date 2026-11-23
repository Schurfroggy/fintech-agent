"""Conversational front-end: a LangChain agent that talks to the loaded report.

Design constraints (these are the point, not decoration):

* Numbers are **always** printed from ``FinancialFact`` objects, never generated
  by the model. Tools return text that already contains the formatted values.
* The agent may only *read*, plus one narrowly-scoped write (manual mapping)
  which the system prompt requires it to confirm with the user first.
* Conversation state is kept across turns, so "那去年呢？" works.
* With no API key the shell falls back to deterministic commands.
"""

from __future__ import annotations

from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool as lc_tool

from .config import Settings
from .models import ReaderResult, StatementType

def default_model(settings: Settings):
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.deepseek_api_key,
        base_url=settings.llm_base_url,
        temperature=0.0,
        max_tokens=settings.llm_max_tokens,
        timeout=settings.llm_timeout_s,
    )


SYSTEM = """\
You are the assistant inside a financial-report reader. The user has loaded one
filing; the extraction is already done and is the single source of truth.

Absolute rules:
- Numbers, periods, pages and evidence MUST come from tool results. Never compute
  ratios, never round, never recall figures from memory.
- If a figure is not in the extraction, say so and offer the closest tool.
- You cannot give audit opinions or judge whether numbers are correct; that is
  another system's job. You can only describe what was extracted and where.
- Before changing anything (mapping a label, exporting), ask the user to confirm
  in one short sentence and stop. Only call the write tool after they say yes.
- If no document is loaded, or the user names another company, call
  read_sec_filing(symbol) first. Never invent a company or a period.
- After reading a filing, summarise what is now loaded (company, periods, counts)
  before answering anything else.
- Reply in the user's language, briefly. Cite fact ids when you quote a number.
"""

_ALIASES = {
    "bs": StatementType.BALANCE_SHEET,
    "balance": StatementType.BALANCE_SHEET,
    "balance_sheet": StatementType.BALANCE_SHEET,
    "is": StatementType.INCOME_STATEMENT,
    "income": StatementType.INCOME_STATEMENT,
    "income_statement": StatementType.INCOME_STATEMENT,
    "cf": StatementType.CASH_FLOW_STATEMENT,
    "cash": StatementType.CASH_FLOW_STATEMENT,
    "cash_flow": StatementType.CASH_FLOW_STATEMENT,
    "cash_flow_statement": StatementType.CASH_FLOW_STATEMENT,
}


class ChatAgent:
    def __init__(
        self,
        settings: Settings,
        get_result: Callable[[], ReaderResult | None],
        set_result: Callable[[ReaderResult], None],
        *,
        model: Any | None = None,
        console=None,
    ) -> None:
        from langchain.agents import create_agent

        self.settings = settings
        self._get = get_result
        self._set = set_result
        self.console = console
        self._can_fetch = True
        self.history: list = []
        self.agent = create_agent(
            model or default_model(settings),
            tools=self.build_tools(),
            system_prompt=SYSTEM,
        )

    # ------------------------------------------------------------------- public
    def ask(self, text: str) -> str:
        if self._get() is None and not self._can_fetch:
            return "还没有加载文件：先用 `open <file>`，或告诉我公司代码。"
        self.history.append(HumanMessage(content=text))
        out = self.agent.invoke({"messages": self.history}, config={"recursion_limit": 12})
        self.history = list(out["messages"])
        answer = ""
        for message in self.history:
            if isinstance(message, AIMessage) and isinstance(message.content, str) and message.content.strip():
                answer = message.content
        return answer or "(没有可展示的回答)"

    # -------------------------------------------------------------------- tools
    def build_tools(self) -> list:
        @lc_tool
        def read_sec_filing(symbol: str) -> str:
            """Read a US 10-K for a ticker via the FinReporting extractor and load it.

            This is the only way to obtain a document inside a conversation: use it
            when nothing is loaded, or when the user asks about a different company.
            Returns a one-line summary of what was loaded.
            """
            from .graph.builder import run_reader
            from .graph.state import RunOptions

            ticker = symbol.strip().upper()
            state = run_reader(
                ticker,
                options=RunOptions(symbol=ticker),
                settings=self.settings,
            )
            result = state.get("result")
            if result is None:
                return f"could not read {ticker}: no result produced"
            self._set(result)
            counts = ", ".join(f"{s.statement.value}={len(s.facts)}" for s in result.report.statements)
            return (
                f"loaded {ticker}: company={result.report.company_name} "
                f"periods={[p.label for p in result.report.periods]} status={result.status.value} "
                f"facts: {counts}; issues={len(result.issues)}"
            )

        @lc_tool
        def document_info() -> str:
            """Company, period, file, status, statement counts and extraction issues count."""
            r = self._require()
            d = r.report.document
            return (
                f"file={d.file} company={r.report.company_name} periods={[p.label for p in r.report.periods]} "
                f"status={r.status.value} statements="
                + ", ".join(f"{s.statement.value}:{len(s.facts)}" for s in r.report.statements)
                + f" issues={len(r.issues)} open_review={len([x for x in r.review_queue if x.status == 'open'])}"
            )

        @lc_tool
        def show_statement(statement: str, period: str = "") -> str:
            """List every fact of one statement (bs|is|cf) for one period (e.g. FY2025 or 2025-12-31).

            Leave period empty to get both periods. Returns label, canonical name, value, unit, page.
            """
            r = self._require()
            key = _ALIASES.get(statement.lower().strip())
            st = r.report.statement(key) if key else None
            if st is None:
                return f"no such statement: {statement}. Use bs, is or cf."
            lines = [f"{st.statement.value} ({st.currency or '?'}, scale {st.scale:,}) period={st.periods[0].label if st.periods else '?'}"]
            for f in st.facts:
                if period and period not in (f.period_label or "") and period not in str(f.period_end):
                    continue
                lines.append(
                    f"- {f.original_name} | {f.canonical_name or 'unmapped'} | {_fmt(f.value)} | "
                    f"{f.unit} | {f.period_label or f.period_end} | p{f.source.page or '-'} | {f.fact_id}"
                )
            return "\n".join(lines[:120])

        @lc_tool
        def find_facts(query: str) -> str:
            """Search facts by label or canonical name (case-insensitive substring)."""
            r = self._require()
            needle = query.lower()
            hits = [
                f
                for f in r.report.all_facts
                if needle in f.original_name.lower() or needle in (f.canonical_name or "").replace("_", " ").lower()
            ]
            if not hits:
                return f"no fact matches {query!r}"
            return "\n".join(
                f"- {f.original_name} | {f.canonical_name or 'unmapped'} | {_fmt(f.value)} | "
                f"{f.period_label or f.period_end} | p{f.source.page or '-'} | {f.fact_id}"
                for f in hits[:40]
            )

        @lc_tool
        def get_fact(fact_id: str) -> str:
            """Full detail of one fact: value, raw text, scale, period, evidence, mapping basis."""
            r = self._require()
            fact = next((f for f in r.report.all_facts if f.fact_id == fact_id), None)
            if fact is None:
                return f"no fact with id {fact_id}"
            ev = fact.evidence[0]
            return (
                f"{fact.original_name} ({fact.fact_id})\n"
                f"canonical={fact.canonical_name or 'unmapped'} method={fact.mapping_method.value} "
                f"confidence={fact.mapping_confidence:.2f}\n"
                f"value={_fmt(fact.value)} {fact.currency or ''} raw='{fact.raw_value_text}' scale={fact.scale:,} "
                f"status={fact.value_status.value}\n"
                f"period={fact.period_type.value} {fact.period_start or ''}..{fact.period_end}\n"
                f"evidence: p{ev.location.page} row={ev.location.row_index} text='{ev.original_text}' parser={ev.parser}"
            )

        @lc_tool
        def list_issues(severity: str = "") -> str:
            """List extraction issues, optionally filtered to error | warning | info."""
            r = self._require()
            issues = [i for i in r.issues if not severity or i.severity.value == severity.lower()]
            if not issues:
                return "no issues"
            return "\n".join(f"- {i.issue_id} [{i.severity.value}] {i.code}: {i.message[:160]}" for i in issues[:40])

        @lc_tool
        def list_review_items() -> str:
            """Open human-review items: id, reason, question, related fact."""
            r = self._require()
            items = [x for x in r.review_queue if x.status == "open"]
            if not items:
                return "review queue is empty"
            return "\n".join(
                f"- {x.review_id} [{x.reason.value}] {x.question[:160]} candidates={x.candidates[:4]} fact={x.fact_id}"
                for x in items[:30]
            )

        @lc_tool
        def resolve_mapping(review_id: str, canonical_name: str, confirmed: bool = False) -> str:
            """Map one unmapped fact to a canonical concept and close its review item.

            Only call after the user explicitly confirms. ``confirmed`` must be true.
            """
            if not confirmed:
                return "not applied: ask the user to confirm first, then call with confirmed=true"
            r = self._require()
            item = next((x for x in r.review_queue if x.review_id == review_id), None)
            if item is None or item.fact_id is None:
                return f"cannot resolve {review_id}: no such review item with a fact"
            fact = next((f for f in r.report.all_facts if f.fact_id == item.fact_id), None)
            if fact is None:
                return "fact no longer present"
            concept = self._taxonomy().get(canonical_name)
            if concept is None:
                return f"{canonical_name} is not in the canonical taxonomy"
            if concept.statement is not fact.statement:
                return f"{canonical_name} belongs to {concept.statement.value}, fact is in {fact.statement.value}"
            from .repl import _apply_manual_mapping

            self._set(_apply_manual_mapping(r, fact.fact_id, concept.name, review_id))
            return f"mapped '{fact.original_name}' -> {concept.name}; review item {review_id} resolved"

        @lc_tool
        def export_result(path: str = "out/report.json") -> str:
            """Write the current ReaderResult JSON. Only call after the user confirms."""
            from .export.json_export import write_result

            r = self._require()
            write_result(r, path)
            return f"wrote {path}"

        return [
            read_sec_filing,
            document_info,
            show_statement,
            find_facts,
            get_fact,
            list_issues,
            list_review_items,
            resolve_mapping,
            export_result,
        ]

    # ------------------------------------------------------------------ helpers
    def _require(self) -> ReaderResult:
        r = self._get()
        if r is None:
            raise RuntimeError("no document loaded")
        return r

    def _taxonomy(self):
        from .concepts import load_taxonomy

        return load_taxonomy()


def _fmt(value) -> str:  # noqa: ANN001
    if value is None:
        return "null"
    return f"{value:,}"


__all__ = ["ChatAgent", "SYSTEM"]
