"""Evaluation runner: dataset dir -> per-case scores -> aggregate report."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from ..config import Settings
from ..graph.builder import build_deps, run_reader
from ..graph.state import RunOptions
from ..models import ReaderResult
from .metrics import CaseScore, aggregate, score_case


def discover_cases(dataset_dir: Path) -> list[Path]:
    if not dataset_dir.exists():
        return []
    return sorted(p.parent for p in dataset_dir.glob("*/expected.json"))


def resolve_file(spec: str, dataset_dir: Path) -> Path:
    p = Path(spec)
    if p.is_absolute():
        return p
    for base in (Path.cwd(), dataset_dir, dataset_dir.parent):
        candidate = base / p
        if candidate.exists():
            return candidate
    return p


def run_evaluation(
    dataset_dir: Path,
    *,
    out_path: Path | None = None,
    settings: Settings | None = None,
    limit: int | None = None,
) -> dict:
    settings = settings or Settings()
    deps = build_deps(settings)
    scores: list[CaseScore] = []
    cases_out: list[dict] = []

    for case_dir in discover_cases(dataset_dir)[: limit or 1000]:
        expected = json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))
        target = resolve_file(expected["file"], dataset_dir)
        started = time.perf_counter()
        state = run_reader(
            target,
            options=RunOptions(
                use_llm=settings.llm_enabled(),
                max_retries=settings.max_retries,
                max_pages=None,
                review_mode="auto",
            ),
            settings=settings,
            checkpointer="none",
            deps=deps,
        )
        duration = time.perf_counter() - started
        result: ReaderResult | None = state.get("result")
        if result is None:
            continue
        score = score_case(expected, result, duration_s=duration)
        scores.append(score)
        record = score.to_dict()
        record["value_mismatches"] = score.value_mismatches[:10]
        record["mapping_mismatches"] = score.mapping_mismatches[:10]
        cases_out.append(record)

    report = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "dataset": str(dataset_dir),
        "summary": aggregate(scores),
        "cases": cases_out,
    }
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = ["discover_cases", "resolve_file", "run_evaluation"]
