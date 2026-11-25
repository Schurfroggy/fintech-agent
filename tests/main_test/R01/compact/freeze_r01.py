"""Freeze FinAR test references before R01 predictions; no method execution.

Dry freezes preserve all source diagnostics and are explicitly non-executable.
Formal freezes fail closed on unresolved report identity/period/unit metadata.
Official FinAR values, including standardized zeroes and EPS precision, remain
the reference; PDF checks never replace them with a system prediction.
"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
import importlib.util
import io
import json
from pathlib import Path
import random
import re
import sys
import unicodedata
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]
LOCAL = ROOT / "local-experiments"
R00_SOURCE = LOCAL / "compact-v4/freeze_r00.py"
REVISION = "a75026d0f2302432b7e52463865090f753d02bf6"
DATA = LOCAL / "full-datasets/finar" / REVISION
REPAIR = LOCAL / "repairs/r00-cashflow-20261124T144725Z/repair.finished.json"
PROTOCOL = "finreader-compact/4.0"
REFERENCE_VERSION = "r01-compact-v4"
ARMS = ["R-U", "R-V", "R-P"]
SOURCE_SHA = {
    "test.txt": "94b8143ee3daf7643c654b2497a56b968edd9e7176fa33d2b37d74a39f14d5a9",
    "dev.txt": "bf5461aa6ec3f7acb3e762dfefbf2008580846001fa9aa7bb4e43fd99aa0a468",
    "pdf_data.zip": "60ae5f65667e0cc45384a343da122282f19903d58ed541cef542ad1ac7cbaac4",
}
HEAD = re.compile(r"(?:(?:\d+|[ivxlcdm]+)[.、])?(合并|母公司)?(资产负债表|利润表|现金流量表)(?:\(续\))?", re.I)
SCALES = {"元": 1, "千元": 1000, "万元": 10000, "百万元": 1000000, "亿元": 100000000}
AMOUNT = re.compile(r"(?<![\d.,])\(?[+-]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d{4,})\)?(?![\d.,])")


def load_helpers():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("r01_readonly_r00_helpers", R00_SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, module.legacy_helpers()


def normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("╱", "/").replace("−", "-")


def number(token: str) -> Decimal:
    token = normalized(token).replace(",", "")
    return -Decimal(token[1:-1]) if token.startswith("(") and token.endswith(")") else Decimal(token)


def inspect_pdf(pdf_bytes: bytes, official_rows: dict, section_map: dict) -> dict:
    """Inspect only source metadata and independent unit anchors, not predictions."""
    import pdfplumber

    headers, sections, eps, issues = {}, {name: [] for name in section_map}, {}, []
    active = None
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        page_count = len(pdf.pages)
        for page_no, page in enumerate(pdf.pages, 1):
            for line_no, raw in enumerate((page.extract_text() or "").splitlines(), 1):
                text = normalized(raw)
                compact = re.sub(r"\s+", "", text)
                title = HEAD.fullmatch(compact)
                row = {"pdf_page": page_no, "pdf_line": line_no, "text": raw, "normalized": compact}
                if title:
                    active = title[2] if title[1] == "合并" else None
                    if active:
                        if active not in headers:
                            headers[active] = {"pdf_page": page_no, "pdf_line": line_no, "heading": raw,
                                               "continuation_headings": []}
                        else:
                            headers[active]["continuation_headings"].append(row)
                    continue
                if active:
                    sections[active].append(row)

    for label in section_map:
        if label not in headers:
            issues.append({"severity": "blocking", "code": "missing_consolidated_heading", "section": label})
            continue
        context = sections[label][:10]
        joined = "\n".join(row["normalized"] for row in context)
        period_ok = "2023年12月31日" in joined if label == "资产负债表" else bool(
            re.search(r"2023年度|2023年1[—–－-]12月|2023年1月1日至2023年12月31日", joined))
        units = set(re.findall(r"人民币(亿元|百万元|万元|千元|元)", joined))
        units.update(re.findall(r"单位:?(?:人民币)?(亿元|百万元|万元|千元|元)", joined))
        currency_ok = "人民币" in joined
        if not period_ok:
            issues.append({"severity": "blocking", "code": "unverified_fy2023_period", "section": label,
                           "context": context})
        if len(units) != 1 or not currency_ok:
            issues.append({"severity": "blocking", "code": "ambiguous_currency_or_unit", "section": label,
                           "context": context, "unit_candidates": sorted(units)})
        unit = next(iter(units)) if len(units) == 1 and currency_ok else None
        headers[label].update(header_context=context, fiscal_year=2023 if period_ok else None,
                              currency="CNY" if currency_ok else None, printed_unit=unit,
                              printed_scale=SCALES.get(unit), period_verified=period_ok)

    income = sections["利润表"]
    for index, row in enumerate(income):
        match = re.search(r"基本每股收益|稀释每股收益", row["normalized"])
        if not match:
            continue
        label = match[0]
        if label in eps:
            issues.append({"severity": "diagnostic", "code": "repeated_eps_row", "label": label, "row": row})
            continue
        source_lines = [row]
        text = normalized(row["text"])
        if "(元/" in text and "(元/股)" not in text:
            for following in income[index + 1:index + 3]:
                source_lines.append(following)
                if "股)" in following["normalized"]:
                    break
        tail = text.split(label, 1)[1]
        if len(source_lines) > 1:
            tail += " " + " ".join(normalized(x["text"]) for x in source_lines[1:])
        values = [token for token in tail.split() if re.fullmatch(r"[+-]?\d+\.\d+", token)]
        unit_context = income[max(0, index - 2):index + len(source_lines)]
        unit_explicit = any(re.search(r"(?:人民币)?元/股", x["normalized"]) for x in unit_context)
        pdf_value = values[0] if len(values) == 2 else None
        status = "two_period_values" if len(values) == 2 else "printed_blank" if not values else "ambiguous_note_or_columns"
        eps[label] = {"label": label, "source_lines": source_lines, "numeric_tokens": values,
                      "pdf_value": pdf_value, "status": status, "unit_explicit_in_pdf": unit_explicit,
                      "unit_context": unit_context, "reference_unit_basis": "Frozen common field definition: CNY per share",
                      "official_value": official_rows.get(("利润表", label)),
                      "agrees": (Decimal(pdf_value) == Decimal(official_rows["利润表", label].replace(",", "")))
                      if pdf_value is not None and ("利润表", label) in official_rows else None}
        if status != "two_period_values" or not unit_explicit:
            issues.append({"severity": "diagnostic", "code": "eps_source_format", "label": label,
                           "status": status, "unit_explicit": unit_explicit,
                           "decision": "Retain official reference and frozen per-share unit; do not infer a PDF value or alter inclusion."})
    for label in ["基本每股收益", "稀释每股收益"]:
        if label not in eps:
            issues.append({"severity": "diagnostic", "code": "eps_pdf_row_not_located", "label": label,
                           "decision": "Official table remains the scoring source; no PDF precision assertion."})

    # Non-yuan reports require source-level confirmation that the official table
    # already contains base yuan amounts, separately for each statement.
    anchors = []
    anchor_defs = {
        "资产负债表": (r"资产总计", "资产总计"),
        "利润表": (r"(?:营业总收入|营业收入)", "营业总收入"),
        "现金流量表": (r"经营活动(?:产生的)?现金流量净额", "经营活动现金流量净额"),
    }
    for section, meta in headers.items():
        scale = meta.get("printed_scale")
        if not scale or scale == 1:
            continue
        pattern, reference_label = anchor_defs[section]
        if section == "利润表":
            pattern = "营业总收入" if any("营业总收入" in row["normalized"] for row in sections[section]) else "营业收入"
        official = official_rows.get((section, reference_label))
        candidates = []
        for index, row in enumerate(sections[section]):
            window = sections[section][index:index + 3]
            combined = " ".join(normalized(x["text"]) for x in window)
            text_label = re.sub(r"\s+", "", AMOUNT.sub("", combined))
            if not re.search(pattern, text_label):
                continue
            # Locate the first line of the actual anchor, never preceding values.
            if not re.search("经营活动" if section == "现金流量表" else pattern, row["normalized"]):
                continue
            values = AMOUNT.findall(combined)
            if values:
                candidates.append({"source_lines": window, "printed_value": str(number(values[0]))})
        matches = [x for x in candidates if official is not None and
                   Decimal(x["printed_value"]) * scale == Decimal(official.replace(",", ""))]
        check = {"section": section, "reference_label": reference_label, "official_value": official,
                 "printed_scale": scale, "reference_scale": 1,
                 "relation": "official value == printed amount * printed scale; do not rescale official gold",
                 "verified": len(matches) == 1, "matching_source": matches[0] if len(matches) == 1 else None,
                 "candidate_count": len(candidates)}
        anchors.append(check)
        if not check["verified"]:
            issues.append({"severity": "blocking", "code": "unverified_base_unit_anchor", **check})
    return {"page_count": page_count, "headers": headers, "eps": eps, "unit_anchors": anchors, "issues": issues}


def freeze(output_dir: str | Path, *, dry_run: bool = False) -> Path:
    """Return an immutable registry path; formal publication requires no blockers."""
    helper, old = load_helpers()
    output = Path(output_dir).expanduser().resolve()
    allowed = [LOCAL / "manifests/compact-v4/R01", LOCAL / "runs/compact-v4/R01", LOCAL / "compact-v4/r01"]
    if not any(output.is_relative_to(path.resolve()) for path in allowed):
        raise ValueError("R01 output must be in an isolated R01 compact-v4 directory")
    for name, expected in SOURCE_SHA.items():
        if helper.sha(DATA / name) != expected:
            raise ValueError(f"Pinned dataset source changed: {name}")
    repair = json.loads(REPAIR.read_text())
    for path, expected in repair["source_sha256"].items():
        if helper.sha(ROOT / path) != expected:
            raise ValueError(f"Authorized repaired source changed: {path}")
    previous = json.loads((LOCAL / "manifests/r00-v2/freeze.json").read_text())
    for path, expected in previous["files_sha256"].items():
        if path.startswith("local-experiments/manifests/reference/r00-v2/") and helper.sha(ROOT / path) != expected:
            raise ValueError(f"Accepted field reference changed: {path}")
    conventions = json.loads((helper.LEGACY_REFERENCE / "conventions.json").read_text())
    accepted_native = json.loads((helper.LEGACY_REFERENCE / "native_columns.json").read_text())
    for path, expected in conventions["source_files_sha256"].items():
        permitted = repair["source_sha256"].get(path, expected)
        if helper.sha(ROOT / path) != permitted:
            raise ValueError(f"Unapproved taxonomy/adapter change: {path}")
    for item in accepted_native["exporter_source_sha256"].values():
        permitted = repair["source_sha256"].get(item["path"], item["sha256"])
        if helper.sha(ROOT / item["path"]) != permitted:
            raise ValueError(f"Unapproved exporter change: {item['path']}")
    concepts, common, native = old.lookup_concepts()
    legacy_facts = [json.loads(x) for x in (helper.LEGACY_REFERENCE / "facts.jsonl").read_text().splitlines()]
    keys = {(x["statement"], x["concept"]) for x in legacy_facts}
    current = {(old.SECTION[section], concept) for section, rows in old.CROSSWALK.items()
               for concept in rows.values() if concept in common[section]}
    if len(keys) != 36 or current != keys:
        raise ValueError("The accepted 36 common target definitions changed")
    inventory = [{k: x[k] for k in ("statement", "concept", "period", "period_start", "period_end", "scope", "currency", "unit")}
                 for x in legacy_facts if x["case_id"] == legacy_facts[0]["case_id"]]
    target_defs = {(x["statement"], x["concept"]): x for x in inventory}
    records = {}
    for line_no, raw in enumerate((DATA / "test.txt").read_text().splitlines(), 1):
        row = json.loads(raw)
        codes = {x["company_code"] for x in row["instances"]}
        names = {x["company"] for x in row["instances"]}
        if len(codes) != 1 or len(names) != 1 or len(row["instances"]) != 13:
            raise ValueError(f"Invalid company-level test record: {line_no}")
        code = next(iter(codes))
        if not re.fullmatch(r"\d{6}\.SH", code) or code in records:
            raise ValueError(f"Invalid/duplicate test company: {code}")
        records[code] = (line_no, row)
    dev_codes = {x["instances"][0]["company_code"] for x in map(json.loads, (DATA / "dev.txt").read_text().splitlines())}
    if len(records) != 90 or set(records) & dev_codes:
        raise ValueError("Expected 90 companies with no official dev overlap")
    order = sorted(records)
    random.Random(42).shuffle(order)
    cases, facts, coverage, checks, all_issues = [], [], [], [], []
    sources = {helper.relative(DATA / name): value for name, value in SOURCE_SHA.items()}
    with ZipFile(DATA / "pdf_data.zip") as archive:
        for index, code in enumerate(order):
            line_no, record = records[code]
            issuer = code.split(".")[0]
            member = f"pdf_data/{issuer}.pdf"
            pdf_path = DATA / "pdf_data" / member
            if not record["file_path"].endswith("/" + member) or archive.namelist().count(member) != 1:
                raise ValueError(f"Ambiguous test PDF pair: {code}")
            pdf_bytes = pdf_path.read_bytes()
            if not pdf_bytes.startswith(b"%PDF-") or pdf_bytes != archive.read(member):
                raise ValueError(f"Test PDF differs from pinned archive: {code}")
            pdf_sha = helper.digest(pdf_bytes)
            sources[helper.relative(pdf_path)] = pdf_sha
            cid = f"finar-test-{issuer}-fy2023"
            batch = f"batch{index // 30 + 1:02d}"
            cases.append({"protocol_version": PROTOCOL, "experiment_id": "R01", "exp_id": "R01",
                          "case_id": cid, "issuer_id": issuer, "company_code": code,
                          "company": record["instances"][0]["company"], "symbol": issuer,
                          "fiscal_year": 2023, "period_end": old.END, "as_of_date": "2024-01-01",
                          "split": "test", "stratum": "CN", "applicable_arms": ARMS,
                          "batch": batch, "sequence": index + 1, "pdf_path": helper.relative(pdf_path),
                          "pdf_sha256": pdf_sha, "source_id": f"FinAR-Bench@{REVISION}:{member}"})
            parsed = list(old.parse_reference(record["table"]))
            official = {(section, label): raw for section, label, raw, _ in parsed}
            inspected = inspect_pdf(pdf_bytes, official, old.SECTION)
            for issue in inspected["issues"]:
                all_issues.append({"case_id": cid, "issuer_id": issuer, **issue})
            checks.append({"case_id": cid, "type": "source_metadata", "pdf_sha256": pdf_sha, **inspected})
            seen = set()
            for section, label, raw, table_line in parsed:
                concept = old.CROSSWALK[section].get(label)
                decision = {"case_id": cid, "section": section, "source_label": label,
                            "table_line": table_line, "concept": concept}
                coverage.append(decision)
                if concept is None:
                    decision.update(status="excluded_unmapped", reason=old.EXCLUSION_NOTES.get(label, "Outside common field mapping"))
                    continue
                key = (old.SECTION[section], concept)
                if key not in keys:
                    decision.update(status="excluded_native_contract", reason="Outside frozen 36-field inventory")
                    continue
                if key in seen:
                    raise ValueError(f"Duplicate reference field: {cid}/{key}")
                seen.add(key)
                if not old.MONEY.fullmatch(raw):
                    if raw in {"", "-", "—", "不适用"}:
                        decision.update(status="excluded_unlabelled", reason="Official reference is non-numeric before prediction")
                        continue
                    raise ValueError(f"Unexpected official numeric notation: {cid}/{label}/{raw!r}")
                target_id = f"{key[0]}/{key[1]}"
                decision.update(status="included", target_id=target_id,
                                mapping_basis=old.CN_PROXIES.get(label, "Direct labelled field"))
                definition = target_defs[key]
                facts.append({"case_id": cid, "issuer_id": issuer, "target_id": target_id, **definition,
                              "value_base": format(Decimal(raw.replace(",", "")), "f"),
                              "reference_version": REFERENCE_VERSION,
                              "source": {"artifact": helper.relative(DATA / "test.txt"),
                                         "artifact_sha256": SOURCE_SHA["test.txt"], "test_line": line_no,
                                         "json_field": "table", "table_line": table_line, "section": section,
                                         "row": label, "column": "2023年12月31日", "raw_value": raw,
                                         "pdf_path": helper.relative(pdf_path), "pdf_sha256": pdf_sha,
                                         "source_header_page": inspected["headers"].get(section, {}).get("pdf_page"),
                                         "reference_scale": 1, "pdf_printed_scale": inspected["headers"].get(section, {}).get("printed_scale")}})
            for key in sorted(keys - seen):
                coverage.append({"case_id": cid, "section": key[0], "concept": key[1],
                                 "target_id": f"{key[0]}/{key[1]}", "status": "excluded_reference_absent",
                                 "reason": "No official FY2023 source row for this frozen target; decided before predictions"})

    conventions.update(reference_version=REFERENCE_VERSION, numerical_tolerance="0", source_reference_version="r00-v2",
                       version_history="Official test 90 companies; accepted fixed 36-field definitions; authorized production source repair.",
                       unit="Official table currency amounts are base CNY yuan; non-yuan PDFs verified using per-statement anchors. EPS remains CNY per share.",
                       precision="Official table precision unchanged. PDF EPS differences, blanks and note ambiguities are descriptive and do not alter scoring gold.")
    native_contract = {"method": accepted_native["method"], "upstream_revision": old.UPSTREAM_REVISION,
                       "repair_receipt": helper.relative(REPAIR),
                       "workbook_columns": {"R-U": native["R-U"], "R-V": native["R-P"], "R-P": native["R-P"]},
                       "shared_exposed_concepts": {old.SECTION[k]: sorted(v) for k, v in common.items()},
                       "exporter_source_sha256": {arm: {"path": helper.relative(path), "sha256": helper.sha(path)}
                                                  for arm, path in {"R-U": old.EXPORTERS["R-U"], "R-V": old.EXPORTERS["R-P"]}.items()}}
    batch_ids = {f"batch{i:02d}": [c["case_id"] for c in cases if c["batch"] == f"batch{i:02d}"] for i in range(1, 4)}
    sample = {"dataset": "SAIFS-AiHub/FinAR-Bench", "revision": REVISION, "split": "test", "seed": 42,
              "sample_unit": "company", "source_record_count": 90, "question_count_not_sample_count": 1170,
              "algorithm": "Random(42).shuffle(sorted(company_codes)); first/second/third blocks of 30",
              "candidate_order": sorted(records), "execution_order": order, "batch_case_ids": batch_ids,
              "dev_overlap": [], "eligibility_exclusions": [], "eligible_not_drawn": []}
    blockers = [x for x in all_issues if x["severity"] == "blocking"]
    files = {
        output / "visible/cases.jsonl": helper.lines(cases),
        output / "visible/target_fields.json": helper.document(inventory),
        output / "reference/facts.jsonl": helper.lines(facts),
        output / "reference/row_coverage.jsonl": helper.lines(coverage),
        output / "reference/source_checks.jsonl": helper.lines(checks),
        output / "reference/issues.jsonl": helper.lines(all_issues),
        output / "reference/conventions.json": helper.document(conventions),
        output / "reference/native_columns.json": helper.document(native_contract),
        output / "sample.json": helper.document(sample),
    }
    code_inputs = [Path(__file__), R00_SOURCE, old.LEGACY_SOURCE if hasattr(old, "LEGACY_SOURCE") else helper.LEGACY_SOURCE,
                   old.TAXONOMY, old.ADAPTER, *old.EXPORTERS.values(), REPAIR,
                   ROOT / "vendor/finreporting/extract_consolidated_statements.py",
                   helper.LEGACY_REFERENCE / "facts.jsonl", helper.LEGACY_REFERENCE / "conventions.json",
                   LOCAL / "design-v4/plan.json", ROOT / "实验测试规约.md"]
    acceptance = LOCAL / "compact-v4/r01/r00-user-acceptance.json"
    if acceptance.is_file():
        code_inputs.append(acceptance)
    registry = {"protocol_version": PROTOCOL, "experiment_id": "R01", "reference_version": REFERENCE_VERSION,
                "dataset_revision": REVISION, "split": "test", "case_count": 90, "arms": ARMS,
                "dry_run": dry_run, "ready_for_predictions": not dry_run and not blockers,
                "status": "blocked_source_validation" if blockers else "dry_validated" if dry_run else "frozen",
                "expected_common_field_count": 36,
                "reference_field_counts": dict(Counter(x["case_id"] for x in facts)),
                "reference_field_total": len(facts), "case_order": [c["case_id"] for c in cases],
                "batch_case_ids": batch_ids, "blocking_issue_count": len(blockers),
                "diagnostic_issue_count": len(all_issues) - len(blockers),
                "visible_cases_path": helper.relative(output / "visible/cases.jsonl"),
                "visible_target_fields_path": helper.relative(output / "visible/target_fields.json"),
                "reference_facts_path": helper.relative(output / "reference/facts.jsonl"),
                "source_sha256": sources, "code_and_contract_sha256": {helper.relative(p): helper.sha(p) for p in code_inputs},
                "files_sha256": {helper.relative(path): helper.digest(data) for path, data in files.items()},
                "network_calls": 0, "model_calls": 0, "predictions_generated": False,
                "execution_gate": "R01 only; wait for explicit user acceptance after completion before another experiment."}
    manifest = output / ("dry_freeze.json" if dry_run else "validation.failed.json" if blockers else "freeze.json")
    files[manifest] = helper.document(registry)
    helper._publish(files)
    if blockers and not dry_run:
        raise ValueError(f"Formal freeze blocked by {len(blockers)} source issues; see {manifest}")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(freeze(args.output_dir, dry_run=args.dry_run))
