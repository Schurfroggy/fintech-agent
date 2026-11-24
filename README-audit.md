# 审计模块

审计节点 `audit_result` 固定接在 LangGraph 的 `export_result` 后。它使用导出的 `reader.v1.0` JSON 和本次读表所用的原始年报，先起草三表分析，再复核 JSON 的各条事实和草稿的各条主张。原件可以唯一核实的错误字段会写回同一个 JSON。

有文本层的 A 股年报使用 PDF 原件。读表时保存本次使用的 PDF 快照、SHA-256 和可获得的公告编号、披露日及原件链接。索引原件时重新验证指纹。公告编号适用于通过巨潮资讯选取的披露。传入本地 PDF 时，报告用文件指纹标识原件。

课堂包里的美股 10-K 使用同一 SEC 申报编号的 XBRL 和 HTML。XBRL 用于三表抽取，审计读取另存的 HTML 原件，检查封面的 CIK、报告期末和文件类型。美股报告记录申报编号、HTML 的 SHA-256 和原文锚点。

## 组件和 skills

| 组件 | 职责 |
| --- | --- |
| `filing_source.py` | 记录原件路径、指纹和披露元数据。 |
| `audit/filing.py` | 建立全文页码索引，从主表核对表名、合并范围、期间列、单位及原始金额。 |
| `audit/sec_filing.py` | 检索英文 10-K 全文，从主表的 Inline XBRL 单元格核对金额、披露倍率、币种和报告期间。 |
| `audit/checks.py` | 检查 Reader 事实，复算同比和三表勾稽，对照草稿的数值主张。金额基于 `Decimal`。 |
| `audit/corrections.py` | 用匹配的原件单元格修正事实，重建期间汇总及校验结果。 |
| `audit/planner.py` | 通过 mini-SWE-agent v2.4.6 的 `DefaultAgent` 分别运行起草和复核。计划模型来自 vLLM，执行环境把 JSON 动作分发到项目提供的搜索、读页及核验函数。 |
| `audit/render.py` | 把 `fact_id`、草稿主张和原件证据连起来，生成分析报告和 Markdown 角标。 |
| `audit/workflow.py` | 接收导出后的 Reader 状态，运行审计并记录状态和输出路径。 |

子 Agent 的 skills 在 `src/finreader/audit/skills` 中。起草和复核各用一次独立的 Mini 会话。两个会话共用同一份原件索引。

| Skill | 用途 |
| --- | --- |
| `draft-financial-analysis` | 根据 `fact_id` 组织三表分析，提出可回查的同比和经营披露主张。 |
| `locate-filing-evidence` | 自主搜索原年报全文，打开候选页并选择有足够上下文的证据。 |
| `audit-reader-result` | 检查事实、期间、单位和勾稽结果，查阅有差异或待人工复核的科目。 |
| `audit-analysis-claims` | 核验金额、同比和经营解释。允许对有明确期次和单位的原年报收入叙述做文字与表格对照。 |

PDF 证据带页码，SEC HTML 证据链接到原文锚点。主表缺少可辨识的标题、单位、期间列或合并口径时，相关项目进入待复核。美股金额先按原件标注的倍率换算，再和 Reader 的基础单位金额比较。美股的经营文字按英文原文检索并逐条复核。

## 计划模型配置

编辑项目根目录的 `vllm_config.yaml`。如需从别处加载配置，在运行 `finreader` 的终端设置 `FINREADER_VLLM_CONFIG`。

| 字段 | 说明 |
| --- | --- |
| `base_url` | vLLM 的 OpenAI 兼容 API 根地址，默认 `http://127.0.0.1:8000/v1`。 |
| `model` | vLLM 的 `/v1/models` 返回的模型 `id`。设了 `--served-model-name` 时填写该服务名，默认示例为 `financial-audit`。 |
| `api_key_env` | 存放 API 密钥的环境变量名，默认 `VLLM_API_KEY`。服务不需要认证时可设为 `null`。 |
| `temperature`、`max_tokens` | 每次计划请求的采样温度和输出 token 上限。`max_tokens` 为正整数，可用输出长度由 vLLM 服务及本次输入长度决定。 |
| `top_k`、`top_p` | 可选采样参数。`top_k` 接受 -1、0 或正整数，`top_p` 大于 0 且不超过 1。也接受 `topk`、`topp` 写法。两种写法同时出现时采用标准字段。 |
| `connect_timeout`、`read_timeout` | 单次请求的连接和响应读取超时，单位是秒。 |
| `draft_steps`、`audit_steps`、`phase_timeout` | 起草和复核各自的模型调用次数上限，以及单阶段时间预算。 |

计划模型使用有 chat template 的文本模型。HTTP 适配器调用 `/v1/chat/completions` 并读取一个 JSON 动作对象。模型负责选择证据和审计动作，程序执行复算并生成角标。 [vLLM 兼容接口](https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/) · [mini-SWE-agent 执行扩展](https://mini-swe-agent.com/latest/advanced/cookbook/#customizing-execution)

使用 top-k 或 top-p 采样时，将 `temperature` 设为大于 0 的值。 [vLLM 采样参数](https://docs.vllm.ai/en/stable/api/vllm/sampling_params/)

## 输出和状态

- `ReaderResult` 保持 `reader.v1.0` 结构并输出核实后的三表事实。程序根据原件主表修正金额、原始数值、值状态、单位、币种、倍率和可确认的期间字段，并更新修正事实的来源定位。
- 分析报告的 `ReaderResult JSON 修正记录` 展示字段原值、修正值和原件角标。证据不足的差异留在复核清单中。三表勾稽使用回写后的 JSON 数值，披露精度用于计算容差。
- `completed` 表示起草和审计流程完成。报告可以含差异和待人工复核项。
- `partial` 表示分析或文字取证受限，例如 vLLM 服务不可用。确定性的原件复核和回写仍可完成，报告写明原因。
- `skipped` 表示 Reader 未产出可用结果或本次无可配对的年报原件。
- `failed` 表示原件或审计步骤失败，例如指纹不匹配。终端显示原因和已经导出的 Reader 文件。

一次流程对应一次获取的原始披露版本。A 股 PDF 和课堂包美股 10-K 的命令见 [完整 Agent 使用说明](README-agent.md)。
