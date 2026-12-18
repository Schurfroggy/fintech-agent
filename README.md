# fintech-agent — FinReporting 内核 + LangGraph 薄封装

> 选题背景与任务分类见 [docs/00-topic-reference.md](docs/00-topic-reference.md)。

用 **FinReporting**（vendored）做财报抽取，我们只提供：**统一 JSON 契约、读质量校验、LangGraph 编排、agent 工具与对话、CLI**。
不做第二套解析器，不做 PDF 启发式，不做重复的科目映射。

## 市场覆盖

| 市场 | 命令 | 状态 |
|---|---|---|
| US 10-K（XBRL） | `finreader edgar AAPL` | ✅ 端到端验证 |
| CN 年报（PDF/CNINFO） | `finreader cn 300750 --pdf 年报.pdf` | ✅ 5 份真实年报跑通；发现上游选列 bug，见 docs/09 |
| JP 年报（EDINET） | `finreader jp 7203 --xbrl-zip edinet.zip` | 🟡 已接线，需 `pip install -e ".[jp]"` + EDINET 包 |

批量：`finreader edgar AAPL,KO,MSFT --out out/x.json`（每个 ticker 写一个文件）。

## 一条命令

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
./scripts/demo.sh AAPL
```

输出 `out/AAPL.json`（ReaderResult，`reader.v1.0`），并用 JSON Schema 校验。

## 现在的架构

```
finreader edgar AAPL
        │
        ▼
LangGraph: load_finreporting ──▶ validate ──▶ export_result
        │                          │                │
   vendor/finreporting/US/...  读质量检查      ReaderResult JSON
   (SEC XBRL → 3 表 + 候选)     (覆盖/重复/证据)  (schema 校验)
        │
        └──▶ chat: read AAPL / 提问 / 看明细 / 导出
```

| 层 | 谁负责 |
|---|---|
| 取数（US 10-K XBRL） | **FinReporting**（`vendor/finreporting`） |
| 字段映射到统一概念 | `src/finreader/adapters/finreporting.py` |
| 编排 | LangGraph（3 个节点） |
| 读质量校验 | `src/finreader/validation/checks.py` |
| 契约 | `src/finreader/models/`（Pydantic → JSON Schema） |
| 人机接口 | `finreader` CLI + `finreader chat` |

## 命令

| 命令 | 作用 |
|---|---|
| `finreader edgar AAPL --out out/aapl.json` | 抽取 + 校验 + 导出 |
| `finreader chat` | 终端会话：`read AAPL`、`show bs`、`fact total assets`、自然语言提问 |
| `finreader validate out/aapl.json` | 按 JSON Schema 校验 |
| `finreader inspect out/aapl.json` | 摘要 |
| `finreader schema` | 重新生成 schema 文件 |

## 目录

```
src/finreader/
├── adapters/finreporting.py   # FinReporting → FinancialFact（含 XBRL 证据）
├── concepts.py                # 60 个统一概念（覆盖率口径）
├── models/                    # ReaderResult 契约（Pydantic）
├── graph/                     # state / nodes / builder
├── validation/checks.py       # 覆盖、重复、数值算术、证据
├── export/                    # 组装 + JSON 落盘
├── chat_agent.py              # 对话 agent（工具：read_sec_filing 等）
├── repl.py                    # 终端会话
└── cli.py
vendor/finreporting/           # 上游代码（commit 67b5b46，未改动；见 PROVENANCE.md）
data/canonical/                # 概念表
data/fixtures/finreporting/    # 离线测试用 xlsx 夹具
```

## 被删掉的东西（以及为什么）

| 删除 | 原因 |
|---|---|
| 自研 PDF 解析（pdfplumber 行聚类/表格） | FinReporting 有自己的 CN PDF 路径，我们不再维护第二套 |
| 自研 XBRL 解析（lxml facts/contexts） | FinReporting 的 US 模块已经做了，并且带候选排序 |
| 规则/模糊映射引擎（label_rules.yaml） | 字段映射改为固定映射表，50 行替代 600 行 |
| agent 恢复循环（policy/tools/llm_loop） | 没有第二套解析器可切换，循环无意义 |
| 自研评测（metrics/runner/edgar_eval） | 验收改用 FinReporting 的 `compute_accuracy.py` 口径 |
| `do`/`ask` 双入口 | 只保留一种：自然语言直接进对话 agent |

## 许可证

本项目自研代码与文档保留所有权利（All Rights Reserved），仅限课程评阅与学术学习参考，未经作者书面许可禁止复制、修改、再分发或用于商业用途；详见 [LICENSE](./LICENSE)。

`vendor/finreporting/` 上游（`ZF-Utokyo/FinReporting`）无明确开源许可证，版权归原作者所有，仅作本项目课程内部学术研究参考，未授权再分发或复用；详见 [vendor/finreporting/PROVENANCE.md](./vendor/finreporting/PROVENANCE.md)。

## 已知边界

- 只接入了 FinReporting 的 **US/XBRL** 路径；CN/JP 未接入。
- 输出**仅本期**，无对比期（FinReporting 的 US 输出就是这样）。
- CN 已有页码证据（`Evidence.location.page`）；US/JP 走 XBRL，本身无页。
- agent 对话需要 `DEEPSEEK_API_KEY`；无 key 时命令仍可用。
