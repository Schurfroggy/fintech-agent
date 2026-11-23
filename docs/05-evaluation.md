# 05 · 测试与评测

## 5.1 原则

1. **Reader 的准确率 ≠ 审计正确率。** 资产负债表是否配平是 Auditor 的指标；Reader 只对"读得对不对"负责。
2. **Ground truth 必须来自人，不能来自模型。** 本项目所有 `expected.json` 都是从**作者手写的样例文件**逐行转录的，没有用 Reader 的输出回填。
3. **分母要说清楚。** 缺表、未映射、不可读都要进入分母，不能只统计"成功抽到的那些"。

## 5.2 指标定义

| 指标 | 定义 | 实现 |
|---|---|---|
| 三表识别准确率 | 每份文件命中的期望报表数 / 3 | `CaseScore.statement_accuracy` |
| 字段抽取 Precision | TP / 预测 fact 数（key = statement+period_end+canonical） | `precision` |
| 字段抽取 Recall | TP / 标注 fact 数 | `recall` |
| F1 | 调和平均 | `f1` |
| 数值完全匹配率 | TP 中 `value` 严格相等（Decimal）的比例 | `value_accuracy` |
| 科目映射准确率 | TP 中 `canonical_name` 相等的比例 | `mapping_accuracy` |
| 期间识别准确率 | TP 中 `period_type` 相等的比例 | `period_accuracy` |
| 单位/币种准确率 | TP 中 `(currency, unit)` 相等的比例 | `unit_accuracy` |
| 证据定位准确率 | TP 中 `source.page` 相等的比例（XBRL 记命中） | `evidence_accuracy` |
| JSON Schema 合规率 | 输出通过 Draft-2020-12 校验的比例 | `schema_compliance_rate` |
| 待复核项召回率 | 应复核项中被 `review_queue` 捕获的比例 | `review_recall` |
| 单文档耗时 | 端到端秒数 | `avg_duration_s` |
| 模型调用成本 | Σ calls / tokens / 估算 USD | `total_llm_calls`、`total_llm_cost_usd` |

汇总口径：Precision/Recall/F1 用**微平均**（跨文件累加 TP/预测/标注），其余用**宏平均**（每文件先算再平均），避免长文件主导。

## 5.3 数据集策略

| 来源 | 结论 |
|---|---|
| SEC EDGAR 10-K（文本 PDF + iXBRL 同源） | ✅ 首选。同一份 filing 的 PDF 与 iXBRL 可以互相校验，且无需人工标注即可得到"近似 GT"（仅用于交叉验证，不直接当 GT） |
| FinReporting 资源 | ⚠️ 仓库有 `eval/` 与 CN 科目表，但无 LICENSE；只能参考口径，不能引入其数据/代码 |
| FinancialAuditBench | ❌ 任务是底稿编制/复核，不是三表抽取，不适合 Reader 评测 |
| FinQA / TAT-QA | ❌ 数值推理 QA，不提供三表级 fact 标注 |
| 自建小规模标注集 | ✅ MVP 的正式路径（见 5.4） |

## 5.4 小规模人工标注集（建议 10–20 份）

目录结构（与 `data/eval/` 一致）：

```
data/eval/<case_id>/
├── expected.json      # 人工转录的 truth
└── source/            # 原始文件（或写绝对路径）
```

`expected.json` 字段：

```jsonc
{
  "case_id": "acme_10k_2025_pdf",
  "file": "data/samples/acme_10k_2025.pdf",
  "format": "pdf",
  "statements": ["balance_sheet", "income_statement", "cash_flow_statement"],
  "facts": [
    {"statement": "balance_sheet", "canonical_name": "total_assets",
     "original_name": "Total assets", "period_type": "instant",
     "period_end": "2025-12-31", "value": "110000000000",
     "currency": "USD", "unit": "currency", "page": 2, "scale": 1000000}
  ],
  "review_expected": [
    {"statement": "balance_sheet", "original_name": "Deferred revenue", "reason": "unmapped_concept"}
  ]
}
```

标注规程（两人合作也要可复核）：

1. 只标**本期 + 比较期**的三大报表行，不标附注；
2. `value` 用 base unit（打印值 × scale），必须能被第二个人用计算器复算；
3. 打印 `—` → `value=null` 且视为 `not_applicable`（不计入 recall 的分母也可，但要在 `notes` 说明）；
4. 每份文件标注人 + 复核人各一名，分歧记录在 case 的 `notes`；
5. 不允许把 Reader 输出复制进 `expected.json`（代码评审时检查 diff 来源）。

## 5.4.1 真实财报验证集（SEC EDGAR，已落地）

HuggingFace / Kaggle 在本机不可达，因此选用 SEC EDGAR 作为真实数据源：

