"""Interactive terminal session: ``finreader chat``.

Deterministic by default — every command works offline. The optional ``ask``
command routes through the LLM but only to *select* facts; numbers are always
printed from our own data, never from the model.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Iterator

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from .config import Settings
from .export.json_export import write_result
from .graph.builder import build_deps, run_reader
from .graph.state import GraphDeps, RunOptions
from .models import MappingMethod, ReaderResult, ReviewReason, Severity, StatementType, ValueStatus

BANNER = (
    "finreader shell — [bold]open <file>[/bold] to read a filing. "
    "Commands via [bold]help[/bold], or just type a question (needs DEEPSEEK_API_KEY)."
)

#: Commands the LLM is allowed to trigger. Read-only on purpose: the router may never
#: open files, mutate mappings, or quit the session.
ROUTABLE = {"statements", "show", "fact", "search", "issues", "review", "status", "export"}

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


@dataclass
class ShellState:
    deps: GraphDeps
    result: ReaderResult | None = None
    path: Path | None = None
    history: list[str] = field(default_factory=list)


class ReaderShell:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        console: Console | None = None,
        deps: GraphDeps | None = None,
    ) -> None:
        self.console = console or Console()
        self.settings = settings or Settings()
        self.state = ShellState(deps=deps or build_deps(self.settings))

    # ------------------------------------------------------------------ public
    def run(self, commands: Iterable[str] | None = None) -> int:
        """Interactive loop. Pass ``commands`` to drive it non-interactively (tests)."""
        self.console.print(BANNER)
        line_iter = iter(commands) if commands is not None else self._stdin_lines()
        for line in line_iter:
            text = line.strip()
            if not text:
                continue
            if text.startswith(":") and len(text) > 1:
                text = text[1:]
            self.state.history.append(text)
            try:
                if not self.handle(text):
                    break
            except SystemExit:
                break
            except Exception as exc:  # noqa: BLE001 - the shell must survive bad input
                self.console.print(f"[red]error:[/] {type(exc).__name__}: {exc}")
        self.console.print("[dim]bye[/]")
        return 0

    @staticmethod
    def _stdin_lines() -> Iterator[str]:
        import readline  # noqa: F401 - gives arrow-key history on macOS

        while True:
            try:
                yield input("finreader> ")
            except EOFError:
                return

    def handle(self, text: str) -> bool:
        """Execute one command. Returns False when the session should end."""
        parts = shlex.split(text)
        if not parts:
            return True
        command, args = parts[0].lower(), parts[1:]
        handler: Callable[[list[str]], bool] | None = getattr(self, f"cmd_{command}", None)
        if handler is None:
            return self._converse(text)
        return handler(args)

    # ------------------------------------------------------- conversational entry
    def _converse(self, text: str) -> bool:
        """Anything that is not a known command goes to the chat agent.

        With the agent available this also works before anything is loaded: the
        agent can call ``read_sec_filing`` to fetch a 10-K itself.
        """
        agent = self._ensure_agent()
        if agent is None:
            hint = "先用 open <file>" if self.state.result is None else "输入 help 查看命令"
            self.console.print(
                f"[yellow]不是命令，且对话 agent 需要 DEEPSEEK_API_KEY[/]（{hint}）。"
            )
            return True
        with self.console.status("[dim]thinking…[/]", spinner="dots"):
            answer = agent.ask(text)
        self.console.print(Panel(Markdown(answer), title="assistant", expand=False, border_style="cyan"))
        return True

    def _ensure_agent(self):
        if not self.state.deps.llm.enabled:
            return None
        if getattr(self, "_agent", None) is None:
            from .chat_agent import ChatAgent

            self._agent = ChatAgent(
                self.settings,
                get_result=lambda: self.state.result,
                set_result=self._set_result,
                console=self.console,
            )
        return self._agent

    def _set_result(self, result) -> None:
        self.state.result = result

    # ----------------------------------------------------------------- commands
    def cmd_help(self, args: list[str]) -> bool:
        table = Table(title="finreader shell commands", show_header=True, header_style="bold")
        table.add_column("command")
        table.add_column("what it does")
        for cmd, desc in [
            ("open <file>", "read a PDF / XBRL and show a summary"),
            ("statements", "list the three statements, periods and currencies"),
            ("show <bs|is|cf> [period]", "print the facts of one statement"),
            ("fact <fact_id|label>", "show one fact with its evidence"),
            ("search <text>", "find facts whose label contains text"),
            ("issues [error|warning|info]", "list extraction issues"),
            ("review", "list open human-review items"),
            ("resolve <review_id> <canonical>", "apply a manual mapping"),
            ("skip <review_id>", "mark a review item skipped"),
            ("<自然语言>", "直接提问，例如“现金流里经营现金流多少？”（需 key，多轮上下文）"),
            ("do <request>", "translate plain English/Chinese into one command (needs a key)"),
            ("ask <question>", "grounded Q&A over the extracted facts (needs a key)"),
            ("export [path]", "write the current ReaderResult JSON"),
            ("status", "show the current run summary"),
            ("quit / exit", "leave the shell"),
        ]:
            table.add_row(cmd, desc)
        self.console.print(table)
        return True

    def cmd_open(self, args: list[str]) -> bool:
        if not args:
            self.console.print("[yellow]usage:[/] open <file>")
            return True
        path = Path(args[0]).expanduser()
        if not path.exists():
            self.console.print(f"[red]not found:[/] {path}")
            return True
        if path.suffix.lower() == ".json":
            from .export.json_export import load_result

            self.state.result = load_result(path)
            self.state.path = path
            self.console.print(f"[green]loaded[/] {path} ({len(self.state.result.report.all_facts)} facts)")
            self.cmd_status([])
            return True
        state = run_reader(
            path,
            options=RunOptions(
                use_llm=self.state.deps.settings.llm_enabled(),
                max_retries=self.settings.max_retries,
                review_mode="auto",
            ),
            checkpointer="none",
            deps=self.state.deps,
        )
        result = state.get("result")
        if result is None:
            self.console.print("[red]no result produced[/]")
            return True
        self.state.result = result
        self.state.path = path
        self.cmd_status([])
        return True

    def cmd_status(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        m = result.metrics
        style = {"success": "green", "partial": "yellow", "failed": "red"}.get(result.status.value, "cyan")
        self.console.print(
            f"[bold]{result.report.document.file}[/bold] · "
            f"[{style}]{result.status.value}[/] · {m.facts_total} facts · "
            f"{m.facts_unmapped} unmapped · {m.issues_error} errors · "
            f"{m.total_duration_ms / 1000:.2f}s · llm calls {result.llm_usage.calls}"
        )
        if result.report.company_name:
            self.console.print(f"company: {result.report.company_name}   periods: {[p.label for p in result.report.periods]}")
        return True

    def cmd_statements(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        table = Table(
            show_header=True, header_style="bold", pad_edge=False, caption="scale applies to currency amounts only"
        )
        for col, width in (
            ("statement", 24),
            ("facts", 5),
            ("mapped", 6),
            ("review", 6),
            ("cur", 4),
            ("periods", 15),
        ):
            table.add_column(col, width=width, no_wrap=True)
        for st in result.report.statements:
            label = st.periods[0].label if st.periods else "—"
            if len(st.periods) > 1:
                label += f" +{len(st.periods) - 1}"
            table.add_row(
                st.statement.value,
                str(len(st.facts)),
                str(sum(1 for f in st.facts if f.canonical_name)),
                str(sum(1 for f in st.facts if f.review_required)),
                st.currency or "?",
                label,
            )
        self.console.print(table)
        self.console.print(f"[dim]unit scale: {result.report.statements[0].scale:,}[/]" if result.report.statements else "")
        return True

    def cmd_show(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        key = args[0].lower() if args else "bs"
        statement = _ALIASES.get(key)
        if statement is None:
            self.console.print("[yellow]usage:[/] show <bs|is|cf> [period]")
            return True
        period = args[1] if len(args) > 1 else None
        st = result.report.statement(statement)
        if st is None:
            self.console.print(f"[yellow]no {statement.value} in this document[/]")
            return True
        table = Table(
            title=f"{statement.value} ({len(st.facts)} facts, {st.currency or '?'}, scale {st.scale:,})",
            show_header=True,
            header_style="bold",
            pad_edge=False,
        )
        table.add_column("label", overflow="ellipsis", ratio=3)
        table.add_column("canonical", overflow="ellipsis", ratio=3)
        table.add_column("value", justify="right", no_wrap=True, ratio=2)
        table.add_column("period", no_wrap=True, width=8)
        table.add_column("p", justify="right", width=2)
        shown = 0
        for f in st.facts:
            if period and period not in (f.period_label or "") and period not in str(f.period_end):
                continue
            value = "" if f.value is None else f"{f.value:,}"
            marker = "" if f.value_status is ValueStatus.PRESENT else f.value_status.value
            table.add_row(
                f.original_name,
                f.canonical_name or "[red]unmapped[/]",
                value + (f" [dim]{marker}[/]" if marker else ""),
                f.period_label or str(f.period_end),
                str(f.source.page or ""),
            )
            shown += 1
        self.console.print(table)
        self.console.print(f"[dim]{shown} shown[/]")
        return True

    def cmd_fact(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        if not args:
            self.console.print("[yellow]usage:[/] fact <fact_id|label>")
            return True
        needle = " ".join(args).lower()
        key = needle.replace(" ", "_")
        matches = [
            f
            for f in result.report.all_facts
            if f.fact_id.lower() == needle
            or needle in f.original_name.lower()
            or (f.canonical_name or "") == key
            or needle in (f.canonical_name or "").replace("_", " ")
        ]
        if not matches:
            self.console.print("[yellow]no matching fact[/]")
            return True
        if len(matches) > 1:
            table = Table(show_header=True, header_style="bold")
            for col in ("fact_id", "statement", "label", "value", "period"):
                table.add_column(col)
            for f in matches[:20]:
                table.add_row(f.fact_id, f.statement.value, f.original_name[:40], str(f.value), f.period_label or "")
            self.console.print(table)
            self.console.print("[dim]narrow it with a fact_id[/]")
            return True
        self._render_fact(matches[0])
        return True

    def _render_fact(self, fact) -> None:
        lines = [
            f"[bold]{fact.original_name}[/bold]  [dim]({fact.fact_id})[/dim]",
            f"canonical: {fact.canonical_name or '[red]unmapped[/red]'}  "
            f"({fact.mapping_method.value}, confidence {fact.mapping_confidence:.2f})",
            f"value: {fact.value if fact.value is not None else 'null'} {fact.currency or ''} "
            f"[dim](raw {fact.raw_value_text} × {fact.scale:,})[/dim]",
            f"status: {fact.value_status.value}  unit: {fact.unit}  "
            f"period: {fact.period_type.value} {fact.period_start or ''}→{fact.period_end}",
            f"scope: {fact.consolidation_scope.value}  review: {fact.review_required}",
            "",
            "[bold]evidence[/bold]",
        ]
        for ev in fact.evidence:
            loc = ev.location
            where = f"p{loc.page}" if loc.page else "—"
            if loc.table_id:
                where += f" · {loc.table_id}"
            if loc.row_index is not None:
                where += f" · row {loc.row_index}"
            lines.append(f"  {where}  [italic]{ev.original_text}[/italic]")
            lines.append(f"  [dim]{ev.parser} → {ev.extraction_method.value}[/dim]")
            if ev.xbrl:
                lines.append(
                    f"  [dim]xbrl {ev.xbrl.concept} ctx={ev.xbrl.context_ref} "
                    f"decimals={ev.xbrl.decimals}[/dim]"
                )
        self.console.print(Panel("\n".join(lines), title=fact.canonical_name or "unmapped", expand=False))

    def cmd_search(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        needle = " ".join(args).lower()
        if not needle:
            self.console.print("[yellow]usage:[/] search <text>")
            return True
        hits = [f for f in result.report.all_facts if needle in f.original_name.lower()]
        table = Table(show_header=True, header_style="bold")
        for col in ("fact_id", "statement", "label", "value", "page"):
            table.add_column(col)
        for f in hits[:30]:
            table.add_row(f.fact_id, f.statement.value, f.original_name[:44], str(f.value), str(f.source.page or ""))
        self.console.print(table)
        self.console.print(f"[dim]{len(hits)} match(es)[/]")
        return True

    def cmd_issues(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        wanted = args[0].lower() if args else None
        issues = [i for i in result.issues if not wanted or i.severity.value == wanted]
        if not issues:
            self.console.print("[green]no issues[/]")
            return True
        table = Table(show_header=True, header_style="bold")
        for col in ("id", "severity", "code", "message"):
            table.add_column(col, overflow="fold")
        for i in issues:
            colour = {"error": "red", "warning": "yellow"}.get(i.severity.value, "dim")
            table.add_row(i.issue_id, f"[{colour}]{i.severity.value}[/]", i.code, i.message[:90])
        self.console.print(table)
        return True

    def cmd_review(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        items = [r for r in result.review_queue if r.status == "open"]
        if not items:
            self.console.print("[green]review queue is empty[/]")
            return True
        for item in items:
            self.console.print(f"\n[bold cyan]{item.review_id}[/] [dim]{item.reason.value}[/]  {item.question}")
            if item.candidates:
                self.console.print(f"  candidates: {', '.join(item.candidates[:5])}")
            if item.fact_id:
                fact = next((f for f in result.report.all_facts if f.fact_id == item.fact_id), None)
                if fact:
                    self.console.print(f"  fact: {fact.fact_id} '{fact.original_name}' = {fact.value} ({fact.period_label})")
        self.console.print("\n[dim]resolve <review_id> <canonical>   skip <review_id>[/]")
        return True

    def cmd_resolve(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        if len(args) < 2:
            self.console.print("[yellow]usage:[/] resolve <review_id> <canonical_name>")
            return True
        review_id, canonical = args[0], args[1]
        item = next((r for r in result.review_queue if r.review_id == review_id), None)
        if item is None:
            self.console.print(f"[yellow]no review item {review_id}[/]")
            return True
        if item.fact_id is None:
            self.console.print("[yellow]this item is not tied to a single fact; edit the JSON instead[/]")
            return True
        concept = self.state.deps.taxonomy.get(canonical)
        if concept is None:
            self.console.print(f"[yellow]'{canonical}' is not in the canonical taxonomy[/]")
            return True
        fact = next((f for f in result.report.all_facts if f.fact_id == item.fact_id), None)
        if fact is None:
            self.console.print("[yellow]fact no longer present[/]")
            return True
        if concept.statement is not fact.statement:
            self.console.print(
                f"[yellow]{canonical} belongs to {concept.statement.value}, "
                f"but the fact is in {fact.statement.value}[/]"
            )
            return True
        self.state.result = _apply_manual_mapping(result, item.fact_id, concept.name, review_id)
        self.console.print(f"[green]mapped[/] {fact.original_name} → [bold]{concept.name}[/] (manual, confidence 1.0)")
        return True

    def cmd_skip(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        if not args:
            self.console.print("[yellow]usage:[/] skip <review_id>")
            return True
        self.state.result = _skip_review(result, args[0])
        self.console.print(f"[dim]{args[0]} marked skipped[/]")
        return True

    def cmd_export(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        if args:
            path = Path(args[0]).expanduser()
        elif self.state.path:
            path = Path("out") / f"{self.state.path.stem}.json"
        else:
            self.console.print("[yellow]usage:[/] export <path>")
            return True
        write_result(result, path)
        self.console.print(f"[green]wrote[/] {path}")
        return True

    def cmd_ask(self, args: list[str]) -> bool:
        result = self._require_result()
        if result is None:
            return True
        question = " ".join(args).strip()
        if not question:
            self.console.print("[yellow]usage:[/] ask <question>")
            return True
        if self.state.deps.llm.enabled:
            return self._converse(question)
        if not self.state.deps.llm.enabled:
            self.console.print(
                "[yellow]LLM disabled[/] — set DEEPSEEK_API_KEY in .env to ask questions. "
                "Deterministic commands (show/fact/search/review) still work offline."
            )
            return True

        from .llm.prompts import AnswerModel, ANSWER_SYSTEM, answer_user_prompt

        payload = [
            {
                "fact_id": f.fact_id,
                "statement": f.statement.value,
                "name": f.canonical_name or f.original_name,
                "period": f.period_label or str(f.period_end),
                "value": str(f.value) if f.value is not None else None,
                "unit": f.unit,
                "currency": f.currency,
                "page": f.source.page,
            }
            for f in result.report.all_facts
            if f.value_status is ValueStatus.PRESENT
        ][:400]
        try:
            answer, usage = self.state.deps.llm.complete_json(
                ANSWER_SYSTEM, answer_user_prompt(question, payload), AnswerModel, purpose="qa"
            )
        except Exception as exc:  # noqa: BLE001 - network/API failures must not kill the shell
            self.console.print(f"[red]LLM error:[/] {exc}")
            return True
        if answer is None:
            self.console.print("[red]the model returned unparseable output[/]")
            return True

        self.console.print(Panel(Markdown(answer.answer or "(empty)"), title="answer", expand=False))
        by_id = {f.fact_id: f for f in result.report.all_facts}
        cited = [by_id[fid] for fid in answer.fact_ids if fid in by_id]
        if cited:
            table = Table(show_header=True, header_style="bold")
            for col in ("fact_id", "label", "canonical", "value", "period", "page"):
                table.add_column(col)
            for f in cited:
                table.add_row(
                    f.fact_id,
                    f.original_name[:36],
                    f.canonical_name or "—",
                    str(f.value),
                    f.period_label or str(f.period_end),
                    str(f.source.page or ""),
                )
            self.console.print(table)
            self.console.print("[dim]values above are printed from the extraction, not from the model[/]")
        else:
            self.console.print("[yellow]no facts were cited — treat this answer as unsupported[/]")
        if usage is not None:
            self.console.print(f"[dim]tokens {usage.prompt_tokens}+{usage.completion_tokens}[/]")
        return True

    def cmd_do(self, args: list[str]) -> bool:
        """Natural language -> one whitelisted, read-only command."""
        result = self._require_result()
        if result is None:
            return True
        request = " ".join(args).strip()
        if not request:
            self.console.print("[yellow]usage:[/] do <自然语言请求>")
            return True
        if not self.state.deps.llm.enabled:
            self.console.print(
                "[yellow]LLM disabled[/] — `do` needs DEEPSEEK_API_KEY. "
                "The deterministic commands work without it."
            )
            return True

        from .llm.prompts import ROUTE_SYSTEM, RouteModel

        try:
            route, usage = self.state.deps.llm.complete_json(ROUTE_SYSTEM, request, RouteModel, purpose="routing")
        except Exception as exc:  # noqa: BLE001
            self.console.print(f"[red]LLM error:[/] {exc}")
            return True
        if route is None:
            self.console.print("[red]could not parse the routing result[/]")
            return True

        command = route.command.strip().lower()
        if command == "none" or command not in ROUTABLE:
            self.console.print(
                f"[yellow]cannot do that with this shell[/] ({route.why or 'not mappable to a command'}). "
                "Try show/fact/search/issues/review, or `ask` for a question."
            )
            return True

        line = f"{command} {route.args}".strip()
        self.console.print(f"[dim]→ {line}   (confidence {route.confidence:.2f})[/]")
        self.handle(line)
        return True

    def cmd_quit(self, args: list[str]) -> bool:
        return False

    cmd_exit = cmd_quit

    # ------------------------------------------------------------------ helpers
    def _require_result(self) -> ReaderResult | None:
        if self.state.result is None:
            self.console.print("[yellow]nothing loaded yet — use[/] open <file>")
            return None
        return self.state.result


def _apply_manual_mapping(result: ReaderResult, fact_id: str, canonical: str, review_id: str) -> ReaderResult:
    statements = []
    for st in result.report.statements:
        new_facts = []
        for f in st.facts:
            if f.fact_id != fact_id:
                new_facts.append(f)
                continue
            new_facts.append(
                f.model_copy(
                    update={
                        "canonical_name": canonical,
                        "mapping_method": MappingMethod.MANUAL,
                        "mapping_confidence": 1.0,
                        "review_required": False,
                        "review_reasons": [r for r in f.review_reasons if r != "unmapped"],
                    }
                )
            )
        statements.append(st.model_copy(update={"facts": new_facts}))

    review = [
        r.model_copy(update={"status": "resolved", "resolution": canonical, "resolved_by": "human"})
        if r.review_id == review_id
        else r
        for r in result.review_queue
    ]
    metrics = result.metrics.model_copy(
        update={"facts_unmapped": max(0, result.metrics.facts_unmapped - 1)}
    )
    return result.model_copy(
        update={
            "report": result.report.model_copy(update={"statements": statements}),
            "review_queue": review,
            "metrics": metrics,
        }
    )


def _skip_review(result: ReaderResult, review_id: str) -> ReaderResult:
    review = [
        r.model_copy(update={"status": "skipped", "resolution": "skipped by user"})
        if r.review_id == review_id
        else r
        for r in result.review_queue
    ]
    return result.model_copy(update={"review_queue": review})


__all__ = ["ReaderShell", "ShellState"]
