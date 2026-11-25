"""Identity of the original filing paired with a single reader run."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from pathlib import Path


def pdf_fingerprint(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


@dataclass(frozen=True)
class PdfSource:
    path: Path
    sha256: str
    announcement_id: str | None = None
    filing_date: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class SecHtmlSource:
    path: Path
    sha256: str
    accession: str
    cik: str
    period_end: str
    filing_date: str
    url: str

    def read_verified(self) -> bytes:
        content = self.path.read_bytes()
        if hashlib.sha256(content).hexdigest() != self.sha256:
            raise ValueError("SEC 10-K HTML 指纹与读表记录不同")
        return content

    def snapshot(self, directory: Path) -> SecHtmlSource:
        content = self.read_verified()
        target = (directory / self.path.name).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return replace(self, path=target)
