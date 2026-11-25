# N00：离线链路预检与原生数值审计校准

legacy：早期预检、完整离线验证、评分与回归测试。

主要代码：`legacy/run_preflight.py`、`legacy/run_n00_full.py`。

这些文件是历史源码的逐字节副本，不宜直接从新目录执行。路径恢复、依赖、离线测试及在线运行限制见上一级 README。数据、结果、运行状态和授权回执不包含在本目录。

## 源码索引

| 本目录文件 | 历史来源 |
|---|---|
| `legacy/n00_full_methods.py` | `local-experiments/src/n00_full_methods.py` |
| `legacy/n00_full_reference.py` | `local-experiments/src/n00_full_reference.py` |
| `legacy/n00_full_runtime.py` | `local-experiments/src/n00_full_runtime.py` |
| `legacy/preflight_cn.py` | `local-experiments/src/preflight_cn.py` |
| `legacy/preflight_us.py` | `local-experiments/src/preflight_us.py` |
| `legacy/run_n00_full.py` | `local-experiments/src/run_n00_full.py` |
| `legacy/run_preflight.py` | `local-experiments/src/run_preflight.py` |
| `legacy/score_n00_full.py` | `local-experiments/src/score_n00_full.py` |
| `legacy/tests/test_n00_full_methods.py` | `local-experiments/tests/test_n00_full_methods.py` |
| `legacy/tests/test_preflight.py` | `local-experiments/tests/test_preflight.py` |
| `legacy/tests/test_score_n00_full.py` | `local-experiments/tests/test_score_n00_full.py` |
| `legacy/validate_n00_full.py` | `local-experiments/src/validate_n00_full.py` |
| `legacy/validate_preflight.py` | `local-experiments/src/validate_preflight.py` |
