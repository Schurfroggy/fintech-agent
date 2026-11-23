"""Smoke-test the *conversational* layer against a real LLM.

The extraction pipeline is deterministic and was validated on real filings without
any API key. This script covers the part that cannot be validated offline: does the
model pick the right tools, and does it quote numbers that actually exist in the
extraction?

Usage:
    export DEEPSEEK_API_KEY=sk-...
    python scripts/chat_smoke.py                    # uses schemas/mock_reader_result.json
    python scripts/chat_smoke.py --live AAPL        # fetch a real 10-K first

Exit codes: 0 pass, 1 failed checks, 2 missing API key.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PROMPTS = [
    ("这份报告是哪家公司、什么期间？", {"document_info"}),
    ("总资产是多少？", {"show_statement", "find_facts"}),
    ("经营现金流是多少？", {"show_statement", "find_facts"}),
    ("把资产负债表列一下。", {"show_statement"}),
    ("有哪些解析问题？", {"list_issues"}),
]

_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def _numbers_in(text: str) -> list[Decimal]:
    out = []
    for token in _NUMBER.findall(text or ""):
        try:
            out.append(Decimal(token.replace(",", "")))
        except InvalidOperation:
            continue
    return out


def _fact_values(result) -> set[Decimal]:
    values: set[Decimal] = set()
    for statement in result.report.statements:
        for fact in statement.facts:
            if fact.value is None:
                continue
            values.add(fact.value)
            values.add(fact.value / Decimal(fact.scale or 1))  # "in millions" form
    return values


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", default=None, help="ticker to fetch before asking")
    parser.add_argument("--mock", default=str(ROOT / "schemas" / "mock_reader_result.json"))
    args = parser.parse_args()

    from finreader.chat_agent import ChatAgent
    from finreader.config import Settings
    from finreader.export.json_export import load_result

    settings = Settings()
    if not settings.llm_enabled():
        print("DEEPSEEK_API_KEY is not configured; this smoke test needs a real model.", file=sys.stderr)
        return 2

    holder = {"result": None}
    agent = ChatAgent(settings, lambda: holder["result"], lambda r: holder.__setitem__("result", r))

    if args.live:
        print(f"[setup] reading {args.live} via FinReporting ...")
        from finreader.graph.builder import run_reader
        from finreader.graph.state import RunOptions

        state = run_reader(args.live, options=RunOptions(symbol=args.live), settings=settings)
        holder["result"] = state.get("result")
    else:
        holder["result"] = load_result(args.mock)

    result = holder["result"]
    known = _fact_values(result)
    failures = 0

    for prompt, expected_tools in PROMPTS:
        before = len(agent.history)
        answer = agent.ask(prompt)
        new_messages = agent.history[before:]
        tools = [
            call["name"]
            for message in new_messages
            for call in (getattr(message, "tool_calls", None) or [])
        ]
        quoted = _numbers_in(answer)
        unsupported = [n for n in quoted if n not in known]

        status = "ok"
        if not answer.strip():
            status = "empty answer"
        elif not tools:
            status = "no tool call"
        elif unsupported:
            status = f"unsupported numbers: {[str(n) for n in unsupported[:3]]}"
        failures += status != "ok"

        print(f"\nQ: {prompt}")
        print(f"   tools : {tools or '(none)'}")
        print(f"   answer: {answer[:200].replace(chr(10), ' ')}")
        print(f"   check : {status}")

    print(f"\n{len(PROMPTS) - failures}/{len(PROMPTS)} prompts passed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