```bash
python scripts/fetch_edgar.py AAPL KO JPM        # 可选任意 ticker
python scripts/check_edgar.py                    # 与 SEC 渲染表做抽查比对
```

每个 `data/edgar/<TICKER>_<period>/` 包含：

| 文件 | 用途 |
|---|---|
| `primary.htm` | iXBRL 主文档（Reader 的 XBRL 输入） |
| `FilingSummary.xml` | SEC 报表索引（哪份 R 文件是哪张表） |
| `R3.htm` / `R5.htm` / `R8.htm` | SEC 渲染的三表（label + 金额），独立于我们的解析器 |
| `manifest.json` | accession、申报日、URL、sha256 —— 可复现 |

已下载 3 份（AAPL 2026-09-26、KO 2025-12-31、JPM 2025-12-31，约 19MB）。
抽查结果：AAPL 4/4 命中、KO 3/4（净利润存在 13,107 vs 13,137 的真实口径歧义）、
JPM 1/4（银行报表没有流动/非流动分类，暴露科目表缺口）。

**这份验证集已经抓到 4 个真实 bug**：期间去重键缺 `period_start`（把季度与年度混为冲突）、
iXBRL 缩放产生 `1.1698E+10` 指数形式、判表忽略期间类型（现金流科目被塞进资产负债表）、
instant/duration 判定写反。

已知缺口：SEC 不提供 PDF，HuggingFace 不可达，所以 **PDF 版式验证仍只有合成样例**；
R*.htm 目前只做标题行抽查，尚未生成完整的 `expected.json`。

## 5.5 当前结果（合成样例，仅作冒烟基线）

`data/eval/` 目前只有两份**作者构造**的样例（4 页 PDF + 1 个 XBRL 实例）：

```
documents_evaluated       2
statement_detection       1.0
fact P / R / F1           1.0 / 1.0 / 1.0
value_exact_match         1.0
mapping_accuracy          1.0
period_accuracy           1.0
unit_accuracy             1.0
evidence_accuracy         1.0
schema_compliance         1.0
review_recall             1.0
avg_duration              0.035 s
llm_cost                  $0
```

⚠️ **这只说明管线是通的、契约是稳的，不代表真实财报上的水平。** 真实 10-K 的预期落差：多栏/跨页表格、脚注上标、`(in thousands)` 与合并报表/母公司报表并存、科目措辞差异、扫描页。第一份真实 10-K 跑完后应把上表替换成真实数字（预计 F1 落在 0.7–0.9）。

## 5.6 运行

```bash
# 全量评测（写入 out/eval_report.json）
finreader eval --dataset data/eval --out out/eval_report.json

# 单份检查
finreader run data/samples/acme_10k_2025.pdf --out out/x.json
finreader validate out/x.json
finreader inspect out/x.json
```

## 5.7 测试套件（107 个用例）

| 文件 | 覆盖 |
|---|---|
| `test_numbers.py` | 金额/负数/破折号/千分位/百分比/缩放/日期 |
| `test_models.py` | Schema 不变量、Decimal 字符串、0 vs missing vs N/A |
| `test_mapping.py` | 映射优先级、跨表作用域、拒绝映射、LLM 只在规则失败后调用 |
| `test_statements.py` | 标题定位、表头期间/币种/缩放、列归属 |
| `test_xbrl_parser.py` | context/unit/decimals/dimensions/dei 元数据 |
| `test_validation.py` | 冲突、重复、低覆盖、缺表、币种缺失 |
| `test_graph_e2e.py` | PDF/XBRL 端到端、证据完整性、确定性、Schema 合规 |
| `test_graph_controls.py` | 失败快退、有界重试、**真 interrupt + resume**、三种 review 模式 |
| `test_llm.py` | JSON 容错、预算、越界概念拒绝 |
| `test_schema_contract.py` | mock 校验、字段存在性、三态枚举 |
| `test_cli.py` | run/schema/validate/inspect 退出码 |
| `test_evaluation.py` | 指标可跑、按 case 计分 |

```bash
pytest -q                     # 107 passed
pytest --cov=finreader -q     # 需要 pytest-cov
```

## 5.8 后续扩展

1. 用 EDGAR 抓 10 份不同行业 10-K（含 iXBRL），人工标注三表 → 建立真实基线；
2. 加"PDF vs 同源 iXBRL"交叉一致率（无需人工 GT 的代理指标）；
3. 引入 Arelle 做 presentation linkbase 判表，替换启发式并对比错误率；
4. 把 `review_recall` 细化为按 `ReviewReason` 分类的召回；
5. 记录每份文件的 LLM 调用次数与成本，作为"确定性比例"的度量。
