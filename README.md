# finreader — Financial Report Reader Agent

用 **Python + LangGraph** 实现的财务报告读取 Agent：把财报 PDF / XBRL / iXBRL 转成
**带逐字段证据、可追溯、可人工复核的三表 JSON**，供独立的 Auditor 模块消费。

> Reader 只负责**忠实读取、提取、标准化、标注不确定性**，不做任何会计判断。
> 不允许凭空生成财务数据；无法确定的科目一律拒绝映射并进入复核队列。

## 状态

| 项 | 状态 |
|---|---|
| 文本型英文 PDF（三表 + 两期） | ✅ 已实现并测试 |
| XBRL 实例（facts/context/unit/dimension） | ✅ 已实现并测试 |
| SEC 10-K via FinReporting（vendored） | ✅ 图入口引擎：`finreader edgar AAPL` → validate → agent → export |
| iXBRL（`ix:nonFraction`，含 scale/sign） | ✅ 基础支持 |
| 扫描版 PDF | ⚠️ 仅检测 + 报错，OCR 接口已留 |
| 统一科目映射（62 概念 + 规则 + 可选 LLM） | ✅ |
| LangGraph：显式 State / 条件边 / 有界重试 / 真 interrupt / 检查点 | ✅ |
| JSON Schema + mock + 评测脚本 + 129 个 pytest | ✅ |
| 终端会话 `finreader chat`（离线命令 + 人工改映射 + 可选 `do`/`ask` 自然语言入口） | ✅ |
| Agent 控制循环：目标 / 工具集 / 决策 / 预算 / 轨迹（确定性策略 + LangChain `create_agent` 双模式） | ✅ |
| Agent 自主取数：对话中调用 `read_sec_filing`（FinReporting）读取 10-K | ✅ |
| 中文财报 / IFRS 本地化 / 审计规则 | ❌ 不在范围内 |

## 快速开始

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
cp .env.example .env        # 可选：填 DEEPSEEK_API_KEY

./scripts/demo.sh           # 一条命令跑完 PDF + XBRL + 校验 + 评测
finreader edgar AAPL --out out/aapl.json   # 用 vendored FinReporting 跑 SEC 10-K
finreader chat out/aapl.json # 会话模式也能直接打开 ReaderResult JSON
finreader chat               # 交互式终端会话（open/show/fact/review/export/ask）

# 或者手工：
finreader run data/samples/acme_10k_2025.pdf --out out/acme_pdf.json
finreader inspect out/acme_pdf.json
pytest -q
finreader eval --dataset data/eval
```

输出示例（节选）：

```json
{
  "schema_version": "reader.v1.0",
  "status": "success",
  "report": {
    "statements": [{
      "statement": "balance_sheet",
      "facts": [{
        "canonical_name": "total_assets",
        "original_name": "Total assets",
        "value": "110000000000",
        "raw_value_text": "110,000",
        "scale": 1000000,
        "currency": "USD",
        "period_type": "instant",
        "period_end": "2025-12-31",
        "source": {"file": "acme_10k_2025.pdf", "page": 2},
        "evidence": [{"original_text": "Total assets 110,000 100,000", "parser": "pdfplumber.words@0.11"}],
        "mapping_method": "synonym",
        "mapping_confidence": 0.95
      }]
    }]
  }
}
```

## 目录结构

```
fin-agent/
├── pyproject.toml
├── .env.example
├── README.md
├── docs/
│   ├── 01-requirements.md        # 需求、边界、验收标准
│   ├── 02-open-source.md         # 论文/仓库/组件核验与复用决策
│   ├── 03-architecture.md        # LangGraph 图、State、确定性 vs LLM
│   ├── 04-interface.md           # Reader ↔ Auditor 契约（字段级）
│   ├── 05-evaluation.md          # 指标定义、数据集、测试
│   └── 06-runbook.md             # macOS 从零运行
├── data/
│   ├── canonical/canonical_taxonomy.yaml   # 57 个统一科目（唯一真相）
│   ├── mapping/label_rules.yaml            # 确定性科目规则
│   ├── samples/acme_10k_2025.pdf           # 合成样例（4 页，三表）
│   ├── samples/acme_2025.xbrl              # 合成 XBRL 实例
│   ├── samples/acme_missing_heading.pdf    # 标题丢失（agent 恢复用）
│   ├── edgar/<TICKER>_<period>/            # 真实 10-K（iXBRL + SEC 渲染三表），见 docs/05
│   └── eval/<case>/expected.json           # 人工/作者标注的 ground truth
├── schemas/
│   ├── reader_output.schema.json           # 生成的 JSON Schema（契约）
│   └── mock_reader_result.json             # 给 Auditor 的接口样例
├── scripts/
│   ├── make_fixtures.py                    # 生成样例 PDF/XBRL
│   ├── make_mock.py                        # 生成 mock JSON
│   └── make_expected.py                    # 生成评测 ground truth
├── src/finreader/
│   ├── config.py                 # Settings（env/.env）
│   ├── cli.py                    # run / chat / schema / validate / inspect / eval
│   ├── repl.py                   # 交互式终端会话（确定性命令 + 可选 Q&A）
│   ├── agent/                    # 控制循环：policy(目标/选动作) tools(工具) llm_loop(create_agent)
│   ├── models/                   # Pydantic 契约（enums/core/issues/result）
│   ├── documents/                # pdf.py / xbrl.py / detect.py / ocr.py / ir.py
│   ├── extraction/               # numbers.py / rows.py / statements.py / *_extractor.py
│   ├── mapping/                  # taxonomy.py / rules.py
│   ├── validation/               # checks.py（只查读质量）
│   ├── llm/                      # client.py / prompts.py（唯一 LLM 出口）
│   ├── graph/                    # state.py / nodes.py / builder.py
│   ├── export/                   # result_builder.py / json_export.py
│   └── evaluation/               # metrics.py / runner.py
└── tests/                        # 107 个用例
```

## 设计要点

- **确定性优先**：数字、表格、页码、期间、币种全部用解析器读；LLM 只在科目映射规则失败后从闭集里选一个，或回答 `null`。
- **三态缺失**：`value_status = present | missing | not_applicable | ambiguous`，`0` 是 `present`。
- **拒绝猜测**：映射不了 → `canonical_name=null` + `review_queue`，绝不强行归类。
- **证据链**：每个 fact 至少一条 `Evidence`（页码、行号、原文、解析器、XBRL context）。
- **有界重试 + 真人工介入**：`max_retries` 封顶；`interrupt()` 配合 checkpointer 可暂停/恢复。
- **契约先行**：Pydantic → JSON Schema → mock，Auditor 可在 Reader 完成前独立开发。

## 已知限制

见 [docs/01-requirements.md](docs/01-requirements.md)（1.7 已知限制）：
表格定位是启发式、期间可能由期末日期补齐、XBRL 未载入完整 DTS、带维度 fact 被跳过、OCR 未接线。

## 许可证

代码：MIT（`pymupdf` 仅作为 dev 依赖用于合成测试文件，不进入运行时；运行时 PDF 解析使用 MIT 的 pdfplumber）。
