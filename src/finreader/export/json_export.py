"""JSON export + schema generation (the Reader -> Auditor wire format)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from stat import S_IMODE
from uuid import uuid4

from filelock import FileLock

from ..models import ReaderResult


def result_bytes(result: ReaderResult) -> bytes:
    return (result.model_dump_json(indent=2) + "\n").encode("utf-8")


def result_lock(path: Path) -> FileLock:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return FileLock(path.with_name(f".{path.name}.lock"))


@contextmanager
def stage_file(path: Path, data: bytes, *, mode: int | None = None) -> Iterator[Path]:
    """Prepare a same-directory file for atomic replacement."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    with temporary.open("xb") as stream:
        try:
            stream.write(data)
            stream.close()
            if path.exists():
                mode = S_IMODE(path.stat().st_mode)
            if mode is not None:
                temporary.chmod(mode)
            yield temporary
        finally:
            temporary.unlink(missing_ok=True)


def write_result(result: ReaderResult, path: str | Path) -> Path:
    p = Path(path)
    target = p.resolve()
    with result_lock(target), stage_file(target, result_bytes(result)) as temporary:
        temporary.replace(target)
    return p


def load_result(path: str | Path) -> ReaderResult:
    return ReaderResult.model_validate_json(Path(path).read_text(encoding="utf-8"))


def result_json_schema() -> dict:
    schema = ReaderResult.model_json_schema(mode="serialization")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://example.org/finreader/reader_result.schema.json"
    schema["title"] = "ReaderResult"
    schema["description"] = (
        "Financial Report Reader Agent output. Reader performs extraction and normalization "
        "only; it makes no audit conclusions."
    )
    return schema


def write_schema(path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(result_json_schema(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def validate_file(json_path: str | Path, schema_path: str | Path) -> list[str]:
    """Return a list of schema violations (empty = valid). Requires ``jsonschema``."""
    import jsonschema

    instance = json.loads(Path(json_path).read_text(encoding="utf-8"))
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    return [f"{'/'.join(str(x) for x in e.path)}: {e.message}" for e in validator.iter_errors(instance)]


__all__ = [
    "load_result",
    "result_json_schema",
    "validate_file",
    "write_result",
    "write_schema",
]
