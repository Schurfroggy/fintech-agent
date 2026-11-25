"""N00 paired deterministic checks against one shared, unchanged filing index.

The production workflow obtains cells via check_fact before check_rules. We use
that same preparation for both arms. N-R exposes only rule findings; N-A adds
the cached fact findings. Thus N-R's cells are not selected using reference
answers or a separately written matching algorithm. This module has no model
client, network call, file writer, or modification of production source code.
The caller installs its offline/write guards before invoking it.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter, defaultdict
from dataclasses import asdict, is_dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from finreader.audit import checks
from finreader.audit.filing import Filing
from finreader.audit.models import Cell, Finding
from finreader.audit.sec_filing import SecHtmlFiling
from finreader.filing_source import PdfSource, SecHtmlSource

METHOD_VERSION = 'n00-full-methods/1.0'
RULE_IDS = ('BS1', 'BS2', 'IS1', 'CF1', 'CF2', 'CROSS1')
REPO = Path(__file__).resolve().parents[2]


def serialize(value: Any) -> Any:
    """Preserve Decimal precision and native evidence fields in plain JSON."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError('Nonfinite value cannot be exported')
        return str(value)
    if isinstance(value, Path):
        return str(value.relative_to(REPO)) if value.is_relative_to(REPO) else str(value)
    if is_dataclass(value):
        return serialize(asdict(value))
    if isinstance(value, dict):
        return {str(k): serialize(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [serialize(v) for v in value]
    return value


def fingerprint(value: Any) -> str:
    payload = json.dumps(serialize(value), ensure_ascii=False, sort_keys=True,
                         separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest()


def _cell_record(fact_id: str, cell: Cell) -> dict:
    return {'fact_id': fact_id, **serialize(cell), 'value': str(cell.value),
            'resolution': str(cell.resolution)}


def _finding_record(kind: str, target: str, finding: Finding, **extra) -> dict:
    return {'kind': kind, 'target_id': target,
            'fact_id': target if kind == 'fact' else None,
            'rule_id': target if kind == 'rule' else None,
            **serialize(finding), **extra}


def _rules_with_trace(facts: dict, cells: dict) -> list[dict]:
    """Execute native rules and annotate their input IDs without altering them."""
    rules = checks.check_rules(facts, cells)
    if tuple(rule[0] for rule in rules) != RULE_IDS:
        raise ValueError('Production rule set differs from frozen N00 six-rule set')
    grouped = defaultdict(list)
    for fact in checks.primary_facts(facts):
        # Match check_rules' exclusion of cash-flow net_income exactly.
        if fact['statement'] == 'cash_flow_statement' and fact.get('canonical_name') == 'net_income':
            continue
        grouped[fact.get('canonical_name')].append(fact['fact_id'])
    specs = {code: (left, terms) for code, _, left, terms in checks._RULES}
    output = []
    for rule_id, title, finding in rules:
        left, terms = specs[rule_id]
        operands = {name: list(grouped[name]) for name in [left, *(name for name, _ in terms)]}
        output.append(_finding_record('rule', rule_id, finding, title=title,
                                      candidate_fact_ids=operands))
    return output


def _run_with_filing(reader: dict, filing, source: PdfSource | SecHtmlSource | None = None,
                     index_elapsed_ms: float = 0.0) -> dict:
    """Internal entry point also used by invented, independently specified fixtures."""
    if reader.get('schema_version') != 'reader.v1.0':
        raise ValueError('N00 requires reader.v1.0')
    reader_before = fingerprint(reader)
    facts = checks.collect_facts(reader)
    begin = time.perf_counter()
    factual, cells = {}, {}
    for key, fact in facts.items():
        finding, cell = checks.check_fact(filing, fact)
        factual[key] = finding
        if cell is not None:
            cells[key] = cell
    matching_elapsed_ms = (time.perf_counter() - begin) * 1000
    cell_records = [_cell_record(key, cells[key]) for key in sorted(cells)]
    shared_fingerprint = fingerprint(cell_records)
    arms = {}
    for arm_id in ('N-R', 'N-A'):
        begin = time.perf_counter()
        rule_records = _rules_with_trace(facts, cells)
        fact_records = ([_finding_record('fact', key, factual[key]) for key in facts]
                        if arm_id == 'N-A' else [])
        records = fact_records + rule_records
        arms[arm_id] = {
            'method_version': METHOD_VERSION,
            'status': 'completed',
            'reader_fingerprint': reader_before,
            'shared_cells_sha256': shared_fingerprint,
            'findings': records,
            'status_counts': dict(Counter(r['status'] for r in records)),
            'fact_findings': len(fact_records),
            'rule_findings': len(rule_records),
            'elapsed_ms': round((time.perf_counter() - begin) * 1000, 3),
            'model_calls': 0,
            'tokens': 0,
        }
    nr_rules = arms['N-R']['findings']
    na_rules = [r for r in arms['N-A']['findings'] if r['kind'] == 'rule']
    if fingerprint(nr_rules) != fingerprint(na_rules):
        raise RuntimeError('Paired arms produced different native rule findings')
    if fingerprint(reader) != reader_before:
        raise RuntimeError('Native checks changed the ReaderResult input')
    if fingerprint([_cell_record(key, cells[key]) for key in sorted(cells)]) != shared_fingerprint:
        raise RuntimeError('Native checks changed shared source cells')
    return {
        'method_version': METHOD_VERSION,
        'shared': {
            'source': serialize(source),
            'source_kind': 'sec_html' if isinstance(source, SecHtmlSource) else 'pdf' if source else 'fixture',
            'source_index': {'year': filing.year, 'fiscal_ends': filing.fiscal_ends,
                             'indexed_cells': len(filing.cells)},
            'reader_fingerprint': reader_before,
            'fact_count': len(facts),
            'primary_numeric_fact_count': len(checks.primary_facts(facts)),
            'matched_cell_count': len(cells),
            'cells': cell_records,
            'shared_cells_sha256': shared_fingerprint,
            'rule_ids': list(RULE_IDS),
            'rules_identical_between_arms': True,
            'index_elapsed_ms': round(index_elapsed_ms, 3),
            'matching_elapsed_ms': round(matching_elapsed_ms, 3),
            'timing_note': 'Index construction and native check_fact-based cell preparation are shared; arm timing covers native check_rules and finding materialization only. These timings are not independent end-to-end arm latencies.',
            'cell_preparation': 'Native check_fact on all Reader facts, exactly as production workflow; include every non-None returned Cell even when the fact status is difference. N-R receives no fact Finding outputs.',
        },
        'arms': arms,
    }


def run_n00_conditions(reader: dict, source: PdfSource | SecHtmlSource) -> dict:
    """Run N-R and N-A once on the same source index and native matched cells.

    Returns JSON-serializable {method_version, shared, arms}. Exceptions remain
    visible to the caller, which records an execution failure for both arms.
    Review findings are valid method outputs, not execution failures.
    """
    if not isinstance(source, (PdfSource, SecHtmlSource)):
        raise TypeError('source must be the native PdfSource or SecHtmlSource')
    begin = time.perf_counter()
    filing = SecHtmlFiling(source) if isinstance(source, SecHtmlSource) else Filing(source)
    elapsed = (time.perf_counter() - begin) * 1000
    return _run_with_filing(reader, filing, source, elapsed)
