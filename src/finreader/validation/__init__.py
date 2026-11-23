"""Read-quality validation (no accounting judgements)."""

from .checks import Outcome, overall_status, validate_facts

__all__ = ["Outcome", "overall_status", "validate_facts"]
