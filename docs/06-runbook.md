# 06 · macOS 运行教程

环境：macOS 13+（Apple Silicon 或 Intel）、Python 3.11+（示例用 3.12）、`uv` 或 `venv`。
以下命令均可直接复制执行。

## 6.1 安装 uv（推荐）

```bash
brew install uv            # 或 curl -LsSf https://astral.sh/uv/install.sh | sh
uv --version               # 0.11.x
```

不用 uv 也可以（6.2 备选）。

## 6.2 创建虚拟环境并安装

```bash
cd ~/Documents/ChatGPT/fin-agent

uv venv --python 3.12 .venv
source .venv/bin/activate

# 运行时 + 开发依赖（含 pytest / jsonschema / 合成测试 PDF 用的 PyMuPDF）
uv pip install -e ".[dev]"

# 可选：SQLite 检查点（断点续跑）
uv pip install -e ".[dev,sqlite]"

finreader --version         # 0.1.0
```

<details>
<summary>备选：纯 venv（不装 uv）</summary>

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e ".[dev]"
```
</details>

## 6.3 配置 DeepSeek

```bash
cp .env.example .env
$EDITOR .env      # 填入 DEEPSEEK_API_KEY
```

最小配置：

```dotenv
DEEPSEEK_API_KEY=sk-xxxxxxxx
DEEPSEEK_MODEL=deepseek-chat
FINREADER_USE_LLM=auto
```

说明：

- `auto`：有 key 就用，没 key 就纯确定性运行（映射失败进 review 队列，不会编造）。
- `off`：强制不使用 LLM，用于复现与评测。
- `on`：要求必须可用（key 缺失时相关步骤直接跳过并记录，不会崩溃）。

验证联通（可选）：

```bash
python - <<'PY'
from finreader.config import Settings
from finreader.llm.client import DeepSeekLLMClient
from finreader.llm.prompts import MappingAnswer
s = Settings()
print("llm enabled:", s.llm_enabled(), "model:", s.llm_model)
if s.llm_enabled():
    c = DeepSeekLLMClient(s)
    ans, usage = c.complete_json("Reply with JSON.", '{"canonical_name": null, "confidence": 0, "reason": "ping"}', MappingAnswer)
    print(ans, usage.calls, usage.prompt_tokens, usage.completion_tokens)
PY
```

## 6.4 跑示例

一条命令跑完（推荐第一次用）：

```bash
./scripts/demo.sh
```

它等价于下面的手工步骤：

```bash
mkdir -p out

# PDF（4 页合成 10-K：三表、两个期间）
finreader run data/samples/acme_10k_2025.pdf --out out/acme_pdf.json

# XBRL 实例
finreader run data/samples/acme_2025.xbrl --out out/acme_xbrl.json

# 查看摘要 / 校验契约
finreader inspect out/acme_pdf.json
finreader validate out/acme_pdf.json
```

预期（PDF）：`status=success`，三表 34 / 28 / 30 条 fact，共 92 条，全部有页码与原文证据。

## 6.4.1 终端会话（交互式）

一次性命令之外，还有一个会话模式：

```bash
finreader chat                                  # 空会话
finreader chat data/samples/acme_10k_2025.pdf   # 打开即加载
```

```
finreader> open data/samples/acme_10k_2025.pdf
acme_10k_2025.pdf · success · 92 facts · 0 unmapped · 0 errors · 0.06s · llm calls 0
finreader> statements
finreader> show cf 2025
finreader> fact total_assets
finreader> search deferred
finreader> issues
finreader> review
finreader> resolve R0002 deferred_revenue     # 人工改映射（写回内存结果）
finreader> export out/mine.json
finreader> quit
```

| 命令 | 说明 |
|---|---|
| `open <file>` | 读取并摘要 |
| `statements` / `show <bs\|is\|cf> [period]` | 三表与单表明细 |
| `fact <fact_id\|名称>` | 单条事实 + 证据面板 |
| `search <text>` | 按科目名搜索 |
| `issues [error\|warning\|info]` | 问题列表 |
| `review` / `resolve` / `skip` | 人工复核队列 |
| `do <请求>` | 自然语言 → 一条白名单内的只读命令（如“看看现金流” → `show cf`）；需要 key |
| `ask <问题>` | 需要 DEEPSEEK_API_KEY；模型只**挑选** fact，数值由本地打印 |
| `export [path]` | 落盘当前结果 |
| `help` / `quit` | — |

**自由对话**：不是命令的输入会直接交给对话 agent（需要 key），它带着上面这些工具和上下文回答：

```
finreader> 这份报告是哪家公司？
finreader> 现金流里经营现金流是多少？
finreader> 那去年呢？
finreader> 为什么 deferred revenue 没有映射？
finreader> 把 R0002 改成 deferred_revenue
assistant: 这会把 F-007 的科目改为 deferred_revenue 并标记 R0002 已复核，确认吗？
finreader> 确认
```

**让 agent 自己取数**：不用先 `open`，直接在对话里说公司代码即可（需要 key）：

```
finreader> 帮我读一下 KO 的 10-K
assistant: 已加载 KO（FY2025），三表 18/12/8 条事实，0 个问题。
finreader> 经营现金流多少？
```

agent 会调用 `read_sec_filing(symbol)` 工具：走 FinReporting 抽取 → 进图校验 → 载入当前会话，后续问题都基于这份结果。

边界：数字只来自工具返回（模型不计算、不记忆）；写操作（改映射、导出）必须先得到你的确认；无 key 时自由对话会明确提示，命令仍然可用。

`do` 的安全边界：只允许 `statements / show / fact / search / issues / review / status / export` 这 8 条**只读**命令。模型返回其它命令（`open`、`resolve`、`quit`）一律拒绝，且执行前会把解析出的命令原样打印出来。

## 6.5 确定性优先与 LLM 开关对比

```bash
FINREADER_USE_LLM=off finreader run data/samples/acme_10k_2025.pdf --out out/no_llm.json
finreader eval --dataset data/eval --out out/eval_report.json
```

两次运行结果应完全一致（LLM 关闭时）；`llm_usage.calls == 0`。

## 6.6 人工复核（真 interrupt）

只有**存在待复核项**时才会暂停。用一张没有报表的页面演示：

```bash
python - <<'PY'
import pymupdf
d = pymupdf.open(); p = d.new_page(width=612, height=792)
p.insert_text((72, 72), "This page has no financial statements.", fontsize=10)
d.save("out/no_statements.pdf"); d.close()
PY

