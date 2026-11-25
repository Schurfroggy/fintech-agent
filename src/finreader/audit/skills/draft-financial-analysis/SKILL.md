---
name: draft-financial-analysis
description: 按 ReaderResult 规划三表分析草稿，并生成有明确核验对象的文字主张。
---

1. 根据任务里的 fact_id 选择本期关键科目。已有数据的三张表都要在 amounts 里各选至少一项。
2. 区分营业总收入与营业收入、净利润与归母净利润、经营活动现金流与现金净变动。
3. growth 至多选三项有同比意义的本期科目。程序会从原年报查找上期列并计算同比。
4. 如需写经营解释，先用 search 和 read_page 看年报披露，再以自己的话写一条能够核验的短句。将原文可检索的短语写在 query。金额和同比用 amounts 或 growth 表达。
5. 用 submit_draft 提交。分析正文里的金额、同比和编号由程序生成。

示例动作
{"op":"submit_draft","plan":{"amounts":["有效事实ID"],"growth":[],"narratives":[{"text":"管理层将增长归因于销售规模扩大。","query":"销售规模扩大"}]}}
