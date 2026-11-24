# NVDA财务分析与复核

- Reader 运行编号 `20261124T013038-4fff1e`
- [本次读取配对的 SEC 10-K HTML](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html)
- 原件 SHA-256 `f7b182a440ee1f9b52688accb1986ef5b9667932fd08145c535bbd719343db05`
- SEC 申报编号 `0001045810-26-000021`
- Reader 状态 `success`
- 披露日 2026-02-25
- [SEC 披露的原始 10-K](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm)

## 分析报告

### 资产负债表

- 2026 年资产总计为 206,803,000,000 USD[^1]。
- 2026 年流动资产合计为 125,605,000,000 USD[^2]。
- 2026 年accounts\_receivable为 38,466,000,000 USD[^3]。
- 2026 年inventories为 21,403,000,000 USD[^4]。
- 2026 年负债合计为 49,510,000,000 USD[^5]。
- 2026 年所有者权益合计为 157,293,000,000 USD[^6]。

### 利润表

- 2026 年营业总收入为 215,938,000,000 USD[^7]，原草稿差异见下方复核清单。
- 2026 年毛利为 153,463,000,000 USD[^8]，原草稿差异见下方复核清单。
- 2026 年营业利润为 130,387,000,000 USD[^9]，原草稿差异见下方复核清单。
- 2026 年净利润为 120,067,000,000 USD[^10]，原草稿差异见下方复核清单。
- 2026 年营业总收入同比变动 65.47%[^7][^11]。
- 2026 年净利润同比变动 64.75%[^10][^12]。

### 现金流量表

- 2026 年经营活动现金流量净额为 102,718,000,000 USD[^13]，原草稿差异见下方复核清单。
- 2026 年投资活动现金流量净额为 -52,228,000,000 USD[^14]，原草稿差异见下方复核清单。
- 2026 年筹资活动现金流量净额为 -48,474,000,000 USD[^15]，原草稿差异见下方复核清单。
- 2026 年期末现金及现金等价物余额为 10,605,000,000 USD[^16]，原草稿差异见下方复核清单。
- 2026 年经营活动现金流量净额同比变动 60.27%[^13][^17]。

## ReaderResult 复核

共 41 条事实。核验一致 20 条，已修正 20 条，有差异 0 条，待复核 1 条。

