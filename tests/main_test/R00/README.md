# R00：财报读取开发集校准

pilot：早期版本；compact：新版评分与校准；cashflow_repair：现金流与期间解析修复回归。

主要代码：`compact/run_r00.py`、`compact/r00_scoring_v2.py`。

这些文件是历史源码的逐字节副本，不宜直接从新目录执行。路径恢复、依赖、离线测试及在线运行限制见上一级 README。数据、结果、运行状态和授权回执不包含在本目录。

## 源码索引

| 本目录文件 | 历史来源 |
|---|---|
| `cashflow_repair/run_regression.py` | `local-experiments/repairs/r00-cashflow-20261124T144725Z/run_regression.py` |
| `cashflow_repair/run_tests.py` | `local-experiments/repairs/r00-cashflow-20261124T144725Z/run_tests.py` |
| `cashflow_repair/tests/test_cn_text_repair.py` | `local-experiments/repairs/r00-cashflow-20261124T144725Z/tests/test_cn_text_repair.py` |
| `cashflow_repair/tests/test_page_ranges.py` | `local-experiments/repairs/r00-cashflow-20261124T144725Z/tests/test_page_ranges.py` |
| `cashflow_repair/tests/test_reader_periods.py` | `local-experiments/repairs/r00-cashflow-20261124T144725Z/tests/test_reader_periods.py` |
| `compact/freeze_r00.py` | `local-experiments/compact-v4/freeze_r00.py` |
| `compact/r00_runtime.py` | `local-experiments/compact-v4/r00_runtime.py` |
| `compact/r00_scoring.py` | `local-experiments/compact-v4/r00_scoring.py` |
| `compact/r00_scoring_v2.py` | `local-experiments/compact-v4/r00_scoring_v2.py` |
| `compact/run_r00.py` | `local-experiments/compact-v4/run_r00.py` |
| `compact/test_r00_scoring.py` | `local-experiments/compact-v4/test_r00_scoring.py` |
| `compact/test_r00_scoring_v2.py` | `local-experiments/compact-v4/test_r00_scoring_v2.py` |
| `compact/validate_r00.py` | `local-experiments/compact-v4/validate_r00.py` |
| `pilot/fetch_r00.py` | `local-experiments/src/fetch_r00.py` |
| `pilot/freeze_r00.py` | `local-experiments/src/freeze_r00.py` |
| `pilot/freeze_r00_v1.py` | `local-experiments/src/freeze_r00_v1.py` |
| `pilot/read_r00.py` | `local-experiments/src/read_r00.py` |
| `pilot/run_r00.py` | `local-experiments/src/run_r00.py` |
| `pilot/score_r00.py` | `local-experiments/src/score_r00.py` |
| `pilot/tests/test_freeze_r00.py` | `local-experiments/tests/test_freeze_r00.py` |
| `pilot/tests/test_score_r00.py` | `local-experiments/tests/test_score_r00.py` |
| `pilot/validate_r00.py` | `local-experiments/src/validate_r00.py` |
