---
name: audit-reader-result
description: 复核 ReaderResult 的事实与原件披露及勾稽关系。
---

1. 程序已经为 Reader 导出的每个 fact_id 建立复核记录。可用 inspect_fact 读取某项的结论及证据。
2. 将资产负债表时点、本期或上期列、母公司或合并范围、币种与金额单位作为取证口径。原件表头的倍率用于把披露金额换算为基础单位。
3. 缺项和明确的零分别处理。候选口径不明确时交给人工。
4. 固定勾稽由程序计算。inspect_fact 和 read_page 可查看组成项的证据。
5. 程序把主表可唯一核实的字段写回 ReaderResult，并在报告中列出变更和证据。
