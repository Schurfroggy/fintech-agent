"""Reader evaluation (extraction quality, not audit quality)."""

from .metrics import CaseScore, aggregate, score_case
from .runner import run_evaluation

__all__ = ["CaseScore", "aggregate", "run_evaluation", "score_case"]
