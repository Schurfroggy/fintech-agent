# 01 · 需求分析（Reader Agent）

## 1.1 一句话定义

Reader 把一份财报文件（PDF / XBRL / iXBRL）忠实转换为**带证据的三表结构化数据**，并显式标注所有不确定性；它不做任何会计判断。

## 1.2 功能边界

| 属于 Reader（本项目实现） | 不属于 Reader（Auditor 或后续版本） |
|---|---|
| 识别文件类型、页数、主体、报告期 | 判断报表是否"公允列报" |
| 定位三张报表（BS / IS / CF） | 资产负债表恒等式、净利润与现金流勾稽 |
| 读取科目、金额、期间、币种、单位、缩放 | 财务指标、比率、异常检测、舞弊信号 |
| 映射到统一科目体系（可拒绝映射） | 自动修正 / 重述上报数字 |
| 记录逐字段证据（页码、表格、原文） | 出具审计结论、底稿签署 |
| 报告解析错误、冲突、缺失、待复核项 | 维护审计规则库与重要性水平 |
| 输出版本化 JSON | 直接调用 Auditor 代码 |

**核心不变量（代码中强制，测试覆盖）**

1. 每个 `FinancialFact` 至少有一条 `Evidence`，且 `original_text` 非空；
2. `value_status=present` ⇒ `value` 非空；`value=null` ⇒ 状态不是 `present`；
3. `canonical_name=null` ⇒ `mapping_method=unmapped`（不允许"猜一个科目"）；
4. 金额用 `Decimal`，JSON 序列化为**字符串**，全链路无 float；
5. 打印出来的 `0`、缺失单元格、`—`/`N/A` 是三种不同状态。

## 1.3 输入

| 输入 | MVP 支持 | 说明 |
|---|---|---|
| 文本型 PDF（英文） | ✅ | pdfplumber 取词 + 行聚类 + 表格 |
| XBRL 实例（`.xml` / `.xbrl`） | ✅ | lxml 解析 facts/contexts/units/dimensions |
| iXBRL（HTML 内嵌 `ix:nonFraction`） | ✅ 基础 | 支持 `scale`/`sign`/逗号/空值 |
| 扫描版 PDF | ⚠️ 仅检测 + 报告 | 提供 OCR 接口，未接线（见 `documents/ocr.py`） |
| 元数据 sidecar | ❌ | 元数据从文件内容推断，来源字段记录推断方式 |
| 中文 / IFRS 本地化 | ❌ | 科目表预留 IFRS 映射，未做本地化输出 |

CLI 两种形态：`finreader run`（一次性批量）与 `finreader chat`（终端会话：查看三表、查单条事实、处理复核队列、导出）。批量由外部脚本循环（MVP 不引入任务队列）。

## 1.4 输出

单一 JSON：`ReaderResult`（`schemas/reader_output.schema.json`，`schema_version = reader.v1.0`）。

```
ReaderResult
├── schema_version / run_id / generated_at / status
├── report: FinancialReport          # 三表 + 每个 fact 的完整证据
│   ├── document: DocumentMeta       # 文件哈希、页数、主体、期间、是否扫描
│   ├── periods: [ReportPeriod]      # instant / duration，主期与比较期
│   └── statements: [FinancialStatement]
│        └── facts: [FinancialFact]  # value + raw_text + scale + 证据 + 映射依据
├── issues: [ExtractionIssue]        # 读质量问题的结构化日志
├── review_queue: [ReviewItem]       # 待人工确认的具体问题
├── metrics                          # 覆盖率、未映射数、耗时、token 成本
├── pipeline.nodes: [NodeLog]        # 每个 LangGraph 节点的耗时/计数/错误
├── config                           # 本次运行的模型与阈值快照
└── auditor_hints                    # 非权威提示，Auditor 不得当结论
```

## 1.5 验收标准（可度量）

| # | 标准 | 判定方式 |
|---|---|---|
| A1 | 三张报表全部识别，或明确报告缺失 | `metrics.statements_found` + `STATEMENT_NOT_FOUND` issue |
| A2 | 100% fact 有可定位证据 | 遍历断言 `source.page`、`evidence[0].original_text` |
| A3 | 金额可复算：`value == raw_value × scale` | 单测 + 评测脚本 |
| A4 | 0、缺失、N/A 三态可区分 | `value_status` 三值测试 |
| A5 | 无法映射的科目进入 review，不被强行归类 | `MAPPING_UNRESOLVED` + `review_queue` |
| A6 | 输出 100% 通过 JSON Schema | `finreader validate` |
| A7 | 同一文件两次运行结果一致（LLM 关闭时） | 确定性测试 |
| A8 | 单份 4~120 页文本 PDF 在 60s 内完成（无 LLM） | `metrics.total_duration_ms` |
| A9 | 失败可解释：任何 failed 都有 `error` + 对应 issue | 失败路径测试 |
| A10 | 有界重试，不会无限循环 | `attempts` + `max_retries` 测试 |

## 1.6 MVP 明确不做

Web 前端、分布式队列、完整审计规则库、多智能体辩论、模型微调、中文/IFRS 本地化输出、扫描件 OCR 全链路、复杂维度（segment）展开。

## 1.7 已知限制（必须在交付说明中出现，不允许假装已实现）

1. **表格定位是启发式**：标题正则 + 行聚类。旋转页、跨页拆分行、多栏排版可能漏读。
2. **期间推断**：表头只有年份时，用文档期末的月/日补全；无文档期时假设 12-31，并降低 confidence、写 issue。
3. **XBRL 未载入完整 DTS**：不做 presentation linkbase 驱动的报表归属，改用概念名启发式（记录了置信度）。要精确归表应接 Arelle。
4. **XBRL 带维度（segment）的 fact 被跳过**：它们属于附注拆分，不是主表；数量记录在 `metrics`/issues 之外，见 `documents/xbrl.py` 注释。
5. **OCR 未接线**：只检测 + 报 `OCR_REQUIRED`，不产出半真半假的文本。
6. **LLM 只做两件事**：科目裁决（从闭集里选或拒绝）与（可选）报表归类；从不读数字。
