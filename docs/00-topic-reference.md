# fintech-agent
A fintech agent system.

## 选题参考

| 大类 | 细分任务与实际产出 | 代表性已有工作 |
| --- | --- | --- |
| 查数与计算 | 找到收入、应收账款等科目，识别单位和期间，计算同比、利润率或现金流比率，返回公式和证据页。 | FinQA 和 TAT-QA 基于给定的表格和文字考查数值推理。DocFinQA 为 7,437 道题补充完整披露文档，增加查找证据的难度。FinanceBench 公开了 150 道带答案、证据和页码的样例题，可用于检索和回答评测。[FinQA](https://aclanthology.org/2021.emnlp-main.300/) · [TAT-QA](https://aclanthology.org/2021.acl-long.254/) · [DocFinQA](https://aclanthology.org/2024.acl-short.42/) · [FinanceBench](https://github.com/patronus-ai/financebench) |
| 跨年、跨公司和附注分析 | 对齐各年报表，追踪经营变化，比较同行，判断管理层对利润变化的解释有无附注支持。 | HiREC 先定位对应的公司和报告，再检索段落，应对不同年份报告的相似章节。FinSAgent 按 10-K 章节分配检索角色，再汇合证据。FinLFQA 要求长答案中的分句可追溯到原文或可执行计算。[HiREC](https://aclanthology.org/2025.findings-acl.855/) · [FinSAgent](https://arxiv.org/abs/2607.18102) · [FinLFQA](https://aclanthology.org/2025.findings-emnlp.908/) |
| 财报核验与审计复核 | 检查三表勾稽关系、期间、单位、版本及文字与数字之间的冲突，输出差异、证据和待人工复核项。 | FinReporting 读取 XBRL 和 PDF，将三表映射到统一科目，再决定保留、修订或转人工复核。AuditFlow 用可执行会计规则验证 XBRL。在 1,000 条已记录的 DQC 规则违规样本上，使用 Claude Sonnet 4.6 的联合审计准确率为 87.7%，仅使用检查器时为 86.7%。FinancialAuditBench 公开了合成审计工作底稿任务，可测试现金余额核对等专项流程。[FinReporting](https://aclanthology.org/2026.acl-demo.71/) · [AuditFlow v2](https://arxiv.org/abs/2606.03031v2) · [FinancialAuditBench](https://github.com/modus-audit/financial-audit-bench) |
| 发布时的错报风险筛查 | 读取财报发布时可见的三表、管理层讨论或附注，输出各公司财年的风险分数、审核顺序和具体疑点。 | Beneish M-score 和 Dechow F-score 提供传统数值基线。Bao 等使用美国公司年度面板数据和 SEC 执法相关标签进行风险排序。EDINET-Bench 提供日本公司的原始报表，并根据后续更正构造代理标签。[Beneish](https://doi.org/10.2469/faj.v55.n5.2296) · [Dechow](https://doi.org/10.1111/j.1911-3846.2010.01041.x) · [Bao 等](https://github.com/JarFraud/FraudDetection) · [EDINET-Bench](https://github.com/SakanaAI/EDINET-Bench) |
| 已知案件的证据调查 | 定位受影响的报告、财年、科目和原文，比较原版与更正版，说明错报如何发生。 | AuditAgent 以会计科目引导多个文档智能体，在中国证监会已披露案件中定位证据。AuditFraudBench 对齐 SEC 原始及更正披露、会计数字和执法材料，考查利润归因、误导性表述识别及错报机制分类。[AuditAgent](https://arxiv.org/abs/2510.00156) · [AuditFraudBench](https://arxiv.org/abs/2606.08345) |
| 经营趋势与信用风险 | 预测下一年盈利方向，评估流动性或破产风险，并给出可核查的财务因素。 | EDINET-Bench 包含下一财年归母净利润升降预测任务，可与上一期方向和财务比率模型比较。Altman Z-score 是经典破产预测基线。UCI 台湾企业破产数据提供 6,819 条带标签记录，可用于测试风险模型。[EDINET-Bench](https://github.com/SakanaAI/EDINET-Bench) · [Altman](https://doi.org/10.1111/j.1540-6261.1968.tb00843.x) · [UCI 数据](https://archive.ics.uci.edu/dataset/572/taiwanese+bankruptcy+prediction) |