| 事实 ID | 科目 | 抽取值 | 原件值 | 差额 | 复核结果 |
| --- | --- | --- | --- | --- | --- |
| `FR-BS-total_shareholders_equity` | 所有者权益合计 | 157,293,000,000 USD | 157,293,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^6] |
| `FR-BS-total_liabilities_and_shareholders_equity` | 负债和所有者权益总计 | 206,803,000,000 USD | 206,803,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^18] |
| `FR-BS-total_liabilities` | 负债合计 | 49,510,000,000 USD | 49,510,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^5] |
| `FR-BS-total_current_liabilities` | total\_current\_liabilities | 32,163,000,000 USD | 32,163,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^19] |
| `FR-BS-total_current_assets` | 流动资产合计 | 125,605,000,000 USD | 125,605,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^2] |
| `FR-BS-total_assets` | 资产总计 | 206,803,000,000 USD | 206,803,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^1] |
| `FR-BS-short_term_debt` | short\_term\_debt | 999,000,000 USD | 待确认 | — | 待复核。全文未找到同科目、同期间及合并口径的主表单元格 |
| `FR-BS-retained_earnings` | retained\_earnings | 146,973,000,000 USD | 146,973,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^20] |
| `FR-BS-property_plant_and_equipment_net` | property\_plant\_and\_equipment\_net | 10,383,000,000 USD | 10,383,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^21] |
| `FR-BS-other_noncurrent_liabilities` | other\_noncurrent\_liabilities | 7,306,000,000 USD | 7,306,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^22] |
| `FR-BS-other_noncurrent_assets` | other\_noncurrent\_assets | 8,301,000,000 USD | 8,301,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^23] |
| `FR-BS-long_term_debt` | long\_term\_debt | 7,469,000,000 USD | 7,469,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^24] |
| `FR-BS-inventories` | inventories | 21,403,000,000 USD | 21,403,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^4] |
| `FR-BS-intangible_assets` | intangible\_assets | 3,306,000,000 USD | 3,306,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^25] |
| `FR-BS-goodwill` | goodwill | 20,832,000,000 USD | 20,832,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^26] |
| `FR-BS-common_stock` | common\_stock | 24,000,000 USD | 24,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^27] |
| `FR-BS-cash_and_cash_equivalents` | cash\_and\_cash\_equivalents | 10,605,000,000 USD | 10,605,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^28] |
| `FR-BS-additional_paid_in_capital` | additional\_paid\_in\_capital | 10,118,000,000 USD | 10,118,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^29] |
| `FR-BS-accumulated_other_comprehensive_income_or_loss` | accumulated\_other\_comprehensive\_income\_or\_loss | 178,000,000 USD | 178,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^30] |
| `FR-BS-accounts_receivable` | accounts\_receivable | 38,466,000,000 USD | 38,466,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^3] |
| `FR-BS-accounts_payable` | accounts\_payable | 9,812,000,000 USD | 9,812,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^31] |
| `FR-IS-total_revenue` | 营业总收入 | 215,938,000,000 USD | 215,938,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^7] |
| `FR-IS-shares_outstanding_diluted` | shares\_outstanding\_diluted | 24,514,000,000 股 | 24,514,000,000 股 | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^32] |
| `FR-IS-shares_outstanding_basic` | shares\_outstanding\_basic | 24,359,000,000 股 | 24,359,000,000 股 | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^33] |
| `FR-IS-provision_for_income_taxes` | provision\_for\_income\_taxes | 21,383,000,000 USD | 21,383,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^34] |
| `FR-IS-operating_income` | 营业利润 | 130,387,000,000 USD | 130,387,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^9] |
| `FR-IS-operating_expenses` | operating\_expenses | 23,076,000,000 USD | 23,076,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^35] |
| `FR-IS-non_operating_income_expense_net` | non\_operating\_income\_expense\_net | 11,063,000,000 USD | 11,063,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^36] |
| `FR-IS-net_income_per_share_diluted` | 稀释每股收益 | 4.9 披露币种/股 | 4.90 USD/股 | 0.00 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^37] |
| `FR-IS-net_income_per_share_basic` | 基本每股收益 | 4.93 披露币种/股 | 4.93 USD/股 | 0.00 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^38] |
| `FR-IS-net_income` | 净利润 | 120,067,000,000 USD | 120,067,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^10] |
| `FR-IS-income_before_income_taxes` | income\_before\_income\_taxes | 141,450,000,000 USD | 141,450,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^39] |
| `FR-IS-gross_profit` | 毛利 | 153,463,000,000 USD | 153,463,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^8] |
| `FR-IS-cost_of_revenue` | 营业成本 | 62,475,000,000 USD | 62,475,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^40] |
| `FR-CF-net_income` | 净利润 | 120,067,000,000 USD | 120,067,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^41] |
| `FR-CF-net_change_in_cash` | 现金及现金等价物净增加额 | 2,016,000,000 USD | 2,016,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^42] |
| `FR-CF-net_cash_operating` | 经营活动现金流量净额 | 102,718,000,000 USD | 102,718,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^13] |
| `FR-CF-net_cash_investing` | 投资活动现金流量净额 | -52,228,000,000 USD | -52,228,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^14] |
| `FR-CF-net_cash_financing` | 筹资活动现金流量净额 | -48,474,000,000 USD | -48,474,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^15] |
| `FR-CF-cash_end_of_period` | 期末现金及现金等价物余额 | 10,605,000,000 USD | 10,605,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^16] |
| `FR-CF-cash_beginning_of_period` | 期初现金及现金等价物余额 | 8,589,000,000 USD | 8,589,000,000 USD | 0 | 已修正。报告期起始应为 2025-01-27，Reader 记录为 2025-01-26[^43] |

## ReaderResult JSON 修正记录

