"""Freeze R00 inputs and independent public reference values; no inference dependency."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import random
import re
import tempfile
import unicodedata
from collections import Counter
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pdfplumber
import yaml

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "local-experiments"
REVISION = "a75026d0f2302432b7e52463865090f753d02bf6"
DATA = LOCAL / "datasets" / "finar" / REVISION
VISIBLE = LOCAL / "manifests/r00-v2"
REFERENCE = LOCAL / "manifests/reference/r00-v2"
TAXONOMY = ROOT / "data/canonical/canonical_taxonomy.yaml"
ADAPTER = ROOT / "src/finreader/adapters/finreporting.py"
UPSTREAM_REVISION = "67b5b4609fab507d27fb736978f61e7cfca6d9c4"
EXPORTERS = {
    "R-U": LOCAL / "datasets/upstream" / UPSTREAM_REVISION / "CN/export_three_statements_excel_cn.py",
    "R-P": ROOT / "vendor/finreporting/CN/export_three_statements_excel_cn.py",
}
ROW_BUILDERS = {"利润表": "build_is_row", "资产负债表": "build_bs_row", "现金流量表": "build_cf_row"}
SOURCE_SHA = {
    "dev.txt": "bf5461aa6ec3f7acb3e762dfefbf2008580846001fa9aa7bb4e43fd99aa0a468",
    "pdf_data.zip": "60ae5f65667e0cc45384a343da122282f19903d58ed541cef542ad1ac7cbaac4",
}
END = "2023-12-31"
START = "2023-01-01"
SECTION = {"利润表": "income_statement", "资产负债表": "balance_sheet", "现金流量表": "cash_flow_statement"}
# A source row can identify at most one output in a statement. The two revenue
# rows are distinct in FinAR and the project. Do not derive targets by arithmetic.
CROSSWALK = {
    "利润表": {
        "营业总收入": "revenue", "营业收入": "operating_revenue", "营业成本": "cost_of_revenue",
        "营业利润": "operating_income", "利润总额": "income_before_tax", "所得税": "income_tax_expense",
        "净利润": "net_income", "归属于母公司所有者的净利润": "net_income_attributable_to_parent",
        "基本每股收益": "earnings_per_share_basic", "稀释每股收益": "earnings_per_share_diluted",
    },
    "资产负债表": {
        "货币资金": "cash_and_cash_equivalents", "交易性金融资产": "short_term_investments",
        "应收帐款": "accounts_receivable", "存货": "inventory", "其他流动资产": "other_current_assets",
        "流动资产合计": "total_current_assets", "固定资产净额": "property_plant_and_equipment_net",
        "无形资产": "intangible_assets", "商誉": "goodwill", "其他长期资产": "other_noncurrent_assets",
        "资产总计": "total_assets", "短期借款": "short_term_debt", "应付帐款": "accounts_payable",
        "其他流动负债": "accrued_liabilities", "流动负债合计": "total_current_liabilities",
        "长期借款": "long_term_debt", "其他长期负债": "other_noncurrent_liabilities",
        "负债合计": "total_liabilities", "股本": "common_stock", "资本公积": "additional_paid_in_capital",
        "未分配利润": "retained_earnings", "少数股东权益": "noncontrolling_interests",
        "股东权益合计": "total_equity",
    },
    "现金流量表": {
        "经营活动现金流量净额": "net_cash_from_operating_activities",
        "投资活动产生的现金流量净额": "net_cash_from_investing_activities",
        "筹资活动产生的现金流量净额": "net_cash_from_financing_activities",
        "汇率变动对现金的影响": "effect_of_exchange_rate_on_cash",
        "现金及现金等价物净增加额": "net_change_in_cash",
        "现金及现金等价物余额": "cash_end_of_period",
    },
}
# These proxies evaluate the project's Chinese reporting convention; they need
# not give the same accounting measure as a foreign-GAAP English translation.
CN_PROXIES = {
    "货币资金": "The CN exporter uses monetary funds, which can include restricted funds.",
    "交易性金融资产": "The CN exporter represents trading financial assets as current investments.",
    "其他流动负债": "The CN exporter maps other current liabilities to accrued_liabilities.",
    "短期借款": "Short-term borrowings as defined in the Chinese statement.",
    "长期借款": "Long-term borrowings as defined in the Chinese statement.",
    "资本公积": "Capital surplus as defined in the Chinese statement.",
    "未分配利润": "Undistributed profits as defined in the Chinese statement.",
}
EXCLUSION_NOTES = {
    "营业总成本": "Broader than cost of revenue; use separately labelled 营业成本.",
    "归属于母公司所有者权益合计": "Parent-attributable equity; use 股东权益合计 for consolidated total equity.",
    "外币报表折算差额": "One possible component of accumulated other comprehensive income.",
}
MONEY = re.compile(r"-?(?:0|[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)(?:\.\d+)?")
HEAD = re.compile(r"(合并|母公司)(资产负债表|利润表|现金流量表)")


def digest(buf):
    return hashlib.sha256(buf).hexdigest()


def relative(path):
    return path.relative_to(ROOT).as_posix()


def document(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def lines(rows):
    return "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows).encode()


def parse_reference(text):
    """Select the FY2023 column by its label; retain every published data row."""
    section, index = None, None
    for row_number, line in enumerate(text.splitlines(), 1):
        if line.startswith("# "):
            section = line[2:].strip()
            if section not in SECTION:
                raise ValueError(f"Unknown FinAR section {section}")
            index = None
            continue
        if not line.startswith("|") or not line.endswith("|"):
            raise ValueError(f"Invalid markdown row {row_number}")
        cols = [c.strip() for c in line[1:-1].split("|")]
        if cols[0] == "项目":
            if cols.count("2023年12月31日") != 1:
                raise ValueError("Expected exactly one FY2023 column")
            index = cols.index("2023年12月31日")
        elif not set(cols[0]) <= {"-", ":"}:
            if index is None or section is None:
                raise ValueError("Missing table section or FY2023 header")
            yield section, cols[0], cols[index], row_number


def lookup_concepts():
    tree = ast.parse(ADAPTER.read_text())
    mapping = next(ast.literal_eval(stmt.value) for stmt in tree.body
                   if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
                   and stmt.target.id == "FIELD_MAP")
    concepts = {r["name"]: r for r in yaml.safe_load(TAXONOMY.read_bytes())["concepts"]}
    for section, crosswalk in CROSSWALK.items():
        if len(set(crosswalk.values())) != len(crosswalk):
            raise ValueError("Repeated concept in crosswalk")
        for concept in crosswalk.values():
            if concept not in mapping.values() or concepts[concept]["statement"] != SECTION[section]:
                raise ValueError(f"Unknown shared concept {concept}")
    per_arm, native_contract = {}, {}
    for arm, script in EXPORTERS.items():
        module = ast.parse(script.read_bytes())
        functions = {f.name: f for f in module.body if isinstance(f, ast.FunctionDef)}
        per_arm[arm], native_contract[arm] = {}, {}
        for section, builder in ROW_BUILDERS.items():
            returns = [node.value for node in ast.walk(functions[builder]) if isinstance(node, ast.Return)]
            if len(returns) != 1 or not isinstance(returns[0], ast.Dict):
                raise ValueError(f"Unknown column declaration in {arm}/{builder}")
            fields = {}
            for key, value in zip(returns[0].keys, returns[0].values):
                if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                    raise ValueError(f"Unsupported export key in {arm}/{builder}")
                field = key.value
                canonical = mapping.get(field)
                exposed = bool(canonical) and not (isinstance(value, ast.Constant) and value.value is None)
                fields[field] = {"mapped_concept": canonical, "exposed": exposed}
            native_contract[arm][SECTION[section]] = fields
            per_arm[arm][section] = {f["mapped_concept"] for f in fields.values() if f["exposed"]}
    common = {s: per_arm["R-U"][s] & per_arm["R-P"][s] for s in SECTION}
    return concepts, common, native_contract


def excerpt_evidence(pdf_bytes):
    """Record headings, FY, units and EPS precision from the consolidated PDF sections."""
    headed, sections, eps = {}, {}, {}
    section = None
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            for raw in (page.extract_text() or "").splitlines():
                line = re.sub(r"\s+", "", unicodedata.normalize("NFKC", raw))
                heading = HEAD.fullmatch(line)
                if heading:
                    section = heading[2] if heading[1] == "合并" else None
                    if section:
                        if section in headed:
                            raise ValueError(f"Repeated consolidated heading {section}")
                        headed[section] = {"pdf_page": page_no, "heading": raw}
                        sections[section] = []
                    continue
                if section:
                    sections[section].append(line)
                if section == "利润表":
                    # Retain token boundaries: a note number such as “十八、2”
                    # precedes the amount columns on some PDFs.
                    match = re.search(r"(基本每股收益|稀释每股收益)\s*\(元/股\)",
                                      unicodedata.normalize("NFKC", raw))
                    if match:
                        tokens = unicodedata.normalize("NFKC", raw)[match.end():].split()
                        amounts = [t for t in tokens if re.fullmatch(r"-?\d+\.\d+", t)]
                        if len(amounts) != 2:
                            raise ValueError(f"Ambiguous FY2023/FY2022 EPS columns: {raw!r}")
                        eps[match[1]] = {"pdf_page": page_no, "pdf_text": raw, "pdf_value": amounts[0]}
    for label in SECTION:
        beginning = "\n".join(sections[label][:8])
        period_text = "2023年12月31日" if label == "资产负债表" else "2023年1—12月"
        if period_text not in beginning or "单位:元币种:人民币" not in beginning:
            raise ValueError(f"Missing reporting date / annual interval / currency header, {label}")
        headed[label].update({"printed_period": period_text, "printed_unit": "单位:元 币种:人民币"})
    if set(eps) != {"基本每股收益", "稀释每股收益"}:
        raise ValueError("Could not verify both printed yuan-per-share labels")
    return headed, eps


def publish(files):
    # An immutable registry is published last. Partial interruption is repairable by
    # rerunning with identical bytes; no existing incompatible artifact is replaced.
    for path, content in files.items():
        if path.exists() and path.read_bytes() != content:
            raise ValueError(f"Existing freeze differs: {relative(path)}")
    for path, content in files.items():
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent) as tmp:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                if path.read_bytes() != content:
                    raise


def freeze():
    for name, expected in SOURCE_SHA.items():
        if digest((DATA / name).read_bytes()) != expected:
            raise ValueError(f"Pinned source changed: {name}")
    concepts, common, native_contract = lookup_concepts()
    records = {}
    for line_no, raw in enumerate((DATA / "dev.txt").read_text().splitlines(), 1):
        record = json.loads(raw)
        ids = {i["company_code"] for i in record["instances"]}
        if len(ids) != 1:
            raise ValueError("Ambiguous company code in FinAR record")
        code = ids.pop()
        if not re.fullmatch(r"\d{6}\.SH", code) or code in records:
            raise ValueError(f"Invalid or repeated issuer {code}")
        records[code] = (line_no, record)
    candidates = sorted(records)
    chosen = random.Random(42).sample(candidates, 4)
    files, cases, facts, coverage, diagnostics = {}, [], [], [], []
    with ZipFile(DATA / "pdf_data.zip") as archive:
        for code in chosen:
            dev_line, record = records[code]
            issuer = code.split(".")[0]
            member = f"pdf_data/{issuer}.pdf"
            if not record["file_path"].endswith("/" + member) or archive.namelist().count(member) != 1:
                raise ValueError(f"Ambiguous PDF pair for {code}")
            pdf = archive.read(member)
            if not pdf.startswith(b"%PDF-"):
                raise ValueError(f"Invalid PDF signature for {code}")
            pdf_file = DATA / "pdf" / (issuer + ".pdf")
            files[pdf_file] = pdf
            case_id = f"finar-dev-{issuer}-fy2023"
            cases.append({"exp_id": "R00-pilot", "case_id": case_id, "issuer_id": issuer,
                          "company_code": code, "company": record["instances"][0]["company"],
                          "symbol": issuer, "fiscal_year": 2023, "period_end": END,
                          "as_of_date": "2024-01-01", "split": "dev", "stratum": "CN",
                          "pdf_path": relative(pdf_file), "pdf_sha256": digest(pdf),
                          "source_id": f"FinAR-Bench@{REVISION}:{member}"})
            headers, eps = excerpt_evidence(pdf)
            diagnostics.append({"case_id": case_id, "type": "pdf_statement_headers", "headers": headers})
            seen = set()
            for section, label, raw, table_line in parse_reference(record["table"]):
                native = CROSSWALK[section].get(label)
                source = {"artifact": relative(DATA / "dev.txt"), "dev_line": dev_line,
                          "json_field": "table", "table_line": table_line, "section": section,
                          "row": label, "column": "2023年12月31日", "raw_value": raw}
                decision = {"case_id": case_id, "section": section, "source_label": label,
                            "table_line": table_line, "concept": native}
                coverage.append(decision)
                if native is None:
                    decision["status"] = "excluded_unmapped"
                    decision["reason"] = EXCLUSION_NOTES.get(label, "No separately labelled equivalent in shared output contract.")
                    continue
                if native in seen:
                    raise ValueError(f"Duplicate source row for {case_id}/{native}")
                seen.add(native)
                if native not in common[section]:
                    decision["status"] = "excluded_native_contract"
                    if native == "short_term_investments":
                        decision["reason"] = ("Both CN workbooks export short_term_investments; FIELD_MAP "
                                              "only accepts marketable_securities_current for this concept.")
                    else:
                        decision["reason"] = "Canonical concept is absent from at least one arm's exposed workbook columns."
                    continue
                if not MONEY.fullmatch(raw):
                    if raw in {"", "-", "—", "不适用"}:
                        decision.update(status="excluded_unlabelled", reason="No numeric FY2023 reference value.")
                        continue
                    raise ValueError(f"Unexpected numeric representation: {raw!r}")
                decision.update(status="included", mapping_basis=CN_PROXIES.get(label, "Direct labelled field"))
                value = Decimal(raw.replace(",", ""))
                start = START if concepts[native]["period_type"] == "duration" else None
                unit = "per_share" if label in eps else "currency"
                facts.append({"case_id": case_id, "issuer_id": issuer, "statement": SECTION[section],
                              "concept": native, "period": f"{start}/{END}" if start else END,
                              "period_start": start, "period_end": END, "scope": "consolidated",
                              "currency": "CNY", "unit": unit, "value_base": format(value, "f"),
                              "source": source, "reference_version": "r00-v2"})
                if label in eps:
                    diagnostics.append({"case_id": case_id, "type": "pdf_eps_precision_check",
                                        "label": label, "finar_value": str(value), **eps[label],
                                        "agrees": Decimal(eps[label]["pdf_value"]) == value})
            expected_concepts = {name for pairs in CROSSWALK.values() for name in pairs.values()}
            if seen != expected_concepts:
                raise ValueError(f"Source labels absent for {case_id}: {expected_concepts - seen}")
    files[VISIBLE / "cases.jsonl"] = lines(cases)
    files[VISIBLE / "sample.json"] = document({
        "dataset": "SAIFS-AiHub/FinAR-Bench", "revision": REVISION, "split": "dev", "seed": 42,
        "sample_unit": "issuer", "algorithm": "random.Random(42).sample(sorted(company_codes), 4)",
        "candidate_order": candidates, "sampled_order": chosen, "eligibility_exclusions": [],
        "eligible_not_drawn": [c for c in candidates if c not in chosen], "source_sha256": SOURCE_SHA,
    })
    files[REFERENCE / "native_columns.json"] = document({
        "method": "Read literal dictionary columns returned by each pinned CN statement row builder; "
                  "the exporter writes these row dictionaries directly to CN_FIN_IS, CN_FIN_BS, CN_FIN_CF. "
                  "Map literal keys through FIELD_MAP. An always-None expression is unexposed.",
        "exporter_source_sha256": {arm: {"path": relative(script), "sha256": digest(script.read_bytes())}
                                   for arm, script in EXPORTERS.items()},
        "upstream_revision": UPSTREAM_REVISION, "adapter_sha256": digest(ADAPTER.read_bytes()),
        "workbook_columns": native_contract,
        "shared_exposed_concepts": {SECTION[sec]: sorted(vals) for sec, vals in common.items()},
    })
    files[REFERENCE / "facts.jsonl"] = lines(facts)
    files[REFERENCE / "row_coverage.jsonl"] = lines(coverage)
    files[REFERENCE / "source_checks.jsonl"] = lines(diagnostics)
    files[REFERENCE / "conventions.json"] = document({
        "reference_version": "r00-v2", "gold": "Published dev.txt XBRL-derived FY2023 numbers",
        "included": "Direct FinAR numeric rows mapped to fields in both arms' canonical contract. "
                    "Preserve all signed values, including published zeros. No computed or inferred amounts.",
        "zero_policy": "FinAR standardized zero values may correspond to a blank printed in the PDF. "
                       "This experiment scores agreement with published FinAR values.",
        "crosswalk": CROSSWALK, "cn_reporting_proxies": CN_PROXIES,
        "accounting_semantics": {
            "total_equity": "Use consolidated 股东权益合计. The two CN exporters prefer parent-attributable "
                            "PARESHARRIGH and may therefore disagree with this consolidated reference.",
            "cost_of_revenue": "Use 营业成本. Both CN exporters prefer 营业总成本, which includes other expenses.",
            "income_tax_expense": "Preserve the published tax expense or benefit sign.",
        },
        "version_history": "v2 supersedes v1 before either arm was run. The four PDF inputs and sampling "
                           "order are unchanged. v2 intersects the actual canonical columns of both pinned exporters "
                           "and preserves whitespace when inspecting printed EPS precision.",
        "period": "Instant or full calendar year according to the frozen project taxonomy. "
                  "Cash and cash equivalents at end of period is an instant.",
        "unit": "currency = CNY yuan. per_share = CNY yuan per share. No rounding, scaling or tolerance.",
        "scope": "Consolidated. See each PDF section heading and currency declaration in source_checks.jsonl.",
        "precision": "Primary reference uses dataset precision. PDF EPS checks are descriptive and never change inclusion.",
        "source_files_sha256": {relative(f): digest(f.read_bytes()) for f in (TAXONOMY, ADAPTER)},
    })
    lock = {relative(path): digest(buf) for path, buf in files.items()}
    files[VISIBLE / "freeze.json"] = document({"reference_version": "r00-v2", "freeze_program_sha256":
        digest(Path(__file__).read_bytes()), "files_sha256": lock, "case_count": len(cases),
        "reference_field_counts": dict(Counter(r["case_id"] for r in facts))})
    publish(files)
    return len(cases), len(facts)


if __name__ == "__main__":
    n, m = freeze()
    print(f"Frozen {n} FinAR companies and {m} labeled FY2023 fields. Registry: {relative(VISIBLE)}/freeze.json")
