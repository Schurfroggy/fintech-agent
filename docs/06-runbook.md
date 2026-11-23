# 06 · 运行教程（macOS）

```bash
cd /Users/justfunfun/Documents/ChatGPT/fin-agent

# 1. 环境
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -e ".[dev]"

# 2. 跑一份真实 10-K（需要能访问 sec.gov）
finreader edgar AAPL --out out/aapl.json
finreader validate out/aapl.json
finreader inspect out/aapl.json

# 2b. 其他市场（可选依赖）
uv pip install -e ".[cn]"     # 中文 PDF：pdfplumber + camelot
finreader cn 300750 --pdf ~/Downloads/300750_2024.pdf --out out/cn.json

uv pip install -e ".[jp]"     # 日本 EDINET：playwright
finreader jp 7203 --xbrl-zip ~/Downloads/edinet_7203.zip --out out/jp.json

# 2c. 批量
finreader edgar AAPL,KO,MSFT --out out/batch.json

# 3. 一条命令的演示
./scripts/demo.sh KO

# 4. 终端会话
finreader chat out/aapl.json      # 打开已有结果
finreader chat AAPL               # 直接抽一份
finreader> statements
finreader> show cf
finreader> fact net_cash_operating
finreader> 经营现金流是多少？      # 需 DEEPSEEK_API_KEY
finreader> read NVDA              # 换一份（默认美股）
finreader> read cn:300750 年报.pdf  # 中国市场，带本地 PDF
finreader> read jp:7203 edinet.zip  # 日本市场，带 EDINET 包

# 5. 测试
pytest -q

# 6. 对话层验收（需要 key）：检查工具调用与数字出处
python scripts/chat_smoke.py --live AAPL
```

## 配置

```bash
cp .env.example .env
# DEEPSEEK_API_KEY=sk-...   （仅对话/问答需要）
```

## 常见问题

| 现象 | 处理 |
|---|---|
| `FINREPORTING_FAILED` | 检查能否访问 sec.gov；SEC 要求 User-Agent（适配器已带） |
| 没有对话功能 | 未配置 `DEEPSEEK_API_KEY`，命令模式仍可用 |
| `KeyError: 'US_FIN_BS'` | 该公司没有 10-K 或报表 sheet 命名不同，先 `finreader inspect` 看输出 |
| 覆盖率低（如银行） | 概念表按工商企业设计；银行缺少流动/非流动分类属预期 |
