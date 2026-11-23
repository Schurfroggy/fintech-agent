"""CLI entry point: ``finreader``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from .config import Settings
from .export.json_export import result_json_schema, validate_file, write_schema
from .graph.builder import build_deps, build_graph, make_checkpointer
from .graph.state import RunOptions
from .models import ReaderResult, RunStatus, Severity

console = Console()
SCHEMA_PATH = Path("schemas/reader_output.schema.json")


def _status_style(status: RunStatus) -> str:
    return {
        RunStatus.SUCCESS: "green",
        RunStatus.PARTIAL: "yellow",
        RunStatus.AWAITING_REVIEW: "cyan",
        RunStatus.FAILED: "red",
    }[status]


def _print_summary(result: ReaderResult) -> None:
    console.print(
        f"[bold]{result.report.document.file}[/bold] -> "
        f"[{_status_style(result.status)}]{result.status.value}[/] "
        f"({result.metrics.total_duration_ms / 1000:.2f}s)"
    )
    table = Table(show_header=True, header_style="bold")
    table.add_column("statement")
    table.add_column("facts", justify="right")
    table.add_column("mapped", justify="right")
    table.add_column("review", justify="right")
    table.add_column("pages")
    for st in result.report.statements:
        facts = st.facts
        table.add_row(
            st.statement.value,
            str(len(facts)),
            str(sum(1 for f in facts if f.canonical_name)),
            str(sum(1 for f in facts if f.review_required)),
            ",".join(str(p) for p in st.page_numbers[:4]),
        )
    console.print(table)
    console.print(f"company={result.report.company_name!r} periods={[p.label for p in result.report.periods]}")
    if result.issues:
        console.print(f"issues: {len(result.issues)} (errors={result.metrics.issues_error})")
        for issue in result.issues[:5]:
            console.print(f"  [{('red' if issue.severity is Severity.ERROR else 'yellow')}]{issue.code}[/] {issue.message[:110]}")
    if result.review_queue:
        console.print(f"review queue: {len(result.review_queue)}")
    if result.llm_usage.calls:
        console.print(
            f"llm: {result.llm_usage.calls} calls, {result.llm_usage.prompt_tokens}+"
            f"{result.llm_usage.completion_tokens} tokens, ~${result.llm_usage.estimated_cost_usd:.4f}"
        )


def _interactive_loop(graph, config, state) -> dict:
    """Drive LangGraph ``interrupt()`` pauses from the terminal."""
    from langgraph.types import Command

    for _ in range(5):
        interrupts = state.get("__interrupt__") or []
        if not interrupts:
            return state
        payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
        items = payload.get("items", []) if isinstance(payload, dict) else []
        decisions: dict[str, dict] = {}
        for item in items:
            console.print(f"\n[bold cyan]{item['review_id']}[/] {item['reason']}: {item['question']}")
            if item.get("candidates"):
                console.print(f"  candidates: {', '.join(item['candidates'][:5])}")
            answer = console.input("  canonical name / value, or 's' to skip, 'r' to keep open: ").strip()
            if answer.lower() == "s":
                decisions[item["review_id"]] = {"status": "skipped", "resolution": "skipped by user"}
            elif answer.lower() in {"", "r"}:
                decisions[item["review_id"]] = {"status": "open"}
            else:
                decisions[item["review_id"]] = {"status": "resolved", "resolution": answer}
        state = graph.invoke(Command(resume={"items": decisions}), config)
    return state


def cmd_run(args: argparse.Namespace) -> int:
    settings = Settings()
    if args.llm:
        settings.use_llm = args.llm
    if args.max_pages:
        settings.max_pages = args.max_pages
    deps = build_deps(settings)
    options = RunOptions(
        use_llm=deps.settings.llm_enabled(),
        max_retries=settings.max_retries,
        review_mode=args.review or settings.review_mode,
        max_pages=settings.max_pages,
        output_path=str(args.out) if args.out else None,
        strict=args.strict,
    )
    saver = make_checkpointer(args.checkpointer, args.sqlite_path or f"out/{Path(args.input).stem}.sqlite")
    graph = build_graph(deps, saver)
    run_id = Path(args.input).stem
    config = {"configurable": {"thread_id": args.thread_id or run_id}, "recursion_limit": 50}
    initial = {
        "run_id": run_id,
        "input_path": str(args.input),
        "options": options,
        "issues": [],
        "facts": [],
        "blocks": [],
        "review_items": [],
        "attempts": {},
        "logs": [],
        "durations": {},
        "stage": "init",
        "checkpointer": args.checkpointer,
    }
    state = graph.invoke(initial, config)
    if options.review_mode == "interactive":
        state = _interactive_loop(graph, config, state)

    result = state.get("result")
    if result is None:
        console.print("[red]no result produced[/]")
        return 1
    if args.out:
        from .export.json_export import write_result

        write_result(result, args.out)
        console.print(f"[dim]wrote {args.out}[/]")
    _print_summary(result)
    return 0 if result.status in {RunStatus.SUCCESS, RunStatus.PARTIAL} else 1


def cmd_edgar(args: argparse.Namespace) -> int:
    """Run FinReporting extraction *inside* the graph (validate + agent loop + export)."""
    from .graph.builder import run_reader
    from .graph.state import RunOptions

    settings = Settings()
    symbol = args.symbol.upper()
    options = RunOptions(
        engine="finreporting",
        symbol=symbol,
        cik=args.cik,
        output_path=str(args.out) if args.out else None,
        review_mode="auto",
    )
    state = run_reader(
        f"{symbol} (FinReporting)",
        options=options,
        settings=settings,
        checkpointer="none",
    )
    result = state.get("result")
    if result is None:
        console.print("[red]no result produced[/]")
        return 1
    if args.out:
        console.print(f"[dim]wrote {args.out}[/]")
    _print_summary(result)
    trace = result.pipeline.agent_trace
    if trace:
        console.print("agent decisions:")
        for step in trace:
            console.print(f"  {step.step}. {step.action}: {step.observation[:100]}")
    return 0 if result.status.value in {"success", "partial"} else 1


def cmd_schema(args: argparse.Namespace) -> int:
    path = write_schema(args.out)
    console.print(f"wrote {path}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    schema = args.schema or SCHEMA_PATH
    if not Path(schema).exists():
        write_schema(schema)
    errors = validate_file(args.json, schema)
    if errors:
        console.print(f"[red]{len(errors)} schema violation(s)[/]")
        for err in errors[:20]:
            console.print(f"  - {err}")
        return 1
    console.print("[green]valid[/]")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    from .export.json_export import load_result

    result = load_result(args.json)
    _print_summary(result)
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from .evaluation.runner import run_evaluation

    report = run_evaluation(Path(args.dataset), out_path=Path(args.out) if args.out else None)
    console.print_json(data=report["summary"])
    return 0 if report["summary"]["documents_evaluated"] else 1


def cmd_chat(args: argparse.Namespace) -> int:
    from .repl import ReaderShell

    settings = Settings()
    if args.llm:
        settings.use_llm = args.llm
    if args.max_pages:
        settings.max_pages = args.max_pages
    shell = ReaderShell(settings)
    if args.input:
        shell.handle(f"open {shlex_quote(args.input)}")
    return shell.run()


def shlex_quote(value: str) -> str:
    import shlex

    return shlex.quote(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="finreader", description="Financial Report Reader Agent")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="read one filing and emit ReaderResult JSON")
    run.add_argument("input", help="path to a PDF / XBRL / iXBRL file")
    run.add_argument("--out", "-o", help="write ReaderResult JSON here")
    run.add_argument("--llm", choices=["auto", "on", "off"], default=None, help="LLM policy (default: auto)")
    run.add_argument("--review", choices=["auto", "interactive", "skip"], default=None)
    run.add_argument("--checkpointer", choices=["memory", "sqlite", "none"], default="memory")
    run.add_argument("--sqlite-path", default=None)
    run.add_argument("--thread-id", default=None)
    run.add_argument("--max-pages", type=int, default=None)
    run.add_argument("--strict", action="store_true", help="warnings make the run PARTIAL")
    run.set_defaults(func=cmd_run)

    schema = sub.add_parser("schema", help="write the JSON Schema for ReaderResult")
    schema.add_argument("--out", default=str(SCHEMA_PATH))
    schema.set_defaults(func=cmd_schema)

    validate = sub.add_parser("validate", help="validate a ReaderResult JSON file against the schema")
    validate.add_argument("json")
    validate.add_argument("--schema", default=None)
    validate.set_defaults(func=cmd_validate)

    inspect = sub.add_parser("inspect", help="print a summary of a ReaderResult JSON file")
    inspect.add_argument("json")
    inspect.set_defaults(func=cmd_inspect)

    edgar = sub.add_parser("edgar", help="run the vendored FinReporting US extractor")
    edgar.add_argument("symbol", help="ticker, e.g. AAPL")
    edgar.add_argument("--cik", default=None, help="CIK (resolved from SEC when omitted)")
    edgar.add_argument("--out", "-o", help="write ReaderResult JSON here")
    edgar.set_defaults(func=cmd_edgar)

    chat = sub.add_parser("chat", help="interactive terminal session")
    chat.add_argument("input", nargs="?", help="optional file to open at start")
    chat.add_argument("--llm", choices=["auto", "on", "off"], default=None)
    chat.add_argument("--max-pages", type=int, default=None)
    chat.set_defaults(func=cmd_chat)

    ev = sub.add_parser("eval", help="run the Reader evaluation suite")
    ev.add_argument("--dataset", default="data/eval")
    ev.add_argument("--out", default="out/eval_report.json")
    ev.set_defaults(func=cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "version", False):
        from . import __version__

        console.print(__version__)
        return 0
    if not getattr(args, "command", None):
        parser.print_help()
        return 1
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        console.print("[red]interrupted[/]")
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
