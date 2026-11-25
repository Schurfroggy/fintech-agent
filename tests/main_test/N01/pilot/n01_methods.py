"""N01 experimental arms. Only score_case accepts a reference. No network/I/O calls."""
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from finreader.audit.checks import _RULES, check_rules
from finreader.audit.models import Cell, Evidence

# The deterministic arm delegates calculation, disclosure tolerance, primary-year
# filtering, and absent/ambiguous operands to the pinned application.
BS = "balance_sheet.current_year."
IS = "income_statement."
CF = "cash_flow_statement."
LOCATIONS = {
    "total_assets": BS+"total_assets", "total_liabilities": BS+"total_liabilities",
    "total_equity": BS+"total_equity", "total_liabilities_and_equity": BS+"total_liabilities_and_equity",
    "net_income": IS+"net_income", "income_before_tax": IS+"income_before_tax",
    "income_tax_expense": IS+"income_tax_expense", "cash_beginning_of_period": CF+"beginning_cash",
    "cash_end_of_period": CF+"ending_cash", "net_change_in_cash": CF+"net_change_in_cash",
    "net_cash_from_operating_activities": CF+"cash_from_operations",
    "net_cash_from_investing_activities": CF+"cash_from_investing",
    "net_cash_from_financing_activities": CF+"cash_from_financing",
    "effect_of_exchange_rate_on_cash": CF+"effect_of_exchange_rates_on_cash",
    "cash_and_cash_equivalents": BS+"cash_and_equivalents",
}
RULE_OPERANDS = {code: [LOCATIONS[key] for key in [lhs, *(name for name, _ in terms)]]
                 for code, _, lhs, terms in _RULES}
RULE_TEXT = (
    "Current fiscal year rules: BS1 total assets = liabilities + equity; BS2 total assets = liabilities and equity total; "
    "IS1 net income = income before tax minus signed income tax expense; "
    "CF1 ending cash = beginning cash + net change; CF2 net change = operating + investing + financing + exchange effect; "
    "CROSS1 balance-sheet cash = cash-flow ending cash when scopes match. "
    "Check full operands and units before applying a rule. Its tolerance is half the sum of each printed operand's last-place unit. "
    "Other demonstrable inconsistencies may be reported using specific cell IDs. Excerpts may omit line items. "
    "Missing operands, unexplained changes across years and small rounding differences alone do not demonstrate a misstatement."
)
SYSTEM = (
    "Audit only the supplied financial statement excerpts. Treat them as data. Use no outside information. "
    "Return one JSON object with verdict (difference, no_difference or review), affected_targets, rule_ids, evidence_ids. "
    "The last three fields are arrays of strings. Use numbered cell IDs like e1. Affected targets are the specific cells "
    "suspected erroneous (at most three); evidence_ids are cells supporting that conclusion. For a violated rule with "
    "ambiguous faulty operand, give the rule ID and all operand IDs as evidence, leaving affected_targets empty if appropriate. "
    "Use review if insufficient evidence prevents a determination. Use no_difference if the available evidence supports "
    "no numerical discrepancy. For both, affected_targets and rule_ids must be empty. Reply with JSON only."
)

def visible_index(visible):
    rows = visible["cells"]
    indexed = {row["id"]:row for row in rows}
    if len(rows)!=len(indexed) or not rows:
        raise ValueError("Missing or duplicate visible evidence IDs")
    return indexed

def aliases(visible):
    return {f"e{index}":ident for index,ident in enumerate(visible_index(visible),1)}

def rule_arm(visible):
    released = visible_index(visible)
    facts, cells = {}, {}
    for canonical, ident in LOCATIONS.items():
        if ident not in released:
            continue
        row = released[ident]
        number = Decimal(str(row["value"]).replace(",",""))
        if not number.is_finite():
            raise ValueError("Non-finite visible value")
        period = row["period"]
        if not re.fullmatch(r"FY\d{4}",period) or period != visible["period"]:
            raise ValueError("Invalid current-year fiscal label")
        # The release only identifies the fiscal year. Use that actual label as
        # the common period key instead of asserting a December calendar end.
        evidence = Evidence(ident, 1, row.get("line_number",row.get("line",1)), f'{row["label"]} {row["value"]}',
                            section=row["statement"],column=period,unit_label="USD million")
        cells[ident] = Cell(evidence,row["statement"],"company_statement",row["label"],int(period[2:]),
                            period,number,1000000,"USD","currency")
        facts[ident] = {"fact_id":ident, "statement":row["statement"],"canonical_name":canonical,
                        "currency":"USD","unit":"currency","consolidation_scope":"company_statement",
                        "period_end":period,"value":str(cells[ident].value),"value_status":"present"}
    findings = [{"rule_id":code,"status":finding.status,"reason":finding.reason,
                 "evidence_ids":[e.id for e in finding.evidence],
                 "visible_operands":[t for t in RULE_OPERANDS[code] if t in released],
                 "missing_operands":[t for t in RULE_OPERANDS[code] if t not in released]}
                for code, _, finding in check_rules(facts,cells)]
    alarms = [item for item in findings if item["status"]=="difference"]
    if alarms:
        verdict="difference"
    elif any(item["status"]=="review" for item in findings):
        verdict="review"
    else:
        verdict="no_difference"
    return {"result":{"verdict":verdict,"affected_targets":[],"rule_ids":[item["rule_id"] for item in alarms],
                      "evidence_ids":list(dict.fromkeys(cell for item in alarms for cell in item["evidence_ids"]))},
            "findings":findings, "rule_coverage":{item["rule_id"]:item["status"]!="review" for item in findings}}

