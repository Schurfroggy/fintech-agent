# 04 · Reader ↔ Auditor 接口规范

契约文件：

- JSON Schema（生成的，唯一权威）：`schemas/reader_output.schema.json`
- 示例（手工构造，覆盖各种边界情况）：`schemas/mock_reader_result.json`
- Pydantic 定义：`src/finreader/models/`

两侧**只**通过 JSON 交互：Auditor 不 import Reader 代码，Reader 不 import Auditor 代码。兼容性检查用 `finreader validate <file>`。

## 4.1 顶层结构

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `schema_version` | `"reader.v1.0"` | ✅ | 契约版本；破坏性变更必须升 minor 以上 |
| `run_id` | string | ✅ | 本次运行 id，用于串联日志与复跑 |
| `generated_at` | ISO-8601 datetime | ✅ | 生成时间（带时区） |
| `status` | `success` \| `partial` \| `awaiting_review` \| `failed` | ✅ | 见 4.7 |
| `report` | `FinancialReport` | ✅ | 结构化报表（失败时也存在，可能为空表） |
| `issues` | `ExtractionIssue[]` | ✅ | 读质量问题（可空数组） |
| `review_queue` | `ReviewItem[]` | ✅ | 待人工确认项（可空数组） |
| `metrics` | `ReaderMetrics` | ✅ | 覆盖率、计数、耗时 |
| `llm_usage` | `LLMUsage` | ✅ | 调用次数、token、估算成本 |
| `pipeline` | `PipelineInfo` | ✅ | 节点日志、重试、checkpointer |
| `config` | `ReaderConfigSnapshot` | ✅ | 本次运行的阈值与模型快照 |
| `auditor_hints` | `AuditorHints` | ✅ | **非权威**提示 |
| `error` | string \| null | ✅ | 致命错误信息 |

## 4.2 FinancialFact（核心）

```jsonc
{
  "fact_id": "F3a9c1e0b2d4",
  "statement": "balance_sheet",
  "canonical_name": "total_assets",      // null = 未能映射（不猜）
  "original_name": "Total assets",       // 原文科目名，原样保留
  "value": "110000000000",               // Decimal 字符串，单位见 unit，已乘 scale
  "raw_value_text": "110,000",           // 页面上印的原文金额
  "value_status": "present",             // present | missing | not_applicable | ambiguous
  "currency": "USD",                     // ISO 代码；per_share/shares 为 null
  "unit": "currency",                    // currency | shares | per_share | pure
  "scale": 1000000,                      // 1 / 1000 / 1e6 / 1e9
  "raw_value": "110",                    // 乘 scale 之前的值，便于复算
  "period_type": "instant",              // instant | duration
  "period_start": null,                   // duration 时必填
  "period_end": "2025-12-31",
  "fiscal_year": 2025,
  "period_label": "2025-12-31",          // instant: 日期；duration: FY2025
  "is_comparative": false,                // true = 上期比较列
  "consolidation_scope": "consolidated", // consolidated | parent_only | unknown
  "dimensions": {},                       // XBRL 维度（主表通常为空）
  "source": { "file": "...", "page": 2, "table_id": null, "row_index": 3,
              "column_index": 0, "section_heading": "CONSOLIDATED BALANCE SHEETS" },
  "evidence": [ { "evidence_id": "E...", "location": {...}, "original_text": "Total assets 110,000 100,000",
                  "parser": "pdfplumber.words@0.11", "extraction_method": "pdf_text_row",
                  "xbrl": null } ],
  "extraction_method": "pdf_text_row",    // xbrl_fact | ixbrl_fact | pdf_table | pdf_text_row | ocr | manual
  "mapping_method": "synonym",            // xbrl_concept | exact_label | synonym | fuzzy | llm | manual | unmapped
  "mapping_confidence": 0.95,
  "confidence": 0.9,                      // 对"值+期间+科目"整体正确性的置信度
  "review_required": false,
  "review_reasons": [],
  "notes": "rule bs_total_assets"
}
```

### 数值语义（最容易误用的地方）

```
value  = raw_value × scale            # 已经是 base unit
金额的"人读值" = value / 1e6（当 scale=1e6）
```
- 例：页面印 `110,000`，表头 `($ in millions)` ⇒ `raw_value="110000"`？**不是**。
  实现上 `raw_value` 是去掉千分位后的打印值 `110000`，`scale=1000000`，`value=110000000000`。
- `raw_value_text` 永远是**原样文本**（含逗号、括号、货币符号），用于审计复核。
- 断言关系：`Decimal(value) == Decimal(raw_value) * scale`（当 `value_status=present`）。

### 科目命名

`canonical_name` 取自 `data/canonical/canonical_taxonomy.yaml`（57 个概念，3 张表）。命名规则：snake_case、单数、无 "total_" 前缀歧义、现金流科目统一 `cash_flow_*` / `net_cash_from_*` 前缀以免与利润表同名冲突。

同一概念在不同表**可以是不同 id**（如 `net_income` vs `cash_flow_net_income`），这是刻意的：避免 Auditor 把现金流起点误当利润表净利润。

## 4.3 多期间