| 事实 ID | 科目 | 字段 | 原值 | 修正值 | 证据 |
| --- | --- | --- | --- | --- | --- |
| `FR-IS-total_revenue` | 营业总收入 | `period_start` | `2025-01-26` | `2025-01-27` | [^7] |
| `FR-IS-shares_outstanding_diluted` | shares\_outstanding\_diluted | `period_start` | `2025-01-26` | `2025-01-27` | [^32] |
| `FR-IS-shares_outstanding_basic` | shares\_outstanding\_basic | `period_start` | `2025-01-26` | `2025-01-27` | [^33] |
| `FR-IS-provision_for_income_taxes` | provision\_for\_income\_taxes | `period_start` | `2025-01-26` | `2025-01-27` | [^34] |
| `FR-IS-operating_income` | 营业利润 | `period_start` | `2025-01-26` | `2025-01-27` | [^9] |
| `FR-IS-operating_expenses` | operating\_expenses | `period_start` | `2025-01-26` | `2025-01-27` | [^35] |
| `FR-IS-non_operating_income_expense_net` | non\_operating\_income\_expense\_net | `period_start` | `2025-01-26` | `2025-01-27` | [^36] |
| `FR-IS-net_income_per_share_diluted` | 稀释每股收益 | `period_start` | `2025-01-26` | `2025-01-27` | [^37] |
| `FR-IS-net_income_per_share_basic` | 基本每股收益 | `period_start` | `2025-01-26` | `2025-01-27` | [^38] |
| `FR-IS-net_income` | 净利润 | `period_start` | `2025-01-26` | `2025-01-27` | [^10] |
| `FR-IS-income_before_income_taxes` | income\_before\_income\_taxes | `period_start` | `2025-01-26` | `2025-01-27` | [^39] |
| `FR-IS-gross_profit` | 毛利 | `period_start` | `2025-01-26` | `2025-01-27` | [^8] |
| `FR-IS-cost_of_revenue` | 营业成本 | `period_start` | `2025-01-26` | `2025-01-27` | [^40] |
| `FR-CF-net_income` | 净利润 | `period_start` | `2025-01-26` | `2025-01-27` | [^41] |
| `FR-CF-net_change_in_cash` | 现金及现金等价物净增加额 | `period_start` | `2025-01-26` | `2025-01-27` | [^42] |
| `FR-CF-net_cash_operating` | 经营活动现金流量净额 | `period_start` | `2025-01-26` | `2025-01-27` | [^13] |
| `FR-CF-net_cash_investing` | 投资活动现金流量净额 | `period_start` | `2025-01-26` | `2025-01-27` | [^14] |
| `FR-CF-net_cash_financing` | 筹资活动现金流量净额 | `period_start` | `2025-01-26` | `2025-01-27` | [^15] |
| `FR-CF-cash_end_of_period` | 期末现金及现金等价物余额 | `period_start` | `2025-01-26` | `2025-01-27` | [^16] |
| `FR-CF-cash_beginning_of_period` | 期初现金及现金等价物余额 | `period_start` | `2025-01-26` | `2025-01-27` | [^43] |

## 三表勾稽（回写后）

- `BS1` 资产总计 = 负债合计 + 所有者权益合计[^1][^5][^6]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1500000。
- `BS2` 资产总计 = 负债和所有者权益总计[^1][^18]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1000000。
- `IS1` 净利润 = 利润总额 − 所得税费用[^10][^39][^34]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1500000。
- `CF1` 期末现金 = 期初现金 + 现金净增加额[^16][^43][^42]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1500000。
- `CF2` 现金净增加额 = 经营 + 投资 + 筹资现金流净额 + 汇率变动影响。待复核，勾稽所需本期科目缺失或存在重复。
- `CROSS1` 资产负债表现金及现金等价物 = 现金流量表期末现金及现金等价物[^28][^16]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1000000。

## 草稿复核

- `C001` 资产总计[^1]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C002` 流动资产合计[^2]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C003` accounts\_receivable[^3]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C004` inventories[^4]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C005` 负债合计[^5]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C006` 所有者权益合计[^6]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C007` 营业总收入[^7]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 215,938,000,000（基础单位），复核值 215,938,000,000（基础单位）。
- `C008` 毛利[^8]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 153,463,000,000（基础单位），复核值 153,463,000,000（基础单位）。
- `C009` 营业利润[^9]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 130,387,000,000（基础单位），复核值 130,387,000,000（基础单位）。
- `C010` 净利润[^10]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 120,067,000,000（基础单位），复核值 120,067,000,000（基础单位）。
- `C011` 经营活动现金流量净额[^13]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 102,718,000,000（基础单位），复核值 102,718,000,000（基础单位）。
- `C012` 投资活动现金流量净额[^14]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 -52,228,000,000（基础单位），复核值 -52,228,000,000（基础单位）。
- `C013` 筹资活动现金流量净额[^15]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 -48,474,000,000（基础单位），复核值 -48,474,000,000（基础单位）。
- `C014` 期末现金及现金等价物余额[^16]。有差异，报告期起始应为 2025-01-27，Reader 记录为 2025-01-26。 草稿 10,605,000,000（基础单位），复核值 10,605,000,000（基础单位）。
- `C015` 营业总收入同比[^7][^11]。核验一致，(215938000000 − 130497000000) ÷ 130497000000 × 100%，结果保留两位小数。
- `C016` 净利润同比[^10][^12]。核验一致，(120067000000 − 72880000000) ÷ 72880000000 × 100%，结果保留两位小数。
- `C017` 经营活动现金流量净额同比[^13][^17]。核验一致，(102718000000 − 64089000000) ÷ 64089000000 × 100%，结果保留两位小数。

## 原件证据

