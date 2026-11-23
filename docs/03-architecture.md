# 03 · 系统架构（FinReporting 内核）

## 数据流

```
symbol ──▶ FinReporting US extractor (vendor) ──▶ xlsx(3 表 + 候选事实)
                                                        │
                                              adapters/finreporting.to_facts
                                                        │
                                          LangGraph: load → validate → export
                                                        │
                                                 ReaderResult JSON
                                                        │
                                    AUDITOR / 对话 agent / CLI 展示
```

## LangGraph 节点

市场路由：`RunOptions.market ∈ {us, cn, jp}` 决定调用哪个 vendored 脚本，其余流程共用。

| 节点 | 输入 | 输出 | 失败行为 |
|---|---|---|---|
| `load_finreporting` | `options.symbol/cik` | `document`, `facts`, `issues` | 抽取失败 → `status=failed`，仍导出可审计 JSON |
| `validate` | facts + document | `issues`, `coverage`, `stats`, `status` | 不修改事实 |
| `export_result` | 全部 | `result`（写文件） | 总是产出 |

条件边只有一条：`load` 失败 → 直接走 `export_result`（不跳过导出，保证失败也有产物）。

## 为什么只有 3 个节点

上一版有 9 个节点（含 parse/classify/extract/map/agent 循环），那是因为我们自己做解析。
现在解析归 FinReporting，我们的职责只剩：**契约、校验、编排、人机接口**。
没有第二套解析器可切换，恢复循环就没有意义，故删除。

## 确定性 vs LLM

| 环节 | 实现 |
|---|---|
| 抽取、候选排序、合并范围 | FinReporting（确定性，读 XBRL） |
| 字段映射 | 固定映射表（`FIELD_MAP`） |
| 校验 | 纯 Python |
| 对话/问答 | LLM，但只能调工具；数字由工具返回 |
| 取数 | 工具 `read_sec_filing(symbol)` 触发 FinReporting |

## 契约

`src/finreader/models/` 是唯一对外真相，`schemas/reader_output.schema.json` 由它生成。
FinReporting 的字段名通过 `FIELD_MAP` 映射到 `canonical_name`（60 个概念），
映射表见 `docs/08-finreporting-alignment.md`。
