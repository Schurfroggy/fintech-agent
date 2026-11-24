# GOOGL财务分析与复核

- Reader 运行编号 `20261124T013129-4284fd`
- [本次读取配对的 SEC 10-K HTML](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html)
- 原件 SHA-256 `46964d4f5b7b3fc7019b50782e4888f5cd676f6771d1d5342fd6e69c27cee56d`
- SEC 申报编号 `0001652044-26-000018`
- Reader 状态 `success`
- 披露日 2026-02-05
- [SEC 披露的原始 10-K](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm)

## 分析报告

### 资产负债表

- 2025 年资产总计为 595,281,000,000 USD[^1]。
- 2025 年负债和所有者权益总计为 595,281,000,000 USD[^2]。
- 2025 年所有者权益合计为 415,265,000,000 USD[^3]。
- 2025 年cash\_and\_cash\_equivalents为 30,708,000,000 USD[^4]。
- 2025 年marketable\_securities\_current为 96,135,000,000 USD[^5]。
- 2025 年long\_term\_debt为 46,547,000,000 USD[^6]。

### 利润表

- 2025 年营业总收入为 402,836,000,000 USD[^7]。
- 2025 年营业成本为 162,535,000,000 USD[^8]。
- 2025 年营业利润为 129,039,000,000 USD[^9]。
- 2025 年净利润为 132,170,000,000 USD[^10]。
- 2025 年provision\_for\_income\_taxes为 26,656,000,000 USD[^11]。
- 2025 年营业总收入同比变动 15.09%[^7][^12]。
- 2025 年净利润同比变动 32.01%[^10][^13]。

### 现金流量表

- 2025 年经营活动现金流量净额为 164,713,000,000 USD[^14]。
- 2025 年投资活动现金流量净额为 -120,291,000,000 USD[^15]。
- 2025 年筹资活动现金流量净额为 -37,388,000,000 USD[^16]。
- 2025 年现金及现金等价物净增加额为 7,242,000,000 USD[^17]。
- 2025 年经营活动现金流量净额同比变动 31.46%[^14][^18]。

### 经营披露

- 经营活动现金流净额高于净利润，表明经营现金回流与会计利润之间存在差异。[^19][^20]

## ReaderResult 复核

共 39 条事实。核验一致 34 条，已修正 0 条，有差异 0 条，待复核 5 条。

