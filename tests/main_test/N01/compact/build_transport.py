"""Create a transparent N01 adapter of the accepted calibration HTTP transport.

Only gate imports, experiment path and reservation policy differ. All counting,
payload, timeout, nonthinking checks, response recording and settlement are reused.
"""
from pathlib import Path
import difflib
import hashlib
import json

HERE = Path(__file__).resolve().parent


def adapted():
    original = (HERE.parent / "online/transport.py").read_text()
    result = original.replace("from online_common import CONFIG, DESIGN, ONLINE_ROOT", "from n01_common import CONFIG, DESIGN, ONLINE_ROOT")
    result = result.replace('CAL_ARM_CAP = {"N-L": 2, "N-H": 2, "E-F1": 2, "E-A1": 6}\n', '')
    start, end = result.index("def reservation_check("), result.index("def make_body(")
    result = result[:start] + "from n01_budget import reservation_check\n\n\n" + result[end:]
    result = result.replace('assert run.parent == ONLINE_ROOT / "ONLINE-CAL"', 'assert run.parent == ONLINE_ROOT / "N01"')
    return original, result


if __name__ == "__main__":
    original, result = adapted()
    with (HERE / "n01_transport.py").open("x") as stream:
        stream.write(result)
    with (HERE / "transport-adaptation.diff").open("x") as stream:
        stream.write("".join(difflib.unified_diff(original.splitlines(True), result.splitlines(True), fromfile="online/transport.py", tofile="n01/n01_transport.py")))
    print(json.dumps({"source_sha256": hashlib.sha256(original.encode()).hexdigest(), "adapter_sha256": hashlib.sha256(result.encode()).hexdigest()}))