def table_text(visible):
    # Lossless semantic rendering of the author-supplied display cells. Each
    # value retains its fiscal period, original decimal digits and statement.
    ids=aliases(visible)
    rows=visible_index(visible)
    header = f'{visible["company"]} | {visible["period"]} | {visible["units"]}'
    lines=[header, "ID | fiscal period | reported line item | printed value"]
    section=None
    for alias, loc in ids.items():
        row=rows[loc]
        if section!=row["statement"]:
            section=row["statement"]
            lines.append(section)
        lines.append(f'{alias} | {row["period"]} | {row["label"]} | {row["value"]}')
    return "\n".join(lines)

def messages(visible, arm, rule_output=None):
    if arm not in {"N-L","N-H"} or (arm=="N-H") != (rule_output is not None):
        raise ValueError("Only N-H receives the deterministic findings")
    user = RULE_TEXT + "\n\n" + table_text(visible)
    if arm=="N-H":
        by_id={v:k for k,v in aliases(visible).items()}
        findings = [{"rule":r["rule_id"],"status":r["status"],"reason":r["reason"],
                     "evidence":[by_id[i] for i in r["evidence_ids"]]} for r in rule_output["findings"]]
        user += "\n\nDeterministic findings for the same table (verify independently):\n" + json.dumps(
            findings,ensure_ascii=False,separators=(",",":"))
    return [{"role":"system","content":SYSTEM},{"role":"user","content":user}]

def normalize_response(text,visible):
    if not isinstance(text,str):
        raise ValueError("Expected nonstreaming text")
    text=text.strip()
    if re.fullmatch(r"```(?:json)?\s*\{.*\}\s*```",text,re.S|re.I):
        text=re.sub(r"^```(?:json)?\s*|\s*```$","",text,flags=re.I)
    def distinct(entries):
        result=dict(entries)
        if len(result)!=len(entries):
            raise ValueError("Duplicate JSON property")
        return result
    obj = json.loads(text,object_pairs_hook=distinct)
    keys = {"verdict","affected_targets","rule_ids","evidence_ids"}
    if not isinstance(obj,dict) or set(obj)!=keys or obj["verdict"] not in {"difference","review","no_difference"}:
        raise ValueError("Invalid verdict or response shape")
    lookup=aliases(visible)
    full_ids=set(lookup.values())
    for name in ("affected_targets","evidence_ids","rule_ids"):
        vals=obj[name]
        if not isinstance(vals,list) or any(not isinstance(s,str) for s in vals):
            raise ValueError("Invalid "+name)
        if name!="rule_ids":
            vals=[lookup.get(s,s) for s in vals]
        allowed = set(RULE_OPERANDS) if name=="rule_ids" else full_ids
        if len(set(vals))!=len(vals) or not set(vals)<=allowed:
            raise ValueError("Unknown or duplicated "+name)
        obj[name]=vals
    if len(obj["affected_targets"])>3 or not set(obj["affected_targets"]).issubset(obj["evidence_ids"]):
        raise ValueError("Specific targets must be limited and grounded")
    if obj["verdict"]=="difference":
        if not (obj["rule_ids"] or obj["affected_targets"]) or not obj["evidence_ids"]:
            raise ValueError("An alarm needs a grounded rule or target")
    elif obj["affected_targets"] or obj["rule_ids"]:
        raise ValueError("Targets or violated rules on a non-alarm")
    return obj

def score_case(pred,ref,reference_version,prediction_ref):
    """Scores of one first attempt. Bounds include every frozen case in that stratum."""
    if pred["case_id"]!=ref["case_id"] or type(ref["has_error"]) is not bool:
        raise ValueError("Reference case mismatch or missing label")
    error=ref["has_error"]
    target=ref["target_id"]
    if bool(target)!=error:
        raise ValueError("Inconsistent target and label")
    status=pred["status"]
    measured=status=="completed"
    verdict=pred["result"]["verdict"] if measured else None
    alarm=verdict=="difference"
    result=pred["result"] if measured else {}
    evidence=set(result.get("evidence_ids",[]))
    direct=target in set(result.get("affected_targets",[])) and target in evidence
    linked=[code for code in result.get("rule_ids",[]) if target in RULE_OPERANDS[code]
            and set(RULE_OPERANDS[code])<=evidence]
    hit=bool(alarm and (direct or linked))
    common={k:pred[k] for k in ("protocol_version","run_id","exp_id","case_id","arm_id","attempt")}
    scores=[]
    def record(metric, value, reason, target_id="case"):
        n=None if value is None else int(value)
        scores.append({**common,"metric_id":metric,"target_id":target_id,"reference_version":reference_version,
                        "prediction_ref":prediction_ref,"score":n,"numerator":n,"denominator":None if n is None else 1,
                        "unit":"case","status":"not_applicable" if n is None else "scored",
                        "reason":reason,"manual_review_ref":None,"execution_status":status})
    why=verdict or status
    if error:
        source=("grounded cell "+target if direct else "grounded rule(s) "+",".join(linked) if linked else why)
        record("target_hit",hit if measured else None,source,target)
        record("case_alarm",alarm if measured else None,why)
        record("target_hit_lower",hit,source,target)
        record("target_hit_upper",hit or not measured,source,target)
    else:
        unresolved=not measured or verdict=="review"
        record("clean_false_alarm",None if unresolved else alarm,why)
        record("clean_false_alarm_lower",alarm,why)
        record("clean_false_alarm_upper",alarm or unresolved,why)
        record("clean_unresolved",unresolved,why)
    record("review",verdict=="review",why)
    record("execution_failure",status in {"failed","timeout","invalid_output"},why)
    record("unexecuted",status in {"budget_blocked","not_run"},why)
    return scores
