# 10 份课堂用年报和读取命令

包内含 7 份 A 股中文 PDF 和 3 份美国 SEC 10-K 英文 HTML。美股公司含 NVIDIA、Alphabet（Google 母公司）和苹果，HTML 可在浏览器打开，每份 10-K 均附同一申报版本的官方 XBRL。三表均用交付版 finreader 逐份试读。

## 报告清单

三表条数依次为资产负债表、利润表、现金流量表。美国公司的财年截止日见 SEC 申报。

| 代码 | 公司 | 报告期末 | 原件文件 | 三表条数 | 披露来源 |
| --- | --- | --- | --- | --- | --- |
| `300750` | 宁德时代 | 2025-12-31 | `300750-CATL-2025.pdf` | 22 / 14 / 8 | [官方全文](https://static.cninfo.com.cn/finalpage/2026-03-10/1225002214.PDF) |
| `600690` | 海尔智家 | 2025-12-31 | `600690-HAIER-SMART-HOME-2025.pdf` | 23 / 13 / 8 | [官方全文](https://static.cninfo.com.cn/finalpage/2026-03-27/1225038336.PDF) |
| `600887` | 伊利股份 | 2025-12-31 | `600887-YILI-2025.pdf` | 23 / 14 / 8 | [官方全文](https://static.cninfo.com.cn/finalpage/2026-04-30/1225259562.PDF) |
| `600104` | 上汽集团 | 2025-12-31 | `600104-SAIC-2025.pdf` | 23 / 12 / 8 | [官方全文](https://static.cninfo.com.cn/finalpage/2026-04-02/1225071780.PDF) |
| `600660` | 福耀玻璃 | 2025-12-31 | `600660-FUYAO-GLASS-2025.pdf` | 22 / 13 / 8 | [官方全文](https://static.cninfo.com.cn/finalpage/2026-03-18/1225014577.PDF) |
| `600900` | 长江电力 | 2025-12-31 | `600900-CHINA-YANGTZE-POWER-2025.pdf` | 21 / 13 / 8 | [官方全文](https://static.cninfo.com.cn/finalpage/2026-04-30/1225262036.PDF) |
| `002714` | 牧原股份 | 2025-12-31 | `002714-MUYUAN-2025.pdf` | 20 / 14 / 8 | [官方全文](https://static.cninfo.com.cn/finalpage/2026-03-28/1225042507.PDF) |
| `NVDA` | NVIDIA 英伟达 | 2026-01-25 | `NVDA-NVIDIA-FY2026-10-K.html` | 21 / 13 / 7 | [SEC 申报](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/0001045810-26-000021-index.htm) |
| `GOOGL` | Alphabet（Google 母公司） | 2025-12-31 | `GOOGL-ALPHABET-FY2025-10-K.html` | 19 / 12 / 8 | [SEC 申报](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/0001652044-26-000018-index.htm) |
| `AAPL` | Apple 苹果 | 2026-09-26 | `AAPL-APPLE-FY2026-10-K.html` | 23 / 13 / 7 | [SEC 申报](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/0000320193-26-000026-index.htm) |

## 一次运行全部报告

在已应用美股审计补丁的 fintech-agent 项目目录执行。把 `PACK` 改成年报包解压后的完整路径。美股读取需要 `lxml`，在同一个 Python 环境中安装即可。

```bash
source .venv/bin/activate
python -m pip install 'lxml>=4.9.0'
PACK="/你的完整路径/annual-reports-10"
bash "$PACK/run_reports.sh"
```

脚本从本地 PDF 或 XBRL 读取这十个披露版本。美股用同一申报的 SEC 10-K HTML 做审计，A 股用中文 PDF。分析和文字取证使用项目配置的 vLLM。vLLM 暂未启动时，报告会记录已完成的数值复核。

## 逐份运行

先在已激活环境的项目目录设置路径，再执行需要的公司命令。以下写法与批量脚本使用相同的输出目录结构。

```bash
PACK="/你的完整路径/annual-reports-10"
mkdir -p classroom-results/results
cd classroom-results

# 宁德时代
finreader cn 300750 --pdf "$PACK/reports/300750-CATL-2025.pdf" --out results/300750.json
# 海尔智家
finreader cn 600690 --pdf "$PACK/reports/600690-HAIER-SMART-HOME-2025.pdf" --out results/600690.json
# 伊利股份
finreader cn 600887 --pdf "$PACK/reports/600887-YILI-2025.pdf" --out results/600887.json
# 上汽集团
finreader cn 600104 --pdf "$PACK/reports/600104-SAIC-2025.pdf" --out results/600104.json
# 福耀玻璃
finreader cn 600660 --pdf "$PACK/reports/600660-FUYAO-GLASS-2025.pdf" --out results/600660.json
# 长江电力
finreader cn 600900 --pdf "$PACK/reports/600900-CHINA-YANGTZE-POWER-2025.pdf" --out results/600900.json
# 牧原股份
finreader cn 002714 --pdf "$PACK/reports/002714-MUYUAN-2025.pdf" --out results/002714.json

# NVIDIA 英伟达
python "$PACK/read_us_report.py" NVDA --out results/NVDA.json
# Alphabet（Google 母公司）
python "$PACK/read_us_report.py" GOOGL --out results/GOOGL.json
# Apple 苹果
python "$PACK/read_us_report.py" AAPL --out results/AAPL.json
```

## 美股联网入口

这些命令从 SEC 读取各公司最近披露的 10-K，导出三表 JSON。运行固定版本的 10-K 审计用上面的 `read_us_report.py`。

```bash
finreader edgar NVDA --cik 0001045810 --out results/NVDA.json
finreader edgar GOOGL --cik 0001652044 --out results/GOOGL.json
finreader edgar AAPL --cik 0000320193 --out results/AAPL.json
```

## 结果和课堂分享

- 十家公司均生成 `classroom-results/results/<代码>.json`，内容是原始三表 `ReaderResult`。
- 十家公司均生成 `classroom-results/results/<代码>.analysis.md`，含分析、复核和原件角标。A 股角标定位到 PDF 页，美股角标定位到 SEC 10-K HTML 的证据锚点。
- 分享分析结果时，把整个 `classroom-results/` 文件夹一起传给组员。其中原件快照位于 `out/finreporting/`，保持目录层级即可沿角标打开原件。

本地验证了 3 份美股的 JSON、审计报告和原文锚点，也检查了报告链接指向对应申报的 HTML 快照。