- `FinancialStatement.periods[]` 列出该表所有列期间，`is_primary=true` 表示本期。
- 每个 fact 自带 `period_type` / `period_start` / `period_end` / `is_comparative`，**不依赖外部顺序**。
- 时点 vs 期间：BS 为 `instant`；IS/CF 为 `duration`。
  ⚠️ PDF 的 CF "期末现金" 在页面上位于期间列中，Reader 会记为 `duration`（沿用列头）；XBRL 同一科目是 `instant`。**这是文档格式差异，不是错误**，Auditor 应按 `canonical_name` 处理、按 `period_end` 对齐。

## 4.4 多币种与单位

- 一份报表内正常只有一种 `currency`；出现多种 → `CURRENCY_INCONSISTENT`（`MULTIPLE_CURRENCIES`，error）。
- 无法从表头确定币种 → `currency=null` + `CURRENCY_UNKNOWN`（warning），**不默认 USD**。
- `unit=per_share`（EPS）与 `unit=shares`（股数）时 `currency=null`，且 `scale` 强制为 1（EPS 不随"百万"缩放）。
- 不同科目可有不同 `scale`（如表头 "in millions" 但 EPS 不缩放）；`MULTIPLE_SCALES` 会告警。

## 4.5 缺失、零、不适用

| 情况 | `value_status` | `value` | `raw_value_text` |
|---|---|---|---|
| 报表印了 0 | `present` | `"0"` | `"0"` |
| 单元格为空白 / 无法读取 | `missing` | `null` | `""` 或原样 |
| 印了 `—` / `N/A` / `nil` | `not_applicable` | `null` | `"—"` |
| 印了内容但解析失败 | `ambiguous` | `null` | 原样文本 |

**Auditor 不得把 `missing` 与 `not_applicable` 混为一谈**：前者是"应该有但没读到"，后者是"报表声明不适用"。

## 4.6 冲突与人工复核

- 同一 `(canonical/original, period, scope, currency, statement)` 出现多个不同值 → `SOURCE_CONFLICT`（error），所有来源都在 `fact.evidence[]` 里，`source` 指向"第一处"，`details.fact_ids` 列出全部。
- 相同值重复出现 → `DUPLICATE_FACT`（info），不影响消费。
- `review_queue` 条目：

| 字段 | 含义 |
|---|---|
| `review_id` | 稳定 id |
| `reason` | `unmapped_concept` \| `low_confidence_mapping` \| `source_conflict` \| `unit_ambiguity` \| `period_ambiguity` \| `numeric_parse` \| `missing_statement` \| `low_coverage` \| `ocr_required` \| `other` |
| `question` | 可直接展示给人工的完整问题 |
| `fact_id` / `issue_ids` | 关联 |
| `candidates` | 建议（不是决定） |
| `context` | 页码、出现次数、候选值等 |
| `status` | `open` \| `resolved` \| `skipped` |
| `resolution` / `resolved_by` / `resolved_at` | 人工处理结果 |

## 4.7 status 语义

| 值 | 含义 | Auditor 该怎么做 |
|---|---|---|
| `success` | 三表齐全、无 error、无 open review | 正常消费 |
| `partial` | 可用但有缺口（缺表 / 未映射 / open review / warning） | 消费，并检查 `auditor_hints.recommended_focus` |
| `awaiting_review` | 交互模式暂停中，等待人工 | 等待或跳过该 run |
| `failed` | 致命错误（文件不存在/加密/无可读内容） | 不要消费 `report`，只看 `error` |

## 4.8 版本与兼容

- 当前 `reader.v1.0`。规则：
  - **新增可选字段** → 不升版本（`x-` 前缀或带默认值）；
  - **新增枚举值** → 升 minor（如 `reader.v1.1`）；
  - **字段改名/删除/语义变化** → 升 major（`reader.v2.0`），并保留旧 schema 文件。
- Auditor 应做：`schema_version` 前缀匹配 + JSON Schema 校验 + 对未知枚举值容错。

## 4.9 Auditor 侧消费示例

```python
import json
from decimal import Decimal

data = json.load(open("out/acme_pdf.json"))
assert data["schema_version"].startswith("reader.v1.")
assert data["status"] in {"success", "partial"}

for st in data["report"]["statements"]:
    for f in st["facts"]:
        if f["value_status"] != "present":
            continue                      # 缺失/不适用：不要当 0
        amount = Decimal(f["value"])      # 已是 base unit
        assert amount == Decimal(f["raw_value"]) * f["scale"]
        assert f["source"]["page"] >= 1   # 永远可回溯

# 需要人工跟进的部分
open_items = [r for r in data["review_queue"] if r["status"] == "open"]
```

## 4.10 mock JSON 说明

`schemas/mock_reader_result.json` 是**虚构**数据，专门覆盖：

1. 报 0（`effect_of_exchange_rate_on_cash`）；
2. `not_applicable`（`Short-term investments` = `—`）；
3. `missing`（`Prepaid expenses...` 空单元格）；
4. 双来源冲突（`Total assets`：page 9 与 page 42）；
5. 未映射科目（`Deferred revenue`、`Effect of exchange rate changes on cash` 在 IS 中）；
6. 三类 issue 与三条 review item；
7. `status=partial`。

另一位成员在 Reader 未完成时即可用它开发 Auditor：字段与真实输出完全同构，且 `finreader validate schemas/mock_reader_result.json` 必须通过（CI 已断言）。
