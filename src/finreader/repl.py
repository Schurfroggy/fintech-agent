"""Interactive terminal session over a ReaderResult.

Commands are deterministic and offline. Free text goes to the chat agent (needs
DEEPSEEK_API_KEY), which can itself read a filing via FinReporting.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from .config import Settings
from .export.json_export import load_result, write_result
from .graph.builder import build_deps, run_reader
from .graph.state import GraphDeps, RunOptions
from .models import MappingMethod, ReaderResult, StatementType, ValueStatus

BANNER = (
    "finreader shell — [bold]read AAPL[/bold] to fetch a 10-K, [bold]open x.json[/bold] "
    "to load a result, or just ask a question (needs DEEPSEEK_API_KEY)."
)

ALIASES = {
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


class ReaderShell:
    def __init__(self, settings: Settings | None = None, *, console: Console | None = None, deps: GraphDeps | None = None) -> None:
        self.console = console or Console()
        self.settings = settings or Settings()
        self.state = ShellState(deps=deps or build_deps(self.settings))
        self._agent = None

    # ------------------------------------------------------------------- loop
    def run(self, commands: Iterable[str] | None = None) -> int:
        self.console.print(BANNER)
        for line in iter(commands) if commands is not None else self._stdin_lines():
            text = line.strip()
            if not text:
                continue
            if text.startswith(":") and len(text) > 1:
                text = text[1:]
            try:
                if not self.handle(text):
                    break
            except SystemExit:
                break
            except Exception as exc:  # noqa: BLE001
                self.console.print(f"[red]error:[/] {type(exc).__name__}: {exc}")
        self.console.print("[dim]bye[/]")
        return 0

    @staticmethod
    def _stdin_lines() -> Iterator[str]:
        import readline  # noqa: F401

        while True:
            try:
                yield input("finreader> ")
            except EOFError:
                return

    def handle(self, text: str) -> bool:
        import shlex

        parts = shlex.split(text)
        if not parts:
            return True
        command, args = parts[0].lower(), parts[1:]
        handler: Callable[[list[str]], bool] | None = getattr(self, f"cmd_{command}", None)
        if handler is None:
            return self._converse(text)
        return handler(args)

    # --------------------------------------------------------------- commands
    def cmd_help(self, args: list[str]) -> bool:
        table = Table(title="finreader shell", show_header=True, header_style="bold")
        table.add_column("command")
        table.add_column("what it does")
        for cmd, desc in [
            ("read <ticker>", "fetch a US 10-K via FinReporting and load it"),
            ("open <result.json>", "load a previously exported ReaderResult"),
            ("statements", "list the three statements"),
            ("show <bs|is|cf>", "print one statement"),
            ("fact <id|label>", "show one fact with its evidence"),
            ("search <text>", "find facts by label"),
            ("issues", "list validation issues"),
            ("export [path]", "write the current ReaderResult"),
            ("status", "current run summary"),
            ("<question>", "ask the agent (needs DEEPSEEK_API_KEY)"),
            ("quit", "leave"),
        ]:
            table.add_row(cmd, desc)
        self.console.print(table)
        return True

    def cmd_read(self, args: list[str]) -> bool:
        if not args:
            self.console.print("[yellow]usage:[/] read <ticker>")
            return True
        symbol = args[0].upper()
        state = run_reader(symbol, options=RunOptions(symbol=symbol), settings=self.settings)
        result = state.get("result")
        if result is None:
            self.console.print(f"[red]could not read {symbol}[/]")
            return True
        self.state.result = result
        self.state.path = None
        self.cmd_status([])
        return True

    def cmd_open(self, args: list[str]) -> bool:
        if not args:
            self.console.print("[yellow]usage:[/] open <result.json>")
            return True
        path = Path(args[0]).expanduser()
        if not path.exists():
            self.console.print(f"[red]not found:[/] {path}")
            return True
        self.state.result = load_result(path)
        self.state.path = path
        self.console.print(f"[green]loaded[/] {path}")
        self.cmd_status([])
        return True

    def cmd_status(self, args: list[str]) -> bool:
        result = self._require()
        if result is None:
            return True
        m = result.metrics
        colour = {"success": "green", "partial": "yellow", "failed": "red"}.get(result.status.value, "cyan")
        self.console.print(
            f"[bold]{result.report.company_name or result.report.document.file}[/bold] · "
            f"[{colour}]{result.status.value}[/] · {m.facts_total} facts · "
            f"{m.issues_error} errors · {m.total_duration_ms / 1000:.2f}s"
        )
        self.console.print(f"periods: {[p.label for p in result.report.periods]}")
        return True

    def cmd_statements(self, args: list[str]) -> bool:
        result = self._require()
        if result is None:
            return True
        table = Table(show_header=True, header_style="bold")
        for col, width in (("statement", 24), ("facts", 6), ("coverage", 9), ("currency", 9), ("periods", 16)):
            table.add_column(col, width=width, no_wrap=True)
        for st in result.report.statements:
            table.add_row(
                st.statement.value,
                str(len(st.facts)),
                f"{result.metrics.coverage.get(st.statement.value, 0):.0%}",
                st.currency or "?",
                st.periods[0].label if st.periods else "—",
            )
        self.console.print(table)
        return True

    def cmd_show(self, args: list[str]) -> bool:
        result = self._require()
        if result is None:
            return True
        statement = ALIASES.get((args[0].lower() if args else "bs"))
        if statement is None:
            self.console.print("[yellow]usage:[/] show <bs|is|cf>")
            return True
        st = result.report.statement(statement)
        if st is None:
            self.console.print(f"[yellow]no {statement.value}[/]")
            return True
        table = Table(title=f"{statement.value} ({len(st.facts)} facts)", show_header=True, header_style="bold")
        table.add_column("field", width=34, overflow="ellipsis")
        table.add_column("concept", width=32, overflow="ellipsis")
        table.add_column("value", justify="right", no_wrap=True)
        table.add_column("period", width=10, no_wrap=True)
        for f in st.facts:
            table.add_row(
                f.original_name,
                f.canonical_name or "—",
                "" if f.value is None else f"{f.value:,}",
                f.period_label or str(f.period_end),
            )
        self.console.print(table)
        return True

    def cmd_fact(self, args: list[str]) -> bool:
        result = self._require()
        if result is None or not args:
            return True
        needle = " ".join(args).lower()
        matches = [
            f
            for f in result.report.all_facts
            if f.fact_id.lower() == needle
            or needle in f.original_name.lower()
            or needle in (f.canonical_name or "").replace("_", " ")
        ]
        if not matches:
            self.console.print("[yellow]no matching fact[/]")
            return True
        for fact in matches[:3]:
            ev = fact.evidence[0]
            self.console.print(
                Panel(
                    "\n".join(
                        [
                            f"[bold]{fact.original_name}[/bold] ({fact.fact_id})",
                            f"concept: {fact.canonical_name}",
                            f"value: {fact.value} {fact.currency or ''} (raw {fact.raw_value_text})",
                            f"period: {fact.period_type.value} {fact.period_end}",
                            "",
                            "[bold]evidence[/bold]",
                            f"  {ev.original_text[:160]}",
                            f"  [dim]{ev.parser}[/dim]",
                        ]
                    ),
                    expand=False,
                )
            )
        return True

    def cmd_search(self, args: list[str]) -> bool:
        result = self._require()
        if result is None or not args:
            return True
        needle = " ".join(args).lower()
        hits = [f for f in result.report.all_facts if needle in f.original_name.lower()]
        table = Table(show_header=True, header_style="bold")
        for col in ("fact_id", "statement", "field", "value"):
            table.add_column(col)
        for f in hits[:30]:
            table.add_row(f.fact_id, f.statement.value, f.original_name, str(f.value))
        self.console.print(table)
        self.console.print(f"[dim]{len(hits)} match(es)[/]")
        return True

    def cmd_issues(self, args: list[str]) -> bool:
        result = self._require()
        if result is None:
            return True
        if not result.issues:
            self.console.print("[green]no issues[/]")
            return True
        for issue in result.issues[:30]:
            self.console.print(f"{issue.issue_id} [{issue.severity.value}] {issue.code}: {issue.message[:120]}")
        return True

    def cmd_export(self, args: list[str]) -> bool:
        result = self._require()
        if result is None:
            return True
        path = Path(args[0]) if args else Path("out") / f"{result.report.company_name or 'result'}.json"
        write_result(result, path)
        self.console.print(f"[green]wrote[/] {path}")
        return True

    def cmd_quit(self, args: list[str]) -> bool:
        return False

    cmd_exit = cmd_quit

    # ---------------------------------------------------------------- helpers
    def _require(self) -> ReaderResult | None:
        if self.state.result is None:
            self.console.print("[yellow]nothing loaded — use[/] read <ticker> [yellow]or[/] open <result.json>")
            return None
        return self.state.result

    def _converse(self, text: str) -> bool:
        agent = self._ensure_agent()
        if agent is None:
            self.console.print(
                "[yellow]not a command, and the chat agent needs DEEPSEEK_API_KEY[/] "
                "(or type help)."
            )
            return True
        with self.console.status("[dim]thinking…[/]", spinner="dots"):
            answer = agent.ask(text)
        self.console.print(Panel(Markdown(answer), title="assistant", expand=False, border_style="cyan"))
        return True

    def _ensure_agent(self):
        if not self.state.deps.settings.llm_enabled():
            return None
        if self._agent is None:
            from .chat_agent import ChatAgent

            self._agent = ChatAgent(
                self.settings,
                get_result=lambda: self.state.result,
                set_result=self._set_result,
                console=self.console,
            )
        return self._agent

    def _set_result(self, result: ReaderResult) -> None:
        self.state.result = result


def _apply_manual_mapping(result: ReaderResult, fact_id: str, canonical: str, review_id: str) -> ReaderResult:
    statements = []
    for st in result.report.statements:
        new_facts = [
            f.model_copy(update={"canonical_name": canonical, "mapping_method": MappingMethod.MANUAL})
            if f.fact_id == fact_id
            else f
            for f in st.facts
        ]
        statements.append(st.model_copy(update={"facts": new_facts}))
    review = [
        r.model_copy(update={"status": "resolved", "resolution": canonical}) if r.review_id == review_id else r
        for r in result.review_queue
    ]
    return result.model_copy(
        update={"report": result.report.model_copy(update={"statements": statements}), "review_queue": review}
    )


__all__ = ["ReaderShell", "ShellState"]
