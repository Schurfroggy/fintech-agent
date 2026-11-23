# 02 · 开源方案与论文分析

> 核验日期：2026-11-23。结论区分「已核实开源」/「论文仅描述」/「未找到公开代码」。
> 三个项目都**没有**可直接拿来当 Reader 的成品；能复用的是设计约束与评测口径。

## 2.1 FinReporting（arXiv 2604.05966，ACL 2026 Demo）

- 方法：US/JP 直读 XBRL 标签事实，CN 走 PDF 表格；抽取值统一映射到 IS/BS/CF 单一 canonical 本体；LLM 只作受限 verifier（决策空间 KEEP / REPAIR / NEED_REVIEW，REPAIR 须满足"可修字段 + 证据落文 + 数值一致"）。
- 开源状态：**代码仓库存在** `ZF-Utokyo/FinReporting`（含 US/JP/CN 抽取脚本、`eval/`、`schemas/`），**但没有 LICENSE 文件**；另有 Demo Space `BoomQ/FinReporting-Demo`。无模型权重。
- 可直接复用到本项目：
  - 字段状态枚举 `OK / MISSING / PARSE_ERROR / NOT_APPLICABLE` → 落到本项目的 `ValueStatus`（扩展为 present / missing / not_applicable / ambiguous）；
  - 跨市场共享的 18 个科目（IS 5 / BS 7 / CF 6）作为 MVP 科目的最小集合 → 本项目扩到 57 个；
  - 指标口径 FR（非空率）、CR（冲突/触发复核率）、ACC（仅在已复核字段上计）→ 影响本项目的 `coverage`、`value_exact_match`、`mapping_accuracy`；
  - `eval/compute_accuracy.py` 的 coverage/accuracy 实现可参考。
- 需要注意的纠偏：
  - `NEED_REVIEW` 是 **verifier 的决策**，不是字段状态，两者必须分层（本项目的 `ReviewItem` vs `ValueStatus` 正是分开的）；
  - 论文**没有**"canonical mapping 两级策略"，只有一个全局本体 + 跨市场对应关系；
  - 论文**没有**给出证据引用 schema，只有"evidence grounding + audit trail"原则 —— 本项目的证据模型是自建的。
- 不能复用：无许可证的代码不能进产品；其自动 REPAIR（改数）属于 Auditor 职责，本项目不实现。

## 2.2 AuditFlow（arXiv 2606.03031）

- 方法：双图符号环境（可复用 US-GAAP taxonomy 图 + filing 证据图）+ typed tools（取数、遍历、计算、规则求值），两个 junior auditor 排查、senior 仅在分歧时介入，终裁由确定性 DQC 检查的证据聚合决定，而非 LLM 自报置信度。1000 例引擎记录的 DQC 违规集上 Joint ACC 87.70%（Checker-only 86.70%）。
- 开源状态：**未找到公开代码**。无 GitHub 仓库、无权重、无 Demo；GitHub 搜索 `Executable Symbolic Environments`、`AuditFlow XBRL`、`DQC.US.0126` 均 0 结果。论文仅写"将发布的代码或派生数据将……"，无 URL。
- 对本项目的价值（都是**接口边界**层面的）：
  - fact 节点字段：`concept id / value / unit / decimals / contextRef / period / dimensions` → 本项目的 `XbrlFactDetail` 与其一一对应；
  - context 节点：`entity + instant|duration + dimensions` → `documents/xbrl.py` 的 `XbrlContext`；
  - 工具粒度 `check_sign / check_calc_tree / check_dim_consistency / get_fact_history` 提示了 Reader 需要导出什么：**带 contextRef、dimensions、decimals 的原始事实**，以及"当场重算并显示期望值"的只读校验（本项目只做后者中的"数值转换可复算"）；
  - 指标 Joint ACC / VAcc 与失败三分 SER/EER/CER → 属于 Auditor 评测，不进入 Reader 指标。
- 明确划界：违规判定、规则归因、修复、底稿留痕全部属于 Auditor；Reader 只提供可判定所需的证据与上下文。

## 2.3 FinancialAuditBench（arXiv 2609.32835）

- 真实标题是 *Benchmark Construction under Differential Privacy Using Real-World Priors*。任务是**审计底稿完成与复核**（90 任务 = 45 完成 + 45 复核，6 个合成 engagement，平均 179 个文件，DP 统计 + 1100 小时专家参与）。
- 开源状态：代码 MIT `modus-audit/financial-audit-bench`；数据 `modusaudit/FinancialAuditBench`（HuggingFace）。
- 结论：**不适合作为 Reader 的评测集**。它评的是底稿编制/复核，不含"从财报 PDF 抽取三表"的 ground truth。
- 可借用：任务组织格式（binder 目录 + 底稿模板 + `rubric.json` 评分）与 `fab generate-synthetic-binder` 的合成数据思路 —— 本项目的小规模标注集沿用了"目录 + expected.json + 评分脚本"的结构。

## 2.4 可复用组件（均为已核实事实）

| 组件 | 版本 / 许可 | 本项目用法 | 备注 |
|---|---|---|---|
| Arelle (`arelle-release`) | 2.0.0，Python API / CLI / Web | **未接**，作为可选 `[arelle]` 依赖 | 需要完整 DTS 时才值得引入（presentation linkbase 判表、calculation 校验） |
| pdfplumber | 0.11.11，MIT | 运行时唯一 PDF 引擎 | 词级 x/y + `find_tables` |
| PyMuPDF | AGPL-3.0 | **仅 dev 依赖**，用于合成测试 PDF | 不进运行时，避免 AGPL 传染到交付物 |
| LangGraph | 1.2.24 | 编排 / checkpointer / interrupt | `InMemorySaver` 与 `SqliteSaver` 均已验证 |
| US-GAAP taxonomy | FASB 年度发布 | `data/canonical/canonical_taxonomy.yaml` 中的 `us-gaap:*` 标签 | 根域有 403 反爬，标签名手工维护 |
| IFRS taxonomy | IFRS Foundation 年度版 | 科目表中预留 `ifrs-full:*` | 未做本地化输出 |
| SEC EDGAR | `data.sec.gov/submissions/CIK##########.json`；`efts.sec.gov/LATEST/search-index` | 未集成，仅作为取真实 10-K 的来源 | 请求必须带 User-Agent |
| FinQA | MIT，EMNLP 2021 | 未使用 | 数值推理 QA，不是三表抽取标注 |
| TAT-QA | MIT，16,552 问 | 未使用 | 表格+文本混合问答 |

## 2.5 结论：复用什么、自己写什么

**直接复用（成熟组件）**：pdfplumber（PDF 词/表）、lxml（XBRL）、LangGraph（状态机、检查点、人工介入）、Pydantic v2（契约与序列化）、jsonschema（合规校验）。

**借鉴设计而非代码**：FinReporting 的状态枚举与 FR/CR/ACC 口径、AuditFlow 的 fact/context 字段与"证据 → 可执行校验"分层。

**必须自己写**：语句定位与行还原、编号解析（括号负数/破折号/缩放）、canonical 科目表与映射链、证据模型、review 队列语义、Reader/Auditor 契约。

**明确不采纳**：把 LLM 当解析器（违反"确定性优先"）、用论文描述冒充可用代码、把审计规则塞进 Reader。
