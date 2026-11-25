"""Single fixed-retrieval numerical diagnostic; no gold, executable model code, or inference calls."""
import ast
import operator
import re
from collections import Counter
from decimal import Decimal
from fractions import Fraction

import e00_calibration as v1
import e00_v2_methods as v2

FINAL = (
    'Numerical verification. Return a compact one-line JSON object with exactly y,e,o,c,r. '
    'For "entailed" or "refuted", supply a calculation even if the claim states a single number. '
    'y is the label; e lists full evidence IDs. In o give the reported input numbers in one '
    'group ["source_id","unit",[numbers]] per source and unit. Choose the rows bearing on the claim, '
    'respecting their labels, scope and date; a total requires all its contributing items or a '
    'sufficient numerical bound. Use the printed values including signs. '
    'c is a short arithmetic expression, r is the numerical result YOU obtained. '
    'G1[1] means the first value of group 1; sum(G1) sums all its values. Use only '
    '+, -, *, /, parentheses, sum(Gn), or round(expression,0..8). Round only when justified. '
    'Conversion constants 1,100,1000,1000000 are permitted. Include all and only used inputs. '
    'Example syntax: "c":"sum(G1)-G2[1]","r":"12.50". '
    'If the supplied document blocks cannot establish the claim, use y="review", '
    'o=[], c=null, r=null. Give no explanations or quotations.'
)
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
SOURCE_NUMBER = re.compile(r"(?<![\w.,])(?:\(\s*\$?\s*(" + NUMBER + r")\s*\)|([+\-−]?\$?" + NUMBER + r"))(?!\w|[.,]\d)")
GROUP = re.compile(r"G([1-9]\d*)\Z")
OPS = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul, ast.Div:operator.truediv}


def fixed_messages(visible):
    ids = [row["id"] for row in v1.ranked(visible)[:5]]
    user = v1.prefix(visible) + "\n\n" + v1.evidence(visible, ids) + "\n\n" + FINAL
    return [{"role":"system","content":v2.SYSTEM}, {"role":"user","content":user}], ids


def amount(value):
    text = str(value).strip().replace("−", "-")
    if len(text)>64 or not re.fullmatch(r"[+-]?(?:" + NUMBER + r")",text):
        raise ValueError("Expected a finite signed decimal in printed units")
    return Fraction(Decimal(text.replace(",","")))


def source_numbers(text):
    values = Counter()
    for match in SOURCE_NUMBER.finditer(text):
        parenthesized, signed = match.groups()
        value = -amount(parenthesized) if parenthesized else amount(signed.replace("$",""))
        values[value] += 1
    return values


def compute(expression, groups):
    """Evaluate only numerical syntax; no Python expression is compiled or executed."""
    if not isinstance(expression,str) or not 0<len(expression.strip())<=512:
        raise ValueError("Missing or oversized numerical expression")
    try:
        node = ast.parse(expression.strip(),mode="eval").body
    except (SyntaxError,RecursionError) as exc:
        raise ValueError("Invalid numerical expression syntax") from exc
    if sum(1 for _ in ast.walk(node))>180:
        raise ValueError("Expression exceeds diagnostic complexity limit")
    used=set()

    def group_index(ref):
        m=GROUP.fullmatch(ref.id) if isinstance(ref,ast.Name) else None
        if not m or int(m[1])>len(groups):
            raise ValueError("Unknown operand group")
        return int(m[1])-1

    def integer(literal):
        if not isinstance(literal,ast.Constant) or type(literal.value) is not int:
            raise ValueError("Expected an integer index or scalar")
        return literal.value

    def visit(n):
        if isinstance(n,ast.Subscript):
            g=group_index(n.value)
            index=integer(n.slice)-1
            if not 0<=index<len(groups[g]):
                raise ValueError("Unknown operand index")
            used.add((g,index))
            return groups[g][index]
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and not n.keywords:
            if n.func.id=="sum" and len(n.args)==1:
                g=group_index(n.args[0])
                used.update((g,j) for j in range(len(groups[g])))
                return sum(groups[g],Fraction(0))
            if n.func.id=="round" and len(n.args)==2:
                precision=integer(n.args[1])
                if 0<=precision<=8:
                    return round(visit(n.args[0]),precision)
        if isinstance(n,ast.BinOp) and type(n.op) in OPS:
            left,right=visit(n.left),visit(n.right)
            if isinstance(n.op,ast.Div) and not right:
                raise ValueError("Division by zero")
            return OPS[type(n.op)](left,right)
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.UAdd,ast.USub)):
            value=visit(n.operand)
            return -value if isinstance(n.op,ast.USub) else value
        if isinstance(n,ast.Constant) and integer(n) in {1,100,1000,1000000}:
            return Fraction(n.value)
        raise ValueError("Unsupported numerical syntax or free-standing input")
    value=visit(node)
    if used!={(g,j) for g,vals in enumerate(groups) for j in range(len(vals))}:
        raise ValueError("Calculation omits reported operands")
    return value


def decode(raw, shown, visible):
    obj=v2.document(raw)
    if set(obj)!={"y","e","o","c","r"}:
        raise ValueError("Expected label, citations, operands, calculation and result")
    canonical=v2.decode_answer({k:obj[k] for k in ("y","e","o","c")},shown)
    if canonical["label"]=="review":
        if obj["o"] or obj["c"] is not None or obj["r"] is not None:
            raise ValueError("An explicit abstention uses empty operands and null calculation/result")
        return canonical
    if not canonical["evidence_ids"] or not canonical["operands"] or obj["r"] is None:
        raise ValueError("Numerical verdict requires citations, operands and result")
    sources={doc["id"]:doc["text"] for doc in visible["documents"] if doc["id"] in shown}
    groups=[]
    for ident,unit,raw_values in obj["o"]:
        if ident not in sources:
            raise ValueError("Cited original is missing")
        values=[amount(s) for s in raw_values]
        if Counter(values)-source_numbers(sources[ident]):
            raise ValueError("A reported operand is absent from the cited original")
        groups.append(values)
    if compute(obj["c"],groups)!=amount(obj["r"]):
        raise ValueError("Recomputed value differs from the submitted result")
    canonical["calculation"]=obj["c"]+" = "+str(obj["r"])
    return canonical
