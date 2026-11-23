from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings():
    from finreader.config import Settings

    return Settings(use_llm="off", _env_file=None)


@pytest.fixture(scope="session")
def mock_result_json() -> Path:
    return ROOT / "schemas" / "mock_reader_result.json"
