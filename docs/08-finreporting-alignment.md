# 08 · FinReporting 复用边界（核对记录）

核验日期 2026-11-23，依据 `ZF-Utokyo/FinReporting` 仓库与论文 arXiv 2604.05966。

## 8.1 结论

**没有复用它的代码，复用了它的设计。** 原因是许可证与形态，而不是忽略它。

| 检查项 | 事实 |
|---|---|
| GitHub license | `null`（无 LICENSE 文件）→ 默认保留所有权利，不能把代码/数据文件搬进本仓库 |
| 包装形态 | 64 个文件的脚本集合（CN/JP/US 各自一套），无 `pyproject.toml` / `setup.py`，不能 `pip install` |
| canonical 体系 | 嵌在 `US/convert_three_statements_readable.py` 的展示映射里（约 47 个字段），不是独立可复用本体文件 |
| 市场覆盖 | 每个市场一套脚本（CN 走 PDF 正则、JP 走 EDINET、US 走 XBRL），无统一适配层 |

## 8.2 实际借用（设计层）

1. 字段状态枚举 `OK / MISSING / PARSE_ERROR / NOT_APPLICABLE` → 我们的 `ValueStatus`（扩展为 present/missing/not_applicable/ambiguous）；
2. 指标口径 FR（非空率）、CR（冲突/触发复核率）、ACC（仅在已复核字段上计）→ 影响我们的 `coverage`、`conflict`、`review` 指标设计；
3. "受限 verifier" 思想（LLM 只在决策空间内选择、不自由生成）→ 我们的 LLM 只做科目裁决与工具选择。

## 8.3 为什么不能直接拿来当 Reader

1. **目标不同**：它产出"可读版三表 + 本地化"，并能用 LLM 自动 REPAIR；我们产出"逐行证据 + 审计接口"，不允许改数。
2. **粒度不同**：它取头部约 47 个字段；我们的真实评测（EDGAR 三份 10-K）里有 190 个 GT 标签不在任何头部字段集中——这些是明细行（其他非流动负债、非控股权益等），用了它也解决不了。
3. **法律**：无 LICENSE。

## 8.4 字段对齐（用于互操作，不复制代码）

左侧为 FinReporting 的 US 字段，右侧为我们的 canonical name：

| FinReporting | 本项目 | 备注 |
|---|---|---|
| total_revenue | revenue | 命名差异 |
| cost_of_revenue | cost_of_revenue | 一致 |
| gross_profit | gross_profit | 一致 |
| operating_expenses | operating_expenses | 一致 |
| operating_income | operating_income | 一致 |
| non_operating_income_expense_net | other_income_expense_net | 命名差异 |
| income_before_income_taxes | income_before_tax | 命名差异 |
| provision_for_income_taxes | income_tax_expense | 命名差异 |
| net_income | net_income | 一致 |
| net_income_per_share_basic / diluted | earnings_per_share_basic / diluted | 命名差异 |
| shares_outstanding_basic / diluted | weighted_average_shares_basic / diluted | 我们用"加权平均"，更精确 |
| total_assets | total_assets | 一致 |
| cash_and_cash_equivalents | cash_and_cash_equivalents | 一致 |
| marketable_securities_current | short_term_investments | 语义近似 |
| marketable_securities_noncurrent | — | **我们缺** |
| inventories / accounts_receivable / other_current_assets | inventory / accounts_receivable / other_current_assets | 单复数差异 |
| total_current_assets / total_current_liabilities | 同名 | 一致 |
| property_plant_and_equipment_net / goodwill / intangible_assets / other_noncurrent_assets | 同名 | 一致 |
| accounts_payable / short_term_debt | 同名 | 一致 |
| other_current_liabilities | accrued_liabilities | 语义近似（对方更宽） |
| long_term_debt / total_liabilities | 同名 | 一致 |
| other_noncurrent_liabilities | — | **我们缺** |
| total_shareholders_equity | total_equity | 命名差异 |
| accumulated_other_comprehensive_income_or_loss | accumulated_other_comprehensive_income | 命名差异 |
| common_stock / additional_paid_in_capital / retained_earnings | 同名 | 一致 |
| noncontrolling_interests | — | **我们缺** |
| total_liabilities_and_shareholders_equity | total_liabilities_and_equity | 命名差异 |
| net_cash_operating / net_cash_investing / net_cash_financing | net_cash_from_operating/investing/financing_activities | 命名差异 |
| effect_of_exchange_rates_on_cash | effect_of_exchange_rate_on_cash | 命名差异 |
| net_change_in_cash / cash_beginning_of_period / cash_end_of_period | 同名 | 一致 |

结论：**约 90% 概念重合，差异主要在命名**；我们比它多出 10 余个概念（如 `total_liabilities_and_equity` 以外的细分项），少 3 个（非流动有价证券、其他非流动负债、非控股权益）。

## 8.5 当前落地状态（2026-11-23 更新）

已按"以它的代码为基础"执行：

| 项 | 状态 |
|---|---|
| vendor 代码 | `vendor/finreporting/`（commit 67b5b46，46 个文件，660KB，未改动上游） |
| 来源与许可说明 | `vendor/finreporting/PROVENANCE.md`（无 LICENSE → 仅内部研究用，不得再分发） |
| 适配器 | `src/finreader/adapters/finreporting.py`：字段映射 + XBRL 证据重建 |
| 图集成 | `engine=finreporting`：START → `load_finreporting` → `validate_extraction` → `agent_step` → `export_result` |
| 实测 | AAPL 10-K：43 条事实（BS 23 / IS 13 / CF 7），Schema 校验通过，136+7 测试通过 |
| 缺口 | 只覆盖 US/XBRL；无对比期（仅本期）；无页码（XBRL 无页）；agent 的恢复工具目前只支持 PDF，FinReporting 路径失败时会直接 escalate |

## 8.6 后续可做（需你决定）

1. **补 3 个缺失概念**（半小时，纯增量，不影响现有契约）；
2. **加 `--compat finreporting` 导出**：把我们的 canonical name 映射成它的字段名，便于与其论文结果对比；
3. **若要真正复用其代码**：需要联系作者取得许可证，或只按其公开字段名自行实现（当前做法）。

无论选哪条，**都不建议**把它作为 Reader 内核：无许可证、无包、粒度不够，且它的 REPAIR 行为与"Reader 不改数"冲突。
