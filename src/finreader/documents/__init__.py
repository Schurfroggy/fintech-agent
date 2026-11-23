"""Document loading/parsing: PDF, XBRL/iXBRL, OCR interface."""

from .ir import ParsedDocument, StatementBlock
from .pdf import DocumentLoadError, load_meta, parse_pdf

__all__ = ["DocumentLoadError", "ParsedDocument", "StatementBlock", "load_meta", "parse_pdf"]
