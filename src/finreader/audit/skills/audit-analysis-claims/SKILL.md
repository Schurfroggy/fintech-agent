---
name: audit-analysis-claims
description: 独立定位原件证据，核验分析草稿的金额、复算指标和文字主张。
---

1. inspect_claim 输入 claim_id，查看草稿项、已有数值复算或后续查询。
2. 文字主张先在原年报全文搜索并读原页。明确证据的主体、期间和表述归属。有金额的主张优先通过已算好的结构化金额和同比项核对。
3. 用 record_narrative 提交 claim_id、status、evidence_ids 和 reason。status 可为 verified、difference 或 review。支持或冲突的结论需要当前会话读过的原文。因果解释只在原文直接支持关系时确认，并注明披露方。
4. 要比较年报里的明确收入文字与三表数字，先用 search 或 read_page 找到同一行中带报告年度、收入科目、金额和单位的披露，再调用 check_disclosure，传 fact_id 和 evidence_id。程序记录能够对齐的复算。
5. 用 submit_audit 结束。无法证实的文字也要记录 review 和具体原因。

示例动作
{"op":"record_narrative","review":{"claim_id":"C001","status":"review","evidence_ids":[],"reason":"原件只披露了数值，因果关系缺少原文支持。"}}
