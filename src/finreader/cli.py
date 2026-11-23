"""CLI entry point: ``finreader``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console

from .config import Settings
from .export.json_export import load_result, validate_file, write_schema
from .graph.builder import run_reader
from .graph.state import RunOptions
from .models import ReaderResult, RunStatus

console = Console()
SCHEMA_PATH = Path("schemas/reader_output.schema.json")


def _print_summary(result: ReaderResult) -> None:
    colour = {"success": "green", "partial": "yellow", "failed": "red"}.get(result.status.value, "cyan")
    console.print(
        f"[bold]{result.report.company_name or result.report.document.file}[/bold] -> "
        f"[{colour}]{result.status.value}[/] ({result.metrics.total_duration_ms / 1000:.2f}s)"
    )
    console.print(
        "facts: "
        + ", ".join(f"{s.statement.value}={len(s.facts)}" for s in result.report.statements)
        + f" | coverage: {result.metrics.coverage}"
    )
    console.print(f"periods: {[p.label for p in result.report.periods]}")
    if result.issues:
        console.print(f"issues: {len(result.issues)} (errors={result.metrics.issues_error})")
        for issue in result.issues[:5]:
            console.print(f"  [{issue.severity.value}] {issue.code}: {issue.message[:110]}")


def cmd_edgar(args: argparse.Namespace) -> int:
    settings = Settings()
    symbol = args.symbol.upper()
    state = run_reader(
        symbol,
        options=RunOptions(
            symbol=symbol,
            cik=args.cik,
            output_path=str(args.out) if args.out else None,
        ),
        settings=settings,
    )
    result = state.get("result")
    if result is None:
        console.print("[red]no result produced[/]")
        return 1
    if args.out:
        console.print(f"[dim]wrote {args.out}[/]")
    _print_summary(result)
    return 0 if result.status in {RunStatus.SUCCESS, RunStatus.PARTIAL} else 1


def cmd_chat(args: argparse.Namespace) -> int:
    from .repl import ReaderShell

    shell = ReaderShell(Settings())
    if args.target:
        target = Path(args.target).expanduser()
        shell.handle(f"open {target}" if target.suffix.lower() == ".json" and target.exists() else f"read {args.target}")
    return shell.run()


def cmd_schema(args: argparse.Namespace) -> int:
    console.print(f"wrote {write_schema(args.out)}")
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
    _print_summary(load_result(args.json))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="finreader", description="Financial report reader (FinReporting core)")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    sub = parser.add_subparsers(dest="command")

    edgar = sub.add_parser("edgar", help="extract a US 10-K with the vendored FinReporting module")
    edgar.add_argument("symbol", help="ticker, e.g. AAPL")
    edgar.add_argument("--cik", default=None)
    edgar.add_argument("--out", "-o", default=None, help="write ReaderResult JSON")
    edgar.set_defaults(func=cmd_edgar)

    chat = sub.add_parser("chat", help="interactive terminal session")
    chat.add_argument("target", nargs="?", help="ticker or a ReaderResult JSON")
    chat.set_defaults(func=cmd_chat)

    schema = sub.add_parser("schema", help="write the ReaderResult JSON Schema")
    schema.add_argument("--out", default=str(SCHEMA_PATH))
    schema.set_defaults(func=cmd_schema)

    validate = sub.add_parser("validate", help="validate a ReaderResult JSON against the schema")
    validate.add_argument("json")
    validate.add_argument("--schema", default=None)
    validate.set_defaults(func=cmd_validate)

    inspect = sub.add_parser("inspect", help="print a summary of a ReaderResult JSON")
    inspect.add_argument("json")
    inspect.set_defaults(func=cmd_inspect)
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
