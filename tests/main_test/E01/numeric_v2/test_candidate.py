"""Replayable final regression suite; historic budget is an isolated fixture."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import candidate_v2_1 as candidate
import test_v2
import test_dev
sys.path.insert(0, str(Path(__file__).resolve().parent / "metric-refinement-v2_1"))
import test_metrics


def main():
    # Reuse the unchanged boundary fixtures against the final checker, not v2.0.
    test_v2.c = candidate.contract
    test_v2.m = candidate.metrics
    prior = [e for e in test_dev.t.history() if e["experiment_id"] != "E-DEV-V2"]
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(m) for m in (test_v2, test_dev, test_metrics))
    with patch.object(test_dev.t, "history", return_value=prior):
        with (Path(__file__).resolve().parent / "final-tests.txt").open("x") as f:
            result = unittest.TextTestRunner(stream=f, verbosity=2).run(suite)
    print("Final tests:", result.testsRun, "failures:", len(result.failures), "errors:", len(result.errors))
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