| 事实 ID | 科目 | 抽取值 | 原件值 | 差额 | 复核结果 |
| --- | --- | --- | --- | --- | --- |
| `FR-BS-total_shareholders_equity` | 所有者权益合计 | 415,265,000,000 USD | 415,265,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^3] |
| `FR-BS-total_liabilities_and_shareholders_equity` | 负债和所有者权益总计 | 595,281,000,000 USD | 595,281,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^2] |
| `FR-BS-total_liabilities` | 负债合计 | 180,016,000,000 USD | 180,016,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^21] |
| `FR-BS-total_current_liabilities` | total\_current\_liabilities | 102,745,000,000 USD | 102,745,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^22] |
| `FR-BS-total_current_assets` | 流动资产合计 | 206,038,000,000 USD | 206,038,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^23] |
| `FR-BS-total_assets` | 资产总计 | 595,281,000,000 USD | 595,281,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^1] |
| `FR-BS-short_term_debt` | short\_term\_debt | 1,996,000,000 USD | 待确认 | — | 待复核。全文未找到同科目、同期间及合并口径的主表单元格 |
| `FR-BS-retained_earnings` | retained\_earnings | 324,055,000,000 USD | 324,055,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^24] |
| `FR-BS-other_noncurrent_liabilities` | other\_noncurrent\_liabilities | 8,449,000,000 USD | 8,449,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^25] |
| `FR-BS-other_noncurrent_assets` | other\_noncurrent\_assets | 16,245,000,000 USD | 16,245,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^26] |
| `FR-BS-other_current_assets` | other\_current\_assets | 16,309,000,000 USD | 16,309,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^27] |
| `FR-BS-marketable_securities_current` | marketable\_securities\_current | 96,135,000,000 USD | 96,135,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^5] |
| `FR-BS-long_term_debt` | long\_term\_debt | 46,547,000,000 USD | 46,547,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^6] |
| `FR-BS-goodwill` | goodwill | 33,380,000,000 USD | 33,380,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^28] |
| `FR-BS-common_stock` | common\_stock | 93,126,000,000 USD | 待确认 | — | 待复核。全文未找到同科目、同期间及合并口径的主表单元格 |
| `FR-BS-cash_and_cash_equivalents` | cash\_and\_cash\_equivalents | 30,708,000,000 USD | 30,708,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^4] |
| `FR-BS-accumulated_other_comprehensive_income_or_loss` | accumulated\_other\_comprehensive\_income\_or\_loss | -1,916,000,000 USD | -1,916,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^29] |
| `FR-BS-accounts_receivable` | accounts\_receivable | 62,886,000,000 USD | 62,886,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^30] |
| `FR-BS-accounts_payable` | accounts\_payable | 12,200,000,000 USD | 12,200,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^31] |
| `FR-IS-total_revenue` | 营业总收入 | 402,836,000,000 USD | 402,836,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^7] |
| `FR-IS-shares_outstanding_diluted` | shares\_outstanding\_diluted | 12,230,000,000 股 | 待确认 | — | 待复核。全文未找到同科目、同期间及合并口径的主表单元格 |
| `FR-IS-shares_outstanding_basic` | shares\_outstanding\_basic | 12,116,000,000 股 | 待确认 | — | 待复核。全文未找到同科目、同期间及合并口径的主表单元格 |
| `FR-IS-provision_for_income_taxes` | provision\_for\_income\_taxes | 26,656,000,000 USD | 26,656,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^11] |
| `FR-IS-operating_income` | 营业利润 | 129,039,000,000 USD | 129,039,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^9] |
| `FR-IS-operating_expenses` | operating\_expenses | 273,797,000,000 USD | 待确认 | — | 待复核。全文未找到同科目、同期间及合并口径的主表单元格 |
| `FR-IS-non_operating_income_expense_net` | non\_operating\_income\_expense\_net | 29,787,000,000 USD | 29,787,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^32] |
| `FR-IS-net_income_per_share_diluted` | 稀释每股收益 | 10.81 披露币种/股 | 10.81 USD/股 | — | 核验一致。科目、金额、期间、单位及列的口径一致[^33] |
| `FR-IS-net_income_per_share_basic` | 基本每股收益 | 10.91 披露币种/股 | 10.91 USD/股 | — | 核验一致。科目、金额、期间、单位及列的口径一致[^34] |
| `FR-IS-net_income` | 净利润 | 132,170,000,000 USD | 132,170,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^10] |
| `FR-IS-income_before_income_taxes` | income\_before\_income\_taxes | 158,826,000,000 USD | 158,826,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^35] |
| `FR-IS-cost_of_revenue` | 营业成本 | 162,535,000,000 USD | 162,535,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^8] |
| `FR-CF-net_income` | 净利润 | 132,170,000,000 USD | 132,170,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^36] |
| `FR-CF-net_change_in_cash` | 现金及现金等价物净增加额 | 7,242,000,000 USD | 7,242,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^17] |
| `FR-CF-net_cash_operating` | 经营活动现金流量净额 | 164,713,000,000 USD | 164,713,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^14] |
| `FR-CF-net_cash_investing` | 投资活动现金流量净额 | -120,291,000,000 USD | -120,291,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^15] |
| `FR-CF-net_cash_financing` | 筹资活动现金流量净额 | -37,388,000,000 USD | -37,388,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^16] |
| `FR-CF-effect_of_exchange_rates_on_cash` | effect\_of\_exchange\_rates\_on\_cash | 208,000,000 USD | 208,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^37] |
| `FR-CF-cash_end_of_period` | 期末现金及现金等价物余额 | 30,708,000,000 USD | 30,708,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^38] |
| `FR-CF-cash_beginning_of_period` | 期初现金及现金等价物余额 | 23,466,000,000 USD | 23,466,000,000 USD | — | 核验一致。科目、金额、期间、单位及列的口径一致[^39] |

## 三表勾稽（回写后）

- `BS1` 资产总计 = 负债合计 + 所有者权益合计[^1][^21][^3]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1500000。
- `BS2` 资产总计 = 负债和所有者权益总计[^1][^2]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1000000。
- `IS1` 净利润 = 利润总额 − 所得税费用[^10][^35][^11]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1500000。
- `CF1` 期末现金 = 期初现金 + 现金净增加额[^38][^39][^17]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1500000。
- `CF2` 现金净增加额 = 经营 + 投资 + 筹资现金流净额 + 汇率变动影响[^17][^14][^15][^16][^37]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 2500000。
- `CROSS1` 资产负债表现金及现金等价物 = 现金流量表期末现金及现金等价物[^4][^38]。核验一致，JSON 数值差额 0，原件差额 0，披露精度容差 1000000。

## 草稿复核

- `C001` 资产总计[^1]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C002` 负债和所有者权益总计[^2]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C003` 所有者权益合计[^3]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C004` cash\_and\_cash\_equivalents[^4]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C005` marketable\_securities\_current[^5]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C006` long\_term\_debt[^6]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C007` 营业总收入[^7]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C008` 营业成本[^8]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C009` 营业利润[^9]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C010` 净利润[^10]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C011` provision\_for\_income\_taxes[^11]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C012` 经营活动现金流量净额[^14]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C013` 投资活动现金流量净额[^15]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C014` 筹资活动现金流量净额[^16]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C015` 现金及现金等价物净增加额[^17]。核验一致，科目、金额、期间、单位及列的口径一致。
- `C016` 营业总收入同比[^7][^12]。核验一致，(402836000000 − 350018000000) ÷ 350018000000 × 100%，结果保留两位小数。
- `C017` 净利润同比[^10][^13]。核验一致，(132170000000 − 100118000000) ÷ 100118000000 × 100%，结果保留两位小数。
- `C018` 经营活动现金流量净额同比[^14][^18]。核验一致，(164713000000 − 125299000000) ÷ 125299000000 × 100%，结果保留两位小数。
- `C019` 经营活动现金流净额高于净利润，表明经营现金回流与会计利润之间存在差异。[^19][^20]。核验一致，原件现金流量摘要显示2025年和2024年经营活动现金流净额分别为$164,713 million和$125,299 million；合并利润表摘要显示同期净利润分别为$132,170 million和$100,118 million。两年经营活动现金流净额均高于净利润，可直接支持两者存在差异的表述。。

