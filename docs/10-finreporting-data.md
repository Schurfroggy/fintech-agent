# 10 · FinReporting 的评测数据：论文怎么说的，仓库里有什么

核验日期 2026-11-23。来源：论文 HTML（arXiv 2604.05966v2 §4.1）、仓库文件、完整 git 历史（8 个 commit）。

## 论文里的评测协议

| 项 | 内容 |
|---|---|
| 市场 | US / JP / CN |
| 样本量 | 每市场 **30 家** = 20 家 baseline（规则开发 + gold 标注）+ 10 家 challenge（留出集），合计 **90 家** |
| 覆盖对象 | **非金融企业**（明确排除银行、保险、券商） |
| 报表范围 | 合并报表、年度（FY）、IS/BS/CF |
| 指标字段 | 18 个核心字段（IS 5 / BS 7 / CF 6） |
| 数据来源 | US：SEC EDGAR 10-K XBRL；JP：EDINET 有价证券报告书（XBRL）；CN：巨潮 CNINFO 年报 PDF |
| Ground truth | 金融专家人工核验（canonical 映射 + 数值一致性） |
| 指标 | FR（非空率）、CR（冲突/转人工率）、ACC（在已复核字段上的准确率） |

论文报告（Table 1，GPT-4o 做 verifier）：

| 市场 | FR | CR | ACC |
|---|---|---|---|
| US | 95.56 | 15.56 | 90.23 |
| JP | 84.44 | 15.56 | 88.36 |
| CN | 63.33 | 40.56 | 82.11 |

## 仓库里实际有什么

| 资产 | 是否存在 |
|---|---|
| `eval/us_non_fin_20.csv` / `jp_...` / `cn_...` | ❌ **不存在**（`run_batch_pipeline.py` 会打印 `[WARN] list file not found` 并跳过） |
| 90 家的名单 / 10 家 challenge 划分 | ❌ 不在仓库，也不在 git 历史的任何提交里 |
| 人工 gold 标注（check_*.xlsx） | ❌ 未发布 |
| 批量运行日志 / 结构化输出 | ❌ 未发布 |
| `schemas/CN_Schemas.xlsx` | ✅（唯一的数据文件，中文科目表） |
| `examples/companies_sample.csv` | ✅ 仅 4 家：AAPL、WMT、300750、7203 |
| `examples/sample_manifest.csv` | ✅ 仅 1 行（AAPL 2024） |

论文的 Data License 段也说明：只发布代码、schema、评测模板、结构化输出与审计日志，**不包含原始财报**。

## 结论

1. **无法复现论文 Table 1**：公司名单、gold 标注、人工核对表都没公开；仓库里的 `eval/` 只有脚本。
2. **协议本身是可复现的**：来源、筛选条件、18 字段、FR/CR/ACC 定义都写清楚了，照着重建即可。
3. 我们已走的路正好对上：CNINFO 取 PDF（CN）、SEC EDGAR 取 XBRL（US）、东方财富做独立 GT。
4. **601318（保险）本就不在他们的评测范围内**——我们的验证应把保险/银行剔除，或单列为"市场外样本"。

## 复现计划（对齐他们的协议）

| 步骤 | 说明 |
|---|---|
| 1. 选样本 | 每市场 20 家非金融（制造业/消费/科技），来源：CNINFO、EDGAR |
| 2. 定义 18 字段 | 直接采用他们的 IS5/BS7/CF6 清单（`docs/08` 有字段映射） |
| 3. GT | CN 用东方财富 API；US 用 SEC XBRL 原始 facts（同源但独立于我们的解析） |
| 4. 指标 | 复刻 FR/CR/ACC，不另造指标 |
| 5. 排除 | 银行、保险、券商 |
