# 07 · 现成框架调研：哪些能直接用，哪些不能

核验时间 2026-11-23。版本用 `uv pip install --dry-run` 实测可解析，不是猜的。

## 7.1 结论先说

| 层 | 有无现成方案 | 我们的决定 |
|---|---|---|
| Agent 决策循环 | ✅ LangChain v1 `create_agent`（底层 LangGraph） | **已接入**：`FINREADER_AGENT_MODE=llm` |
| PDF 表格/版面/OCR | ✅ Docling（MIT，可离线） | 未接，建议先做 A/B |
| SEC 财报三表 | ✅ EdgarTools（MIT，仅 EDGAR/XBRL） | 未接，作为可选数据源 |
| 通用三表抽取（任意 PDF，端到端） | ❌ 没有 | 自研（这是本项目的核心价值） |
| XBRL 完整 DTS | ✅ Arelle | 可选，未接 |
| "读三表"的 XBRL 高层库 | ❌ Brel 不在 PyPI | 放弃 |

## 7.2 Agent 循环：LangChain v1 `create_agent`

实测：`langchain==1.5.2`，`create_agent(model, tools=..., system_prompt=...)`，返回一个 LangGraph `CompiledStateGraph`。

- LangGraph v1 已弃用 `create_react_agent`，官方迁移方向就是 `langchain.agents.create_agent`（[迁移指南](https://docs.langchain.org.cn/oss/python/migrate/langgraph-v1)、[LangChain v1 说明](https://docs.langchain.com/oss/python/releases/langchain-v1)）。
- 它负责：模型→工具调用→观察→循环、消息状态、`recursion_limit` 预算、中间件（HITL、超时、摘要）。
- 我们负责：5 个**确定性工具** + 目标函数。

实现：`src/finreader/agent/llm_loop.py`。两种模式共存：

| 模式 | 决策者 | 需要 key | 可复现 | 默认 |
|---|---|---|---|---|
| `deterministic` | `policy.py` 规则（按 deficit 严重度） | 否 | 是 | ✅ |
| `llm` | `create_agent` + DeepSeek | 是 | 否（记录轨迹） |  |

两者调用**同一组工具**，所以切换模式不会改变系统能做什么，只改变"谁来挑下一步"。

离线验证方式：用 `FakeMessagesListChatModel` 子类（实现 `bind_tools` 返回自身）驱动真实的 `create_agent`，断言工具被调用、状态被更新（`tests/test_agent.py::test_llm_mode_uses_langchain_agent_with_our_tools`）。**未对真实 DeepSeek 端点联调**——本环境没有 key。

## 7.3 文档解析：Docling

- `docling==2.151.1`，IBM 开源（MIT），`pip install docling`，模型首次下载后**完全离线**。
- 能力：版面分析、表格结构（TableFormer）、阅读顺序、内置 OCR（RapidOCR，84+ 语言）、输出 `DoclingDocument`（JSON/Markdown），宣称支持 PDF/DOCX/HTML/XBRL 等（[官网](https://docling.ai/)）。
- 能替掉我们什么：`extraction/rows.py` 的行聚类、`documents/pdf.py` 的表格发现，以及**OCR 缺口**。
- 不能替掉什么：科目识别、期间/币种/缩放、canonical 映射、证据语义——这些是财务领域逻辑。
- 接入成本：新增约 400MB 依赖 + 模型缓存；表格坐标体系与 pdfplumber 不同，证据字段要重新对齐。**建议先在 3~5 份真实 10-K 上做 A/B，再决定是否替换**，不要直接换掉已经能跑的解析器。

## 7.4 SEC 财报：EdgarTools

- `edgartools==6.3.0`，MIT，Python 3.11+，`Company("NVDA").balance_sheet() / income_statement() / cash_flow_statement()`，跨公司标准化行标签（[GitHub](https://github.com/dgunning/edgartools)）。
- 适用：美国上市公司、有 XBRL 的 10-K/10-Q。**不适用**：任意 PDF、非 SEC 文件、中文财报。
- 用法建议：作为**可选数据源**（`finreader run --from-edgar NVDA`），产出仍走我们的 `FinancialFact` 与证据模型；不要把它作为唯一路径，否则 Reader 就只对美国公司有效了。
- 需要 `set_identity(email)` 遵守 SEC 公平访问限制（10 req/s）。

## 7.5 其他评估过的

| 候选 | 结论 |
|---|---|
| `langgraph.prebuilt.create_react_agent` | 已弃用，用 `create_agent` |
| Brel（XBRL 三表读取） | GitHub 有仓库，但**不在 PyPI**，无法作为依赖 |
| Unstructured (`unstructured==0.27.37`) | 文档切分/元数据强，财务表格还原弱于 pdfplumber/Docling |
| Marker / MinerU | PDF→Markdown 很强，但不保留财务表格的行列→数值映射 |
| PydanticAI / instructor | 用于 LLM 结构化输出；我们已经用 Pydantic 定义契约，再引入一层收益低 |
| CrewAI / AutoGen | 多智能体协作框架，本项目不需要多智能体（会引入不可复现与成本） |

## 7.6 为什么仍然保留确定性策略

1. 财务数字必须可复现、可对账：同一文件两次运行要得到同一结果；
2. LLM 决策会引入成本与不确定性，且失败模式难复现；
3. 评测需要固定基线（`agent_mode=deterministic` 才能做 A/B）；
4. 用户场景常无外网/无 key。

所以：**确定性是默认，LLM 是可选增强**，且两者共用工具与痕迹（`pipeline.agent_trace`）。

## 7.7 下一步建议

1. 用真实 10-K 对比 `deterministic` vs `llm` 两种模式的恢复率与成本（各 10 份）；
2. Docling A/B：同样 10 份，比较表格行召回与证据页码正确率；
3. 若 Docling 胜出，替换 `rows_from_page` 并把 pdfplumber 降级为"坐标补充"；
4. 加 `--from-edgar` 适配器，把 EdgarTools 的三表转成我们的 fact（保留 XBRL context 证据）。
