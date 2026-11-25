# E01：财务文本证据核验

initial：初始版本；numeric_v2：负数解析与协议修复；numeric_v2/metric_v21：指标拆分；batch1_v21：修复后第一批及续跑；control：批次停止控制。

主要代码：`batch1_v21/run_batch.py`、`numeric_v2/metric_v21/metrics_v2_1.py`。

这些文件是历史源码的逐字节副本，不宜直接从新目录执行。路径恢复、依赖、离线测试及在线运行限制见上一级 README。数据、结果、运行状态和授权回执不包含在本目录。

## 源码索引

| 本目录文件 | 历史来源 |
|---|---|
| `batch1_v21/batch_budget.py` | `local-experiments/compact-v4/e01-batch1-v21/batch_budget.py` |
| `batch1_v21/batch_common.py` | `local-experiments/compact-v4/e01-batch1-v21/batch_common.py` |
| `batch1_v21/batch_transport.py` | `local-experiments/compact-v4/e01-batch1-v21/batch_transport.py` |
| `batch1_v21/continuation/finalize_unsent.py` | `local-experiments/compact-v4/e01-batch1-v21/unsent-continuation/finalize_unsent.py` |
| `batch1_v21/continuation/resume_budget.py` | `local-experiments/compact-v4/e01-batch1-v21/unsent-continuation/resume_budget.py` |
| `batch1_v21/continuation/resume_common.py` | `local-experiments/compact-v4/e01-batch1-v21/unsent-continuation/resume_common.py` |
| `batch1_v21/continuation/resume_transport.py` | `local-experiments/compact-v4/e01-batch1-v21/unsent-continuation/resume_transport.py` |
| `batch1_v21/continuation/run_unsent.py` | `local-experiments/compact-v4/e01-batch1-v21/unsent-continuation/run_unsent.py` |
| `batch1_v21/finalize_batch.py` | `local-experiments/compact-v4/e01-batch1-v21/finalize_batch.py` |
| `batch1_v21/run_batch.py` | `local-experiments/compact-v4/e01-batch1-v21/run_batch.py` |
| `batch1_v21/test_batch.py` | `local-experiments/compact-v4/e01-batch1-v21/test_batch.py` |
| `control/pause_after_batch.py` | `local-experiments/compact-v4/e01-control/pause_after_batch.py` |
| `initial/e01_budget.py` | `local-experiments/compact-v4/e01/e01_budget.py` |
| `initial/e01_common.py` | `local-experiments/compact-v4/e01/e01_common.py` |
| `initial/e01_statistics.py` | `local-experiments/compact-v4/e01/e01_statistics.py` |
| `initial/e01_transport.py` | `local-experiments/compact-v4/e01/e01_transport.py` |
| `initial/finalize_e01.py` | `local-experiments/compact-v4/e01/finalize_e01.py` |
| `initial/run_e01.py` | `local-experiments/compact-v4/e01/run_e01.py` |
| `initial/test_e01.py` | `local-experiments/compact-v4/e01/test_e01.py` |
| `numeric_v2/audit_dev_negatives.py` | `local-experiments/repairs/e01-numeric-v2-20261125/audit_dev_negatives.py` |
| `numeric_v2/candidate_v2_1.py` | `local-experiments/repairs/e01-numeric-v2-20261125/candidate_v2_1.py` |
| `numeric_v2/contract_v2.py` | `local-experiments/repairs/e01-numeric-v2-20261125/contract_v2.py` |
| `numeric_v2/dev_budget.py` | `local-experiments/repairs/e01-numeric-v2-20261125/dev_budget.py` |
| `numeric_v2/dev_common.py` | `local-experiments/repairs/e01-numeric-v2-20261125/dev_common.py` |
| `numeric_v2/dev_transport.py` | `local-experiments/repairs/e01-numeric-v2-20261125/dev_transport.py` |
| `numeric_v2/methods_v2.py` | `local-experiments/repairs/e01-numeric-v2-20261125/methods_v2.py` |
| `numeric_v2/metric_v21/contract_v2_1.py` | `local-experiments/repairs/e01-numeric-v2-20261125/metric-refinement-v2_1/contract_v2_1.py` |
| `numeric_v2/metric_v21/metrics_v2_1.py` | `local-experiments/repairs/e01-numeric-v2-20261125/metric-refinement-v2_1/metrics_v2_1.py` |
| `numeric_v2/metric_v21/replay.py` | `local-experiments/repairs/e01-numeric-v2-20261125/metric-refinement-v2_1/replay.py` |
| `numeric_v2/metric_v21/test_metrics.py` | `local-experiments/repairs/e01-numeric-v2-20261125/metric-refinement-v2_1/test_metrics.py` |
| `numeric_v2/metrics_v2.py` | `local-experiments/repairs/e01-numeric-v2-20261125/metrics_v2.py` |
| `numeric_v2/run_dev.py` | `local-experiments/repairs/e01-numeric-v2-20261125/run_dev.py` |
| `numeric_v2/test_candidate.py` | `local-experiments/repairs/e01-numeric-v2-20261125/test_candidate.py` |
| `numeric_v2/test_dev.py` | `local-experiments/repairs/e01-numeric-v2-20261125/test_dev.py` |
| `numeric_v2/test_v2.py` | `local-experiments/repairs/e01-numeric-v2-20261125/test_v2.py` |
