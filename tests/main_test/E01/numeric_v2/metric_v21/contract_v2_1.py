"""Independent numeric-v2 contract; bounded verification only, no agent tools.

Preserves all earlier contracts/results. Label extraction is independent of
schema, provenance and arithmetic validity. This does not certify semantics.
"""
import ast
from collections import Counter
from fractions import Fraction
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "local-experiments/src"))
import e00_numeric_contract as v1
import e00_v2_methods as wire

VERSION = "numeric-contract/2.1-metric-separation"
NUMBER = v1.NUMBER
SOURCE_NUMBER = re.compile(r"(?<![\w.,])(?:\([ \t]*\$?[ \t]*("+NUMBER+r")[ \t]*(?:\|[ \t]*)?\)|([+\-−]?\$?"+NUMBER+r"))(?!\w|[.,]\d)")
NAME = re.compile(r"[a-z][a-z0-9_]{0,15}\Z")
FINAL = (
    'Return one compact JSON object with exactly y,e,o,c. y is entailed/refuted/review; '
    'e lists full source IDs. o maps short variable names to [source_id,unit,printed_value]. '
    'Use signed printed numbers: parentheses mean negative, including ( 1.2 | ). '
    'Example: "o":{"a":["C1","USD","-10"],"b":["C2","USD","-3"]}. '
    'c is a list of calculations, each [expression,YOUR_result,decimal_places,result_unit]. '
    'Example: "c":[["(b-a)/abs(a)*100","70.00",2,"percent"]]. '
    'Expressions use named variables, +,-,*,/,parentheses,abs(x); constants only 0,1,100,1000,1000000. '
    'decimal_places is null for exact comparison or integer 0..8 for final rounding (nearest, ties-to-even). '
    'Declare precision justified by the claim; never round merely to conceal an incorrect result. '
    'Use separate calculation entries when multiple figures must be checked; use all and only needed variables. '
    'For a directly stated number use its variable as the expression. Match entity, date, scope and units. '
    'Only an explicit if/assuming clause in the claim may supply a hypothetical input: '
    '["HYP",unit,value,"verbatim entire conditional clause before comma/then/semicolon/sentence end"]. '
    'Otherwise every operand must occur in its cited full source. Never treat a claimed conclusion as a source fact. '
    'Cite at least one filing source and use at least one filing operand. '
    'For review use o={} and c=[]. Omit prose. No external calculation tool is available.'
)


def source_numbers(text):
    """Recognize one adjacent closing-parenthesis cell; never join rows/values."""
    found = Counter()
    for line in text.splitlines():
        for match in SOURCE_NUMBER.finditer(line):
            parenthesized, signed = match.groups()
            value = -v1.amount(parenthesized) if parenthesized else v1.amount(signed.replace("$", ""))
            found[value] += 1
    return found


def conditional_clauses(claim):
    # Deliberately conservative: numeric commas and decimal points stay intact.
    clauses = []
    for match in re.finditer(r"\b(?:if|assuming)\b", claim, re.I):
        tail = claim[match.start():]
        end = re.search(r",(?!\d{3}(?:\D|$))|;|\bthen\b|(?<!\d)[.!?]|[.!?](?!\d)", tail, re.I)
        clauses.append((tail[:end.start()] if end else tail).strip())
    return clauses


def compute(expression, variables):
    if not isinstance(expression, str) or not 0 < len(expression) <= 512:
        raise ValueError("invalid_expression_length")
    try:
        node = ast.parse(expression, mode="eval").body
    except (SyntaxError, RecursionError) as exc:
        raise ValueError("invalid_expression_syntax") from exc
    if sum(1 for _ in ast.walk(node)) > 180:
        raise ValueError("expression_too_complex")
    used = set()
    def visit(n):
        if isinstance(n, ast.Name) and n.id in variables:
            used.add(n.id)
            return variables[n.id]
        if isinstance(n, ast.Constant) and type(n.value) is int and n.value in {0, 1, 100, 1000, 1000000}:
            return Fraction(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in v1.OPS:
            a, b = visit(n.left), visit(n.right)
            if isinstance(n.op, ast.Div) and b == 0:
                raise ValueError("division_by_zero")
            return v1.OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            value = visit(n.operand)
            return -value if isinstance(n.op, ast.USub) else value
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "abs"
                and len(n.args) == 1 and not n.keywords):
            return abs(visit(n.args[0]))
        raise ValueError("unsupported_expression_or_variable")
    value = visit(node)
    if not used:
        raise ValueError("calculation_without_operand")
    return value, used


