"""Deterministic extraction: numbers, rows, statement locating, fact building."""

from .numbers import detect_scale, parse_amount
from .pdf_extractor import extract_pdf_facts
from .statements import build_blocks

__all__ = ["build_blocks", "detect_scale", "extract_pdf_facts", "parse_amount"]
