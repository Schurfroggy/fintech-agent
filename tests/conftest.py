from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _ensure_samples() -> Path:
    samples = ROOT / "data" / "samples"
    if not (samples / "acme_10k_2025.pdf").exists():
        spec = importlib.util.spec_from_file_location("make_fixtures", ROOT / "scripts" / "make_fixtures.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["make_fixtures"] = module
        spec.loader.exec_module(module)
        module.make_pdf(samples / "acme_10k_2025.pdf")
        module.make_xbrl(samples / "acme_2025.xbrl")
    return samples


@pytest.fixture(scope="session")
def samples() -> Path:
    return _ensure_samples()


@pytest.fixture(scope="session")
def sample_pdf(samples: Path) -> Path:
    return samples / "acme_10k_2025.pdf"


@pytest.fixture(scope="session")
def sample_xbrl(samples: Path) -> Path:
    return samples / "acme_2025.xbrl"


@pytest.fixture
def settings():
    from finreader.config import Settings

    return Settings(use_llm="off", _env_file=None)


@pytest.fixture
def deps(settings):
    from finreader.graph.builder import build_deps

    return build_deps(settings)