[^1]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-167)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Total assets $ 206,803 $ 111,601
[^2]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-151)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Total current assets 125,605 80,126
[^3]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-145)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Accounts receivable, net 38,466 23,065
[^4]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-147)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Inventories 21,403 10,080
[^5]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-183)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Total liabilities 49,510 32,274
[^6]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-211)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Total shareholders' equity 157,293 79,327
[^7]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-72)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Revenue $ 215,938 $ 130,497 $ 60,922
[^8]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-78)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Gross profit 153,463 97,858 44,301
[^9]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-90)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Operating income 130,387 81,453 32,972
[^10]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-111)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Net income $ 120,067 $ 72,880 $ 29,760
[^11]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-73)，Consolidated Statements of Income，2025-01-26列，单位 USD × 1,000,000。Revenue $ 215,938 $ 130,497 $ 60,922
[^12]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-112)，Consolidated Statements of Income，2025-01-26列，单位 USD × 1,000,000。Net income $ 120,067 $ 72,880 $ 29,760
[^13]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-335)，Consolidated Statements of Cash Flows，2026-01-25列，单位 USD × 1,000,000。Net cash provided by operating activities 102,718 64,089 28,090
[^14]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-365)，Consolidated Statements of Cash Flows，2026-01-25列，单位 USD × 1,000,000。Net cash used in investing activities (52,228) (20,421) (10,566)
[^15]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-389)，Consolidated Statements of Cash Flows，2026-01-25列，单位 USD × 1,000,000。Net cash used in financing activities (48,474) (42,359) (13,633)
[^16]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-398)，Consolidated Statements of Cash Flows，2026-01-25列，单位 USD × 1,000,000。Cash and cash equivalents at end of period $ 10,605 $ 8,589 $ 7,280
[^17]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-336)，Consolidated Statements of Cash Flows，2025-01-26列，单位 USD × 1,000,000。Net cash provided by operating activities 102,718 64,089 28,090
[^18]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-213)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Total liabilities and shareholders' equity $ 206,803 $ 111,601
[^19]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-175)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Total current liabilities 32,163 18,047
[^20]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-209)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Retained earnings 146,973 68,038
[^21]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-153)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Property and equipment, net 10,383 6,283
[^22]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-181)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Other long-term liabilities 7,306 4,245
[^23]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-165)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Other assets 8,301 3,038
[^24]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-177)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Long-term debt 7,469 8,463
[^25]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-159)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Intangible assets, net 3,306 807
[^26]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-157)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Goodwill 20,832 5,188
[^27]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-203)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Common stock, $0.001 par value; 80,000 shares authorized; 24,304 shares issued and outstanding as of January 25, 2026; 24,477 shares issued and outstanding as of January 26, 2025 24 24
[^28]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-141)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Cash and cash equivalents $ 10,605 $ 8,589
[^29]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-205)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Additional paid-in capital 10,118 11,237
[^30]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-207)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Accumulated other comprehensive income 178 28
[^31]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-169)，Consolidated Balance Sheets，2026-01-25列，单位 USD × 1,000,000。Accounts payable $ 9,812 $ 6,310
[^32]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-123)，Consolidated Statements of Income，2026-01-25列，单位 shares × 1,000,000。Diluted 24,514 24,804 24,940
[^33]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-120)，Consolidated Statements of Income，2026-01-25列，单位 shares × 1,000,000。Basic 24,359 24,555 24,690
[^34]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-108)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Income tax expense 21,383 11,146 4,058
[^35]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-87)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Total operating expenses 23,076 16,405 11,329
[^36]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-102)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Total other income, net 11,063 2,573 846
[^37]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-117)，Consolidated Statements of Income，2026-01-25列，单位 USD/股 × 1。Diluted $ 4.90 $ 2.94 $ 1.19
[^38]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-114)，Consolidated Statements of Income，2026-01-25列，单位 USD/股 × 1。Basic $ 4.93 $ 2.97 $ 1.21
[^39]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-105)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Income before income tax 141,450 84,026 33,818
[^40]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-75)，Consolidated Statements of Income，2026-01-25列，单位 USD × 1,000,000。Cost of revenue 62,475 32,639 16,621
[^41]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-299)，Consolidated Statements of Cash Flows，2026-01-25列，单位 USD × 1,000,000。Net income $ 120,067 $ 72,880 $ 29,760
[^42]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-392)，Consolidated Statements of Cash Flows，2026-01-25列，单位 USD × 1,000,000。Change in cash and cash equivalents 2,016 1,309 3,891
[^43]: [SEC 10-K 原文](../out/finreporting/20261124T013038-4fff1e/original/NVDA-NVIDIA-FY2026-10-K.html#f-395)，Consolidated Statements of Cash Flows，2026-01-25列，单位 USD × 1,000,000。Cash and cash equivalents at beginning of period 8,589 7,280 3,389