def schema(obj, kind):
    if set(obj) != {"y", "e", "o", "c"} or obj["y"] not in {"entailed", "refuted", "review"}:
        raise ValueError("invalid_keys_or_label")
    if not isinstance(obj["e"], list) or any(not isinstance(i, str) for i in obj["e"]) or len(obj["e"]) != len(set(obj["e"])):
        raise ValueError("invalid_citation_list")
    if kind == "ie":
        wire.decode_answer(obj, obj["e"])
        return
    if not isinstance(obj["o"], dict) or len(obj["o"]) > 24 or not isinstance(obj["c"], list) or len(obj["c"]) > 6:
        raise ValueError("invalid_operand_or_calculation_container")
    if obj["y"] == "review":
        if obj["o"] or obj["c"]:
            raise ValueError("review_requires_empty_calculations")
        return
    if not obj["e"] or not obj["o"] or not obj["c"]:
        raise ValueError("missing_numeric_evidence_or_calculation")
    for name, item in obj["o"].items():
        if not NAME.fullmatch(name) or name == "abs" or not isinstance(item, list) or len(item) not in {3, 4}:
            raise ValueError("invalid_named_operand")
        ident, unit, value = item[:3]
        if not isinstance(ident, str) or not isinstance(unit, str) or not unit.strip() or not isinstance(value, str):
            raise ValueError("invalid_operand_type")
        v1.amount(value)
        if (ident == "HYP" and (len(item) != 4 or not isinstance(item[3], str))) or (ident != "HYP" and len(item) != 3):
            raise ValueError("invalid_hypothesis_quote")
    for item in obj["c"]:
        if not isinstance(item, list) or len(item) != 4:
            raise ValueError("invalid_calculation_entry")
        expr, value, dp, unit = item
        if not isinstance(expr, str) or not isinstance(value, str) or not isinstance(unit, str) or not unit.strip():
            raise ValueError("invalid_calculation_type")
        v1.amount(value)
        if dp is not None and (type(dp) is not int or not 0 <= dp <= 8):
            raise ValueError("invalid_declared_precision")


def assess(raw, shown, visible, kind):
    result = {"version": VERSION, "label": None, "json_valid": False, "schema_valid": False,
              "source_valid": False, "calculation_valid": None if kind == "ie" else False,
              "operand_usage_valid": None if kind == "ie" else False, "contract_valid": False, "errors": [], "calculation_checks": [], "raw_unchanged": True}
    try:
        obj = wire.document(raw)
        result["json_valid"] = True
        # A malformed evidence/calculation cannot erase an unambiguous JSON label.
        label = obj.get("y")
        if isinstance(label, str) and label in {"entailed", "refuted", "review"}:
            result["label"] = label
        schema(obj, kind)
        result["schema_valid"] = True
    except (ValueError, TypeError, KeyError) as exc:
        result["errors"].append({"stage": "schema", "code": str(exc)[:160]})
        return result
    if result["label"] == "review":
        result["errors"].append({"stage": "decision", "code": "explicit_review"})
        return result
    sources = {d["id"]: d["text"] for d in visible["documents"] if d["id"] in shown}
    source_errors = []
    if not obj["e"] or not set(obj["e"]) <= set(sources):
        source_errors.append("missing_or_unopened_citation")
    variables = {}
    if kind == "numeric":
        used_sources, requested = set(), {}
        for name, item in obj["o"].items():
            ident, unit, value = item[:3]
            number = v1.amount(value)
            variables[name] = number
            if ident == "HYP":
                quote = item[3]
                if quote not in conditional_clauses(visible["claim"]) or number not in source_numbers(quote):
                    source_errors.append("hypothesis_not_in_explicit_condition:"+name)
            else:
                used_sources.add(ident)
                requested.setdefault(ident, Counter())[number] += 1
                if ident not in obj["e"] or ident not in sources:
                    source_errors.append("operand_not_in_cited_full_source:"+name)
        if not used_sources:
            source_errors.append("no_filing_operand")
        for ident, values in requested.items():
            if ident not in sources or values-source_numbers(sources[ident]):
                source_errors.append("operand_value_absent:"+ident)
    result["source_valid"] = not source_errors
    result["errors"].extend({"stage": "source", "code": e} for e in source_errors)
    if kind == "numeric":
        used, failed = set(), False
        for index, (expr, submitted, dp, unit) in enumerate(obj["c"]):
            try:
                exact, involved = compute(expr, variables)
                used.update(involved)
                expected = round(exact, dp) if dp is not None else exact
                matched = expected == v1.amount(submitted)
                result["calculation_checks"].append({"index": index, "expression": expr, "submitted": submitted,
                    "precision": dp, "unit": unit, "exact_fraction": str(exact), "expected_fraction": str(expected), "passed": matched})
                if not matched:
                    failed = True
                    result["errors"].append({"stage": "calculation", "code": "result_mismatch", "index": index})
            except (ValueError, ZeroDivisionError, TypeError) as exc:
                failed = True
                result["errors"].append({"stage": "calculation", "code": str(exc), "index": index})
        result["operand_usage_valid"] = used == set(variables)
        if not result["operand_usage_valid"]:
            result["errors"].append({"stage": "operand_usage", "code": "unused_operands", "names": sorted(set(variables)-used)})
        result["calculation_valid"] = not failed
    result["contract_valid"] = result["source_valid"] and (kind == "ie" or (result["calculation_valid"] and result["operand_usage_valid"]))
    return result
