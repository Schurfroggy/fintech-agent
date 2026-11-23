"""OCR interface (extension point, deliberately *not* wired into the MVP default).

The MVP targets text-layer PDFs. Scanned documents are detected and reported as
``OCR_REQUIRED`` instead of being silently half-read. To enable OCR:

    pip install pytesseract pdf2image
    brew install tesseract poppler
    export FINREADER_OCR_PROVIDER=tesseract

Then ``TesseractOCRProvider`` will be returned by :func:`get_ocr_provider` and the
parse node can call it. Wiring full page-image rasterisation into the graph is a
documented follow-up, not something this repository pretends to have finished.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ..config import Settings


class OCRUnavailable(RuntimeError):
    pass


@dataclass
class OCRPage:
    page: int
    text: str
    confidence: float
    engine: str


@runtime_checkable
class OCRProvider(Protocol):
    name: str

    def ocr_page(self, path: str, page: int) -> OCRPage: ...


class NullOCRProvider:
    name = "none"

    def ocr_page(self, path: str, page: int) -> OCRPage:  # pragma: no cover - never called
        raise OCRUnavailable("OCR is disabled; set FINREADER_OCR_PROVIDER=tesseract")


class TesseractOCRProvider:
    name = "tesseract"

    def __init__(self, dpi: int = 300, lang: str = "eng") -> None:
        try:
            import pytesseract  # noqa: F401
            from pdf2image import convert_from_path  # noqa: F401
        except ImportError as exc:  # pragma: no cover - depends on host
            raise OCRUnavailable(
                "pytesseract/pdf2image are not installed; run: pip install pytesseract pdf2image"
            ) from exc
        self.dpi = dpi
        self.lang = lang

    def ocr_page(self, path: str, page: int) -> OCRPage:  # pragma: no cover - requires system tesseract
        import pytesseract
        from pdf2image import convert_from_path

        images = convert_from_path(path, dpi=self.dpi, first_page=page, last_page=page)
        if not images:
            raise OCRUnavailable(f"page {page} could not be rasterised")
        data = pytesseract.image_to_data(images[0], lang=self.lang, output_type=pytesseract.Output.DICT)
        words = [w for w in data.get("text", []) if str(w).strip()]
        confidences = [float(c) for c in data.get("conf", []) if str(c).replace(".", "").isdigit() and float(c) >= 0]
        text = " ".join(words)
        conf = (sum(confidences) / len(confidences) / 100) if confidences else 0.0
        return OCRPage(page=page, text=text, confidence=round(conf, 3), engine=f"tesseract:{self.lang}")


def get_ocr_provider(settings: Settings) -> OCRProvider | None:
    provider = getattr(settings, "ocr_provider", "none")
    if provider == "none":
        return None
    if provider == "tesseract":
        try:
            return TesseractOCRProvider()
        except OCRUnavailable:
            return None
    return None


__all__ = [
    "NullOCRProvider",
    "OCRPage",
    "OCRProvider",
    "OCRUnavailable",
    "TesseractOCRProvider",
    "get_ocr_provider",
]
