"""Final standalone candidate: same v2 prompts, refined independent metrics.

Import this entry for a separately authorized future run; never monkey-patch the
frozen E01 runner. Importing performs no inference and does not change state.
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / "metric-refinement-v2_1"))
import contract_v2_1 as contract
import metrics_v2_1 as metrics
import methods_v2 as methods

assert contract.FINAL == methods.contract.FINAL
VERSION = contract.VERSION
assess = contract.assess
source_numbers = contract.source_numbers
initial = methods.initial
next_messages = methods.next_messages
open_ids = methods.open_ids
score = metrics.score
aggregate = metrics.aggregate