finreader run out/no_statements.pdf --out out/no_statements.json \
  --review interactive --checkpointer memory
```

你会看到 3 个待复核项（缺失三表），按提示输入或 `s` 跳过；输入 `r` 保持 open。
恢复运行也可以代码方式：

```python
from langgraph.types import Command
graph.invoke(Command(resume={"items": {"R0001": {"status": "skipped"}}}), config)
```

## 6.7 断点续跑（SQLite）

```bash
uv pip install -e ".[dev,sqlite]"

finreader run data/samples/acme_10k_2025.pdf \
  --out out/acme_pdf.json \
  --checkpointer sqlite \
  --sqlite-path out/checkpoints.sqlite \
  --thread-id acme-2025
```

同一 `thread-id` 再次运行时 LangGraph 会从检查点恢复（在交互暂停后尤其有用）。

## 6.8 评测与测试

```bash
pytest -q
pytest --cov=finreader -q          # 可选

finreader eval --dataset data/eval --out out/eval_report.json
python -c "import json;print(json.load(open('out/eval_report.json'))['summary'])"
```

## 6.9 换成真实 10-K

```bash
# 例如从 EDGAR 下载的 PDF（记得带 User-Agent；本项目不内置下载器）
finreader run ~/Downloads/aapl-20250927.pdf --out out/aapl.json --max-pages 40
finreader inspect out/aapl.json
```

首次跑真实文件时建议：

1. 先 `--max-pages 40` 快速确认报表定位；
2. 看 `issues` 里的 `STATEMENT_NOT_FOUND` / `LOW_COVERAGE` / `ROW_INCOMPLETE`；
3. 把真实结果与原文逐条比对，再决定是否扩展 `data/canonical/canonical_taxonomy.yaml` 与 `data/mapping/label_rules.yaml`。

## 6.10 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `finreader: command not found` | 没激活 venv，或没执行 `pip install -e .` |
| `SCANNED_PDF_NO_OCR` | 扫描件。装 OCR：`brew install tesseract poppler && pip install pytesseract pdf2image`，再 `FINREADER_OCR_PROVIDER=tesseract`（当前只检测与报错，全链路 OCR 未接线） |
| `PDF_ENCRYPTED` | 先解密；MVP 不处理加密 |
| 币种为 `null` | 表头没有货币符号 → `CURRENCY_UNKNOWN` warning，不默认 USD |
| 大量 `UNMAPPED_FACTS` | 科目措辞超出同义词表；扩充 `data/canonical/canonical_taxonomy.yaml` 的 `synonyms`，或开 LLM |
| LLM 调用报 401/超时 | 检查 `.env` 的 key / base_url；`FINREADER_LLM_TIMEOUT_S` 调大 |
| `ModuleNotFoundError: langgraph.checkpoint.sqlite` | `pip install -e ".[sqlite]"` |
| 想完全离线复现 | `FINREADER_USE_LLM=off`；管线全程无需网络 |