## 原件证据

[^1]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-117)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Total assets $ 450,256 $ 595,281
[^2]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-187)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Total liabilities and stockholders’ equity $ 450,256 $ 595,281
[^3]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-185)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Total stockholders’ equity 325,084 415,265
[^4]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-93)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Cash and cash equivalents $ 23,466 $ 30,708
[^5]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-95)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Marketable securities 72,191 96,135
[^6]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-131)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Long-term debt 10,883 46,547
[^7]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-190)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD × 1,000,000。Revenues $ 307,394 $ 350,018 $ 402,836
[^8]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-193)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD × 1,000,000。Cost of revenues 133,332 146,306 162,535
[^9]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-208)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD × 1,000,000。Income from operations 84,293 112,390 129,039
[^10]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-220)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD × 1,000,000。Net income $ 73,795 $ 100,118 $ 132,170
[^11]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-217)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD × 1,000,000。Provision for income taxes 11,922 19,697 26,656
[^12]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-189)，CONSOLIDATED STATEMENTS OF INCOME，2024-12-31列，单位 USD × 1,000,000。Revenues $ 307,394 $ 350,018 $ 402,836
[^13]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-219)，CONSOLIDATED STATEMENTS OF INCOME，2024-12-31列，单位 USD × 1,000,000。Net income $ 73,795 $ 100,118 $ 132,170
[^14]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-381)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Net cash provided by operating activities 101,746 125,299 164,713
[^15]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-405)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Net cash used in investing activities (27,063) (45,536) (120,291)
[^16]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-426)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Net cash used in financing activities (72,093) (79,733) (37,388)
[^17]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-432)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Net increase (decrease) in cash and cash equivalents 2,169 (582) 7,242
[^18]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-380)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2024-12-31列，单位 USD × 1,000,000。Net cash provided by operating activities 101,746 125,299 164,713
[^19]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#i6be430fe3ebf411481dcec8b0abe9149_2102)，HTML 分段 38，提取行 21。Net cash provided by operating activities $ 125,299 $ 164,713
[^20]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#i6be430fe3ebf411481dcec8b0abe9149_94)，HTML 分段 33，提取行 21。Net income $ 100,118 $ 132,170 $ 32,052 32 %
[^21]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-139)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Total liabilities 125,172 180,016
[^22]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-129)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Total current liabilities 89,122 102,745
[^23]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-103)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Total current assets 163,711 206,038
[^24]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-183)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Retained earnings 245,084 324,055
[^25]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-137)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Other long-term liabilities 4,694 8,449
[^26]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-115)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Other non-current assets 14,874 16,245
[^27]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-101)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Other current assets 15,714 16,309
[^28]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-113)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Goodwill 31,885 33,380
[^29]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-181)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Accumulated other comprehensive income (loss) (4,800) (1,916)
[^30]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-99)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Accounts receivable, net 52,340 62,886
[^31]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-119)，CONSOLIDATED BALANCE SHEETS，2025-12-31列，单位 USD × 1,000,000。Accounts payable $ 7,987 $ 12,200
[^32]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-211)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD × 1,000,000。Other income (expense), net 1,424 7,425 29,787
[^33]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-226)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD/股 × 1。Diluted net income per share (Note 12) $ 5.80 $ 8.04 $ 10.81
[^34]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-223)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD/股 × 1。Basic net income per share (Note 12) $ 5.84 $ 8.13 $ 10.91
[^35]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-214)，CONSOLIDATED STATEMENTS OF INCOME，2025-12-31列，单位 USD × 1,000,000。Income before income taxes 85,717 119,815 158,826
[^36]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-342)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Net income $ 73,795 $ 100,118 $ 132,170
[^37]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-429)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Effect of exchange rate changes on cash and cash equivalents (421) (612) 208
[^38]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-438)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Cash and cash equivalents at end of period $ 24,048 $ 23,466 $ 30,708
[^39]: [SEC 10-K 原文](../out/finreporting/20261124T013129-4284fd/original/GOOGL-ALPHABET-FY2025-10-K.html#f-435)，CONSOLIDATED STATEMENTS OF CASH FLOWS，2025-12-31列，单位 USD × 1,000,000。Cash and cash equivalents at beginning of period 21,879 24,048 23,466
