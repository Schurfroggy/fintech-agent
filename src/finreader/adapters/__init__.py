"""Adapters to the vendored FinReporting extractors."""

from .finreporting import FinReportingError, run_extraction, to_facts

__all__ = ["FinReportingError", "run_extraction", "to_facts"]
