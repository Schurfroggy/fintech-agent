# N01：数值错误检测与误报控制

pilot：早期版本；compact：正式比较；is1_v1：待复核修复；is1_source_v2：原件与科目口径核对修复。

主要代码：`compact/run_n01.py`、`is1_source_v2/run_validation.py`。

这些文件是历史源码的逐字节副本，不宜直接从新目录执行。路径恢复、依赖、离线测试及在线运行限制见上一级 README。数据、结果、运行状态和授权回执不包含在本目录。

## 源码索引

| 本目录文件 | 历史来源 |
|---|---|
| `compact/build_transport.py` | `local-experiments/compact-v4/n01/build_transport.py` |
| `compact/finalize_n01.py` | `local-experiments/compact-v4/n01/finalize_n01.py` |
| `compact/n01_budget.py` | `local-experiments/compact-v4/n01/n01_budget.py` |
| `compact/n01_common.py` | `local-experiments/compact-v4/n01/n01_common.py` |
| `compact/n01_statistics.py` | `local-experiments/compact-v4/n01/n01_statistics.py` |
| `compact/n01_transport.py` | `local-experiments/compact-v4/n01/n01_transport.py` |
| `compact/run_n01.py` | `local-experiments/compact-v4/n01/run_n01.py` |
| `compact/test_n01.py` | `local-experiments/compact-v4/n01/test_n01.py` |
| `is1_source_v2/build_inputs.py` | `local-experiments/repairs/is1-source-v2-20261125/build_inputs.py` |
| `is1_source_v2/fetch_originals.py` | `local-experiments/repairs/is1-source-v2-20261125/fetch_originals.py` |
| `is1_source_v2/fetch_url.py` | `local-experiments/repairs/is1-source-v2-20261125/fetch_url.py` |
| `is1_source_v2/run_validation.py` | `local-experiments/repairs/is1-source-v2-20261125/run_validation.py` |
| `is1_source_v2/source_adapter.py` | `local-experiments/repairs/is1-source-v2-20261125/source_adapter.py` |
| `is1_source_v2/source_inventory.py` | `local-experiments/repairs/is1-source-v2-20261125/source_inventory.py` |
| `is1_source_v2/source_policy.py` | `local-experiments/repairs/is1-source-v2-20261125/source_policy.py` |
| `is1_source_v2/test_source_adapter.py` | `local-experiments/repairs/is1-source-v2-20261125/test_source_adapter.py` |
| `is1_v1/guarded_adapter.py` | `local-experiments/repairs/is1-v1-20261125/guarded_adapter.py` |
| `is1_v1/test_repair.py` | `local-experiments/repairs/is1-v1-20261125/test_repair.py` |
| `is1_v1/validate.py` | `local-experiments/repairs/is1-v1-20261125/validate.py` |
| `pilot/fetch_n01.py` | `local-experiments/src/fetch_n01.py` |
| `pilot/freeze_n01.py` | `local-experiments/src/freeze_n01.py` |
| `pilot/n01_methods.py` | `local-experiments/src/n01_methods.py` |
| `pilot/prepare_n01_tokenizer.py` | `local-experiments/src/prepare_n01_tokenizer.py` |
| `pilot/report_n01.py` | `local-experiments/src/report_n01.py` |
| `pilot/run_n01.py` | `local-experiments/src/run_n01.py` |
| `pilot/tests/test_n01_e00_data.py` | `local-experiments/tests/test_n01_e00_data.py` |
| `pilot/tests/test_n01_methods.py` | `local-experiments/tests/test_n01_methods.py` |
