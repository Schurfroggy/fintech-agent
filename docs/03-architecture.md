# 03 · 系统架构

## 3.1 数据流总览

```
                    ┌──────────────────────────── Reader (本项目) ────────────────────────────┐
PDF / XBRL / iXBRL ─┤ load → parse → classify → extract → map → validate ─┬→ export → ReaderResult(JSON)
                    │                                                    ├→ human_review (interrupt)
                    │                                                    ├→ retry parse/extract (bounded)
                    └────────────────────────────────────────────────────┴→ fail_run → export(error)
                                                                                    │
                                                              ReaderResult + JSON Schema (版本化契约)
                                                                                    ↓
                                                                     Auditor (另一位成员，独立进程)
```

## 3.2 LangGraph 节点图

`src/finreader/graph/builder.py` 中 `build_graph()` 实际编译的图：

```mermaid
graph TD
    START((START)) --> LOAD[load_document]
    LOAD -->|ok| PARSE[parse_document]
    LOAD -->|fatal| FAIL[fail_run]
    PARSE -->|ok| CLASSIFY[classify_statements]
    PARSE -->|fatal| FAIL
    CLASSIFY --> EXTRACT[extract_facts]
    EXTRACT --> MAP[map_concepts]
    MAP --> VALIDATE[validate_extraction]
    VALIDATE -->|none| EXPORT[export_result]
    VALIDATE -->|manual_review| REVIEW[human_review]
    VALIDATE -->|retry_parse| PARSE
    VALIDATE -->|retry_extract| EXTRACT
    VALIDATE -->|abort| FAIL
    REVIEW --> EXPORT
    FAIL --> EXPORT
    EXPORT --> END((END))
```

条件边只有一个判定函数 `route_after_validation(state)`，输入是 `state["route"]`（由 Validator 依据 issue 的 `resolution_action` 计算，受 `max_retries` 约束）。另有两条**致命路径**条件边（`route_after_load` / `route_after_parse`）直接进 `fail_run`，避免带着空数据继续跑。

## 3.3 State 与节点契约

`ReaderState`（`graph/state.py`，TypedDict，节点返回部分更新）：

| 字段 | 类型 | 由谁写 | 说明 |
|---|---|---|---|
| `run_id` / `input_path` / `options` | str / str / RunOptions | 调用方 | 输入 |
| `document` | DocumentMeta | load | 文件哈希、页数、主体、期间 |
| `parsed` | ParsedDocument | load(XBRL) / parse(PDF) | 页、行、表、XBRL facts |
| `blocks` | list[StatementBlock] | classify | 定位到的三表 + 表头元数据 |
| `facts` | list[FinancialFact] | extract / map / review | 提取（无 canonical）→ 映射后 |
| `issues` | list[ExtractionIssue] | 各节点 | 结构化问题日志 |
| `review_items` | list[ReviewItem] | validate / review | 人工队列 |
| `coverage` / `stats` | dict | validate | 指标原料 |
| `attempts` | dict[str,int] | parse / validate | 重试计数（有界） |
| `route` / `status` / `stage` / `error` | str / RunStatus / str / str\|null | 各节点 | 控制流 |
| `logs` / `durations` / `llm_usage` | list[NodeLog] / dict / LLMUsage | 包装器 | 可观测性 |
| `result` | ReaderResult | export | 最终产物 |

**节点契约**（输入 → 输出 → 失败行为）：

| 节点 | 输入 | 输出 | 失败行为 |
|---|---|---|---|
| `load_document` | path | `document`（XBRL 时含 `parsed`） | 文件不存在/加密/非 XBRL HTML → issue + `status=failed` + abort |
| `parse_document` | `document` | `parsed`（PDF 解析） | 解析器异常 → issue；第 2 次尝试切换表策略与行容差；仍失败则 abort |
| `classify_statements` | `parsed` | `blocks` | 找不到标题 → `RETRY_PARSE`；缺某张表 → warning |
| `extract_facts` | `parsed` + `blocks` | `facts`（canonical 为空） | 0 条事实 → `RETRY_EXTRACT` |
| `map_concepts` | `facts` | `facts`（含 canonical/方法/置信度） | 不确定即 `canonical_name=null` + review |
| `validate_extraction` | facts + blocks + document | `issues`/`review_items`/`coverage`/`route` | 计算 route，不修改事实 |
| `human_review` | `review_items` | 决策后的 `review_items`（+ 手工映射） | 仅 `review_mode=interactive` 时 `interrupt()` |
| `export_result` | 全部 | `result`（并写文件） | 总是产出可审计结果（失败也有 JSON） |
| `fail_run` | error | `status=failed` | 兜底 |

节点函数都是 `ReaderState -> dict`，依赖通过 `GraphDeps`（settings / taxonomy / mapper / llm）注入 → 每个节点都能单测（见 `tests/test_validation.py`、`tests/test_statements.py`）。

## 3.3.1 控制循环（agent 层）

`validate_extraction` 之后进入 `agent_step`，它是一个**有目标的决策循环**，而不是直接重试：

```
validate → agent_step ─┬─ 目标达成 → export
                       ├─ 有预算且有可用工具 → 执行工具 → validate（再评估）
                       ├─ 预算耗尽 / 无可用工具 → human_review（有复核项）或 export
                       └─ agent 关闭 → 按旧的重试路由
```

