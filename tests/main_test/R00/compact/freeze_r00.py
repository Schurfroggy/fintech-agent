"""Freeze the ten FinAR development companies for R00, without running a reader.

The legacy reference helpers are imported read-only and fingerprinted.  No test
split is opened, no model is imported, and no network operation is performed.
Public inputs and scoring references are published in separate directories.
"""

from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "local-experiments"
REVISION = "a75026d0f2302432b7e52463865090f753d02bf6"
DATA = LOCAL / "full-datasets/finar" / REVISION
PROTOCOL = "finreader-compact/4.0"
REFERENCE_VERSION = "r00-compact-v4"
ARMS = ["R-U", "R-V", "R-P"]
FIRST_TWO = ["600225.SH", "600569.SH"]
SOURCE_SHA = {
    "dev.txt": "bf5461aa6ec3f7acb3e762dfefbf2008580846001fa9aa7bb4e43fd99aa0a468",
    "pdf_data.zip": "60ae5f65667e0cc45384a343da122282f19903d58ed541cef542ad1ac7cbaac4",
}
LEGACY_SOURCE = LOCAL / "src/freeze_r00.py"
LEGACY_SHA = "c3ab6119ae3d38e3ca9bbc7a9bf51ed71d1f74184c2528d5e8604200719b58f7"
LEGACY_REFERENCE = LOCAL / "manifests/reference/r00-v2"
HEADER = re.compile(r"(?:\d+[.、])?(合并|母公司)(资产负债表|利润表|现金流量表)")


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def relative(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def document(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def lines(rows) -> bytes:
    return b"".join((json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode() for row in rows)


def legacy_helpers():
    """Import only the pinned source-reference module, never its main entry point."""
    if sha(LEGACY_SOURCE) != LEGACY_SHA:
        raise ValueError("Legacy reference helper differs from its accepted r00-v2 fingerprint")
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("compact_v4_legacy_reference_helpers", LEGACY_SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source_evidence(pdf_bytes: bytes, sections: dict) -> tuple[dict, dict]:
    """Read source headers and EPS units; this does not produce method predictions.

    Compared with the pilot helper, accept numbered statement headings and a
    printed EPS unit split across lines.  Keep the exact page text as evidence.
    EPS source precision remains descriptive and never replaces dataset values.
    """
    import pdfplumber

    headers, content, eps = {}, {}, {}
    section = None
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page_number, page in enumerate(pdf.pages, 1):
            raw_lines = (page.extract_text() or "").splitlines()
            for position, raw in enumerate(raw_lines):
                normalized = unicodedata.normalize("NFKC", raw)
                compact = re.sub(r"\s+", "", normalized)
                heading = HEADER.fullmatch(compact)
                if heading:
                    section = heading[2] if heading[1] == "合并" else None
                    if section:
                        if section in headers:
                            raise ValueError(f"Duplicate consolidated source heading: {section}")
                        headers[section] = {"pdf_page": page_number, "pdf_line": position + 1,
                                            "heading": raw}
                        content[section] = []
                    continue
                if section:
                    content[section].append({"pdf_page": page_number, "pdf_line": position + 1,
                                             "text": raw, "normalized": compact})
                if section != "利润表":
                    continue
                label_match = re.search(r"基本每股收益|稀释每股收益", normalized)
                if not label_match:
                    continue
                label = label_match[0]
                following = normalized[label_match.end():]
                if re.search(r"\(元/股\)", following):
                    source_lines = [raw]
                    numeric_text = re.split(r"\(元/股\)", following, maxsplit=1)[1]
                elif "(元/" in following:
                    source_lines = raw_lines[position:position + 3]
                    if not any("股)" in unicodedata.normalize("NFKC", row) for row in source_lines[1:]):
                        raise ValueError(f"Unresolved printed EPS unit at page {page_number}: {raw}")
                    numeric_text = " ".join(unicodedata.normalize("NFKC", row) for row in source_lines)
                else:
                    raise ValueError(f"Unresolved printed EPS unit: {raw}")
                numbers = [token for token in numeric_text.split() if re.fullmatch(r"-?\d+\.\d+", token)]
                if len(numbers) != 2 or label in eps:
                    raise ValueError(f"Ambiguous FY2023/FY2022 EPS source: {source_lines!r}")
                eps[label] = {"pdf_page": page_number, "pdf_line": position + 1,
                              "pdf_text": "\n".join(source_lines), "pdf_value": numbers[0],
                              "printed_unit": "元/股", "column_order": ["FY2023", "FY2022"]}
    for label in sections:
        if label not in headers:
            raise ValueError(f"Missing consolidated source heading: {label}")
        start = content[label][:8]
        period = "2023年12月31日" if label == "资产负债表" else "2023年1—12月"
        if not any(period in row["normalized"] for row in start):
            raise ValueError(f"Missing FY2023 source period: {label}")
        if not any("单位:元币种:人民币" in row["normalized"] for row in start):
            raise ValueError(f"Missing CNY yuan source declaration: {label}")
        headers[label].update(printed_period=period, printed_unit="单位:元 币种:人民币",
                              header_context=start)
    if set(eps) != {"基本每股收益", "稀释每股收益"}:
        raise ValueError("Could not verify both printed EPS units and columns")
    return headers, eps


def _publish(files: dict[Path, bytes]) -> None:
    """Publish immutably, with the registry inserted last by the caller."""
    for path, data in files.items():
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"Refusing to replace a different frozen artifact: {relative(path)}")
    for path, data in files.items():
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent) as temporary:
            temporary.write(data)
            temporary.flush()
            os.fsync(temporary.fileno())
            try:
                os.link(temporary.name, path)
            except FileExistsError:
                if path.read_bytes() != data:
                    raise


def freeze(output_dir: str | Path) -> Path:
    """Freeze development references and return the absolute freeze.json path.

    This function only prepares R00.  It cannot select or start R01; completing
    R00 requires an explicit user acceptance before any subsequent experiment.
    """
    output = Path(output_dir).expanduser().resolve()
    allowed = [LOCAL / "compact-v4", LOCAL / "runs/compact-v4", LOCAL / "manifests/compact-v4"]
    if not any(output.is_relative_to(directory.resolve()) for directory in allowed):
        raise ValueError("Freeze output must be inside a new compact-v4 experiment directory")
    old = legacy_helpers()
    for name, expected in SOURCE_SHA.items():
        if sha(DATA / name) != expected:
            raise ValueError(f"Pinned FinAR source changed: {name}")
    previous = json.loads((LOCAL / "manifests/r00-v2/freeze.json").read_text())
    for path, expected in previous["files_sha256"].items():
        if path.startswith("local-experiments/manifests/reference/r00-v2/") and sha(ROOT / path) != expected:
            raise ValueError(f"Legacy accepted reference changed: {path}")
    accepted_conventions = json.loads((LEGACY_REFERENCE / "conventions.json").read_text())
    accepted_native = json.loads((LEGACY_REFERENCE / "native_columns.json").read_text())
    for path, expected in accepted_conventions["source_files_sha256"].items():
        if sha(ROOT / path) != expected:
            raise ValueError(f"Pinned taxonomy or adapter changed: {path}")
    for item in accepted_native["exporter_source_sha256"].values():
        if sha(ROOT / item["path"]) != item["sha256"]:
            raise ValueError(f"Pinned exporter changed: {item['path']}")
    concepts, common, native = old.lookup_concepts()
    legacy_facts = [json.loads(row) for row in (LEGACY_REFERENCE / "facts.jsonl").read_text().splitlines()]
    target_keys = {(row["statement"], row["concept"]) for row in legacy_facts}
    current_keys = {(old.SECTION[section], name) for section, crosswalk in old.CROSSWALK.items()
                    for name in crosswalk.values() if name in common[section]}
    if len(target_keys) != 36 or current_keys != target_keys:
        raise ValueError("The 36 accepted common fields changed; a new design version is required")

    records = {}
    for number, raw in enumerate((DATA / "dev.txt").read_text().splitlines(), 1):
        row = json.loads(raw)
        identifiers = {instance["company_code"] for instance in row["instances"]}
        names = {instance["company"] for instance in row["instances"]}
        if len(identifiers) != 1 or len(names) != 1 or len(row["instances"]) != 13:
            raise ValueError(f"Ambiguous company-level development record at line {number}")
        code = next(iter(identifiers))
        if not re.fullmatch(r"\d{6}\.SH", code) or code in records:
            raise ValueError(f"Invalid or duplicate development company: {code}")
        records[code] = (number, row)
    if len(records) != 10 or not set(FIRST_TWO) <= records.keys():
        raise ValueError("Expected all ten development companies and the two known calibration issuers")
    order = FIRST_TWO + [code for code in sorted(records) if code not in FIRST_TWO]
    cases, facts, coverage, checks = [], [], [], []
    input_hashes = {relative(DATA / name): value for name, value in SOURCE_SHA.items()}
    with ZipFile(DATA / "pdf_data.zip") as archive:
        for ordinal, code in enumerate(order):
            dev_line, record = records[code]
            issuer = code.split(".")[0]
            member = f"pdf_data/{issuer}.pdf"
            if not record["file_path"].endswith("/" + member) or archive.namelist().count(member) != 1:
                raise ValueError(f"Ambiguous development PDF pairing: {code}")
            pdf_path = DATA / "pdf_data" / member
            pdf_bytes = pdf_path.read_bytes()
            if not pdf_bytes.startswith(b"%PDF-") or pdf_bytes != archive.read(member):
                raise ValueError(f"Extracted development PDF differs from pinned archive: {code}")
            pdf_sha = digest(pdf_bytes)
            input_hashes[relative(pdf_path)] = pdf_sha
            case_id = f"finar-dev-{issuer}-fy2023"
            cases.append({"protocol_version": PROTOCOL, "experiment_id": "R00", "exp_id": "R00",
                          "case_id": case_id, "issuer_id": issuer, "company_code": code,
                          "company": record["instances"][0]["company"], "symbol": issuer,
                          "fiscal_year": 2023, "period_end": old.END, "as_of_date": "2024-01-01",
                          "split": "dev", "stratum": "CN", "applicable_arms": ARMS,
                          "batch": "initial_two" if ordinal < 2 else "remaining_eight",
                          "sequence": ordinal + 1, "pdf_path": relative(pdf_path), "pdf_sha256": pdf_sha,
                          "source_id": f"FinAR-Bench@{REVISION}:{member}"})
            headers, eps = source_evidence(pdf_bytes, old.SECTION)
            checks.append({"case_id": case_id, "type": "pdf_statement_headers", "pdf_sha256": pdf_sha,
                           "headers": headers})
            seen, included = set(), set()
            for section, label, raw_value, table_line in old.parse_reference(record["table"]):
                concept = old.CROSSWALK[section].get(label)
                decision = {"case_id": case_id, "section": section, "source_label": label,
                            "table_line": table_line, "concept": concept}
                coverage.append(decision)
                if concept is None:
                    decision.update(status="excluded_unmapped", reason=old.EXCLUSION_NOTES.get(
                        label, "No separately labelled equivalent in the frozen common contract."))
                    continue
                if concept in seen:
                    raise ValueError(f"Duplicate reference concept: {case_id}/{concept}")
                seen.add(concept)
                if concept not in common[section]:
                    decision.update(status="excluded_native_contract",
                                    reason="Outside the accepted 36 common canonical fields.")
                    continue
                if not old.MONEY.fullmatch(raw_value):
                    if raw_value in {"", "-", "—", "不适用"}:
                        decision.update(status="excluded_unlabelled", reason="No numeric FY2023 reference value.")
                        continue
                    raise ValueError(f"Unexpected source numeric notation: {raw_value!r}")
                statement = old.SECTION[section]
                target_id = f"{statement}/{concept}"
                if target_id in included:
                    raise ValueError(f"Duplicate target: {case_id}/{target_id}")
                included.add(target_id)
                decision.update(status="included", target_id=target_id,
                                mapping_basis=old.CN_PROXIES.get(label, "Direct labelled field"))
                value = Decimal(raw_value.replace(",", ""))
                start = old.START if concepts[concept]["period_type"] == "duration" else None
                source = {"artifact": relative(DATA / "dev.txt"), "artifact_sha256": SOURCE_SHA["dev.txt"],
                          "dev_line": dev_line, "json_field": "table", "table_line": table_line,
                          "section": section, "row": label, "column": "2023年12月31日",
                          "raw_value": raw_value, "pdf_path": relative(pdf_path), "pdf_sha256": pdf_sha,
                          "source_header_page": headers[section]["pdf_page"]}
                facts.append({"case_id": case_id, "issuer_id": issuer, "target_id": target_id,
                              "statement": statement, "concept": concept,
                              "period": f"{start}/{old.END}" if start else old.END,
                              "period_start": start, "period_end": old.END, "scope": "consolidated",
                              "currency": "CNY", "unit": "per_share" if label in eps else "currency",
                              "value_base": format(value, "f"), "source": source,
                              "reference_version": REFERENCE_VERSION})
                if label in eps:
                    checks.append({"case_id": case_id, "type": "pdf_eps_precision_check", "label": label,
                                   "finar_value": str(value), **eps[label],
                                   "agrees": Decimal(eps[label]["pdf_value"]) == value})
            expected_labels = {name for mapping in old.CROSSWALK.values() for name in mapping.values()}
            if seen != expected_labels:
                raise ValueError(f"Reference labels missing before predictions: {case_id}: {expected_labels - seen}")

    convention = accepted_conventions
    convention.update(reference_version=REFERENCE_VERSION, source_reference_version="r00-v2",
                      version_history="All ten dev companies; same 36 common field definitions and exact Decimal comparison. "
                      "Numbered source headings and wrapped EPS units are recognized only for reference provenance.",
                      numerical_tolerance="0", missing_reference_policy="Record non-numeric or inapplicable targets before "
                      "prediction; preserve actual per-company counts and never synthesize values.")
    native_contract = accepted_native
    native_contract["legacy_arm_mapping"] = {"R-U": "R-U", "R-P": "R-V workbook also used by current R-P"}
    native_contract["workbook_columns"] = {"R-U": native["R-U"], "R-V": native["R-P"], "R-P": native["R-P"]}
    native_contract["exporter_source_sha256"] = {
        "R-U": {"path": relative(old.EXPORTERS["R-U"]), "sha256": sha(old.EXPORTERS["R-U"])},
        "R-V": {"path": relative(old.EXPORTERS["R-P"]), "sha256": sha(old.EXPORTERS["R-P"])},
    }
    native_contract["current_method_contract"] = {
        "R-U": "Pinned upstream exporter", "R-V": "Pinned vendor exporter (legacy R-P workbook contract)",
        "R-P": "Reader normalization of the exact R-V workbook; same frozen target inventory"}
    inventory = []
    first_case = legacy_facts[0]["case_id"]
    for fact in legacy_facts:
        if fact["case_id"] == first_case:
            inventory.append({key: fact[key] for key in ("statement", "concept", "period", "period_start",
                                                         "period_end", "scope", "currency", "unit")})
    sample = {"dataset": "SAIFS-AiHub/FinAR-Bench", "revision": REVISION, "split": "dev",
              "sample_unit": "company", "source_record_count": 10, "question_count_not_sample_count": 130,
              "algorithm": "All dev companies; two known pilot issuers in sorted order, then remaining sorted codes",
              "candidate_order": sorted(records), "execution_order": order, "initial_two": FIRST_TWO,
              "eligibility_exclusions": [], "eligible_not_drawn": [], "test_split_opened": False}
    files = {
        output / "visible/cases.jsonl": lines(cases),
        output / "visible/target_fields.json": document(inventory),
        output / "sample.json": document(sample),
        output / "reference/facts.jsonl": lines(facts),
        output / "reference/row_coverage.jsonl": lines(coverage),
        output / "reference/source_checks.jsonl": lines(checks),
        output / "reference/conventions.json": document(convention),
        output / "reference/native_columns.json": document(native_contract),
    }
    counts = dict(Counter(fact["case_id"] for fact in facts))
    code_inputs = [Path(__file__), LEGACY_SOURCE, old.TAXONOMY, old.ADAPTER,
                   *old.EXPORTERS.values(), LEGACY_REFERENCE / "facts.jsonl",
                   LEGACY_REFERENCE / "conventions.json", LEGACY_REFERENCE / "native_columns.json",
                   LOCAL / "design-v4/plan.json", ROOT / "实验测试规约.md"]
    registry = {"protocol_version": PROTOCOL, "experiment_id": "R00", "reference_version": REFERENCE_VERSION,
                "dataset_revision": REVISION, "split": "dev", "case_count": len(cases), "arms": ARMS,
                "expected_common_field_count": 36, "reference_field_counts": counts,
                "reference_field_total": len(facts), "case_order": [case["case_id"] for case in cases],
                "initial_case_ids": [case["case_id"] for case in cases[:2]],
                "remaining_case_ids": [case["case_id"] for case in cases[2:]],
                "visible_cases_path": relative(output / "visible/cases.jsonl"),
                "reference_facts_path": relative(output / "reference/facts.jsonl"),
                "visible_target_fields_path": relative(output / "visible/target_fields.json"),
                "source_sha256": input_hashes, "code_and_contract_sha256": {relative(p): sha(p) for p in code_inputs},
                "files_sha256": {relative(path): digest(data) for path, data in files.items()},
                "network_calls": 0, "model_calls": 0, "predictions_generated": False,
                "execution_gate": "R00 only. On completion stop for explicit user acceptance; do not prepare or start R01.",
                "test_split_opened": False}
    manifest = output / "freeze.json"
    files[manifest] = document(registry)
    _publish(files)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    print(freeze(args.output_dir))
