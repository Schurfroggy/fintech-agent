# 完整 Agent 使用说明

财报读取和审计使用同一份原年报。读表流程导出三表 JSON，随后自动运行审计子 Agent，回写有明确原件证据的错误字段，并生成带原件角标的分析报告。

## 安装

在解压后的项目根目录执行，Python 需要 3.11 或更新版本。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[cn,audit]'
```

## 连接 vLLM

在模型机器上启动一个支持聊天的文本生成模型。以下命令中的模型路径替换为你的模型。

```bash
vllm serve /path/to/model --served-model-name financial-audit --port 8000
```

我用了 qwen3.8-27b 跑的。

在项目根目录编辑 `vllm_config.yaml`。`base_url` 填写 finreader 运行机器可访问的地址，`model` 填写 vLLM 对外提供的名称。服务启用了 API key 时，在 finreader 的终端设置配置中指定的密钥环境变量。 [vLLM 启动和兼容接口](https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/)

## 读取并自动审计

用已有的原年报 PDF 复现同一披露版本。

```bash
finreader cn 300750 --pdf /path/to/annual-report.pdf --out out/catl.json
```

也可让现有 Reader 选取并下载巨潮资讯的年报。

```bash
finreader cn 300750 --out out/catl.json
```

我在 annual-reports-10 里面准备了 10 份知名公司的官方年报，可以这样运行：
```bash
python -m pip install 'lxml>=4.9.0'
bash annual-reports-10/run_reports.sh
```

运行成功后有两个主要文件。

- `out/catl.json` 是经过审计回写的 `ReaderResult`，包含资产负债表、利润表和现金流量表。修正事实后会重建有关的报表与报告期间汇总。
- `out/catl.analysis.md` 包含分析、三表勾稽和复核清单。`ReaderResult JSON 修正记录` 逐字段列出原值、修正值和原件角标。

若省略 `--out`，有可用原件的审计流程会把两份文件放在 `out/audit/<run_id>/`，文件名是 `ReaderResult.json` 和 `analysis.md`。原件快照保存在 `out/finreporting/<run_id>/original/`。用支持脚注的 Markdown 阅读器打开报告，角标可定位到该 PDF 的证据页。移动报告时需让脚注引用的原件路径保持可用。

读取与审计的状态分别显示在终端，`JSON 已修正` 后面是回写的事实条数。vLLM 暂不可用时，原件可核实的数值和期间仍会回写，报告会记录文字取证的状态。

## 课堂包里的美股 10-K

更新版课堂包的 `read_us_report.py` 使用固定版本的 SEC XBRL 读取三表，并把同一申报的 10-K HTML 交给审计节点。把 `PACK` 设为课堂包解压后的绝对路径，在项目根目录执行。

~~~bash
mkdir -p classroom-results/results
cd classroom-results
for ticker in NVDA GOOGL AAPL; do
    python "$PACK/read_us_report.py" "$ticker" --out "results/$ticker.json"
done
~~~

每个报告的脚注可打开 `out/finreporting/<run_id>/original/` 下的 HTML 快照并定位到证据锚点。分享时保留 `classroom-results/` 的目录结构。联网的 `finreader edgar` 可单独导出最新 10-K 的 JSON。美股审计使用课堂包里固定版本的配对文件。

## 验证

```bash
python -m pip install -e '.[dev,cn,audit]'
python -m pytest
finreader validate out/catl.json
```

审计流程、skills 和配置字段说明见 [审计模块说明](README-audit.md)。
