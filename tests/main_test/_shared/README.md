# _shared：跨实验共享模块

pilot：通用协议、传输、账本与数据读写；compact：共同运行环境与保护检查；data_tools：公开数据下载程序。

主要代码：`参见 source_manifest.json 中的原路径。`。

这些文件是历史源码的逐字节副本，不宜直接从新目录执行。路径恢复、依赖、离线测试及在线运行限制见上一级 README。数据、结果、运行状态和授权回执不包含在本目录。

## 源码索引

| 本目录文件 | 历史来源 |
|---|---|
| `compact/common.py` | `local-experiments/compact-v4/common.py` |
| `compact/guard_fixture.py` | `local-experiments/compact-v4/guard_fixture.py` |
| `data_tools/fetch_full_audit_cn.py` | `local-experiments/src/fetch_full_audit_cn.py` |
| `data_tools/fetch_full_core.py` | `local-experiments/src/fetch_full_core.py` |
| `data_tools/fetch_full_ledger_finmr.py` | `local-experiments/src/fetch_full_ledger_finmr.py` |
| `pilot/full_data_io.py` | `local-experiments/src/full_data_io.py` |
| `pilot/n01_online.py` | `local-experiments/src/n01_online.py` |
| `pilot/pilot_account.py` | `local-experiments/src/pilot_account.py` |
| `pilot/protocol_guards.py` | `local-experiments/src/protocol_guards.py` |
| `pilot/run_common.py` | `local-experiments/src/run_common.py` |
| `pilot/tests/test_n01_online.py` | `local-experiments/tests/test_n01_online.py` |
| `pilot/verify_pilot_cost.py` | `local-experiments/src/verify_pilot_cost.py` |