- **目标**（`agent/policy.py::GOAL`）：三表齐全、覆盖率达标、未映射 ≤15%、无歧义金额、冲突交人工。
- **工具**（`agent/tools.py`，全部只读）：`content_classify`（按内容定位无标题报表）、`alt_parse`（表格策略重解析）、`relax_mapping`（只对未映射标签放宽阈值）、`llm_map`（闭集裁决）、`escalate`。
- **记忆**：`pipeline.agent_trace` 记录每一步的 action / rationale / observation / 耗时；`choose_action` 不重复已试过的动作。
- **停止条件**：目标达成、`max_agent_steps`、无可用工具、或升级人工。
- **两种决策者**：默认确定性策略（可复现、离线）；`FINREADER_AGENT_MODE=llm` 时改用 LangChain v1 `create_agent`，由 DeepSeek 在同一组工具里选择。见 [07-frameworks.md](07-frameworks.md)。

## 3.4 确定性 vs LLM（明确分工）

| 环节 | 实现 | 为什么 |
|---|---|---|
| 文件识别、哈希、页数、扫描检测 | 确定性（pdfplumber / lxml） | 可复现 |
| 文本行还原、金额切分、负数/破折号 | 确定性（`extraction/numbers.py`、`rows.py`） | 金额不容幻觉 |
| 三表定位 | 确定性标题正则 + 评分 | 可解释、可测试 |
| 表头期间/币种/缩放 | 确定性 | 必须可追溯 |
| XBRL fact/context/unit/dimension | 确定性（lxml） | 标准已定义 |
| 科目映射 1→4 层 | 确定性（XBRL 标签 → 精确同义词 → 规则 → 模糊） | 覆盖 90%+ |
| 科目映射第 5 层 | **LLM**（闭集选择，可回答 null） | 只有规则失败时才调用 |
| 报表归类兜底 | 可选 LLM（当前默认关闭） | MVP 用启发式 + 置信度 |
| 数值读取 | **从不使用 LLM** | 见 A3 验收标准 |
| 自然语言入口（可选） | LLM 只做**意图路由**（→ 白名单命令）或**挑 fact** | 见 `repl.py` 的 `do`/`ask`；回答中的数字仍由本地渲染 |

LLM 调用集中在 `llm/client.py` 的 `complete_json()`：单一接口、JSON 模式、每次调用计入 token/成本、有 `llm_max_calls_per_run` 上限；测试用 `NullLLMClient`/Fake 客户端注入。

## 3.5 重试与人工介入

- 重试是**有界**的：`attempts[stage]` 计数，`max_retries`（默认 2）封顶；`validate` 在 attempt=0 才允许 `RETRY_PARSE`，attempt≤1 才允许 `RETRY_EXTRACT`，之后一律转人工或导出（`validation/checks.py::_route`）。
- 重试是**有意义的**：第 2 次解析切换到 `table_strategy="text"`、行聚类容差 3.5pt；第 2 次提取优先使用 pdfplumber 表格行而非文本行。
- 人工介入是**真 interrupt**：`langgraph.types.interrupt()` + checkpointer；测试 `test_interrupt_then_resume` 验证了"暂停 → `get_state().next == ('human_review',)` → `Command(resume=...)` 继续"。
- 三种模式：`interactive`（暂停等人）、`auto`（不暂停，review 项留在 JSON 里，状态 `partial`）、`skip`（不暂停且不阻塞）。

## 3.6 持久化

`make_checkpointer(kind)`：

| kind | 实现 | 用途 |
|---|---|---|
| `memory` | `InMemorySaver` | 默认、测试 |
| `sqlite` | `SqliteSaver`（`langgraph-checkpoint-sqlite`，可选依赖） | 断点续跑、跨进程恢复 |
| `none` | 无 | 评测批处理（不需要历史） |

`thread_id` 由 CLI 的 `--thread-id` 指定（默认文件名），同一 thread 可 resume。

## 3.7 错误处理与日志

- 节点内异常由 `_timed` 包装器捕获 → `status=failed` + `NodeLog.status="failed"` + `error` 文本；`GraphBubbleUp`（interrupt 等控制流）**必须重新抛出**，否则会吞掉人工暂停。
- 每个节点记录 `started_at / duration_ms / counters / message / error`，进入 `ReaderResult.pipeline.nodes`。
- issue 有稳定 `code`（如 `VALUE_CONFLICT`、`LOW_COVERAGE`）、`severity`、`category`、`resolution_action`、`attempt`、`details`，便于 Auditor 或 UI 过滤。

## 3.8 目录分层

```
documents/   解析（PDF / XBRL / OCR 接口），只产出内部 IR
extraction/  数字解析、行还原、三表定位、fact 构建（确定性）
mapping/     科目表 + 规则引擎 + 可选 LLM 裁决
validation/  读质量检查（不含会计规则）
graph/       State / Nodes / Builder
models/      Pydantic 契约（对外唯一真相）
export/      ReaderResult 组装与 JSON 落盘
evaluation/  指标与评测运行器
repl.py      交互式终端会话（复用 ReaderResult，不新增解析逻辑）
```
