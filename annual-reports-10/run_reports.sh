#!/usr/bin/env bash
set -u

pack_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 1
if ! command -v finreader >/dev/null 2>&1; then
  printf "%s\n" "请先激活已安装 finreader 的 Python 环境。" >&2
  exit 1
fi
mkdir -p classroom-results/results || exit 1
cd classroom-results || exit 1
status=0

# finreader cn 300750 --pdf "$pack_dir/reports/300750-CATL-2025.pdf" --out results/300750.json || status=1
# finreader cn 600690 --pdf "$pack_dir/reports/600690-HAIER-SMART-HOME-2025.pdf" --out results/600690.json || status=1
# finreader cn 600887 --pdf "$pack_dir/reports/600887-YILI-2025.pdf" --out results/600887.json || status=1
# finreader cn 600104 --pdf "$pack_dir/reports/600104-SAIC-2025.pdf" --out results/600104.json || status=1
# finreader cn 600660 --pdf "$pack_dir/reports/600660-FUYAO-GLASS-2025.pdf" --out results/600660.json || status=1
# finreader cn 600900 --pdf "$pack_dir/reports/600900-CHINA-YANGTZE-POWER-2025.pdf" --out results/600900.json || status=1
# finreader cn 002714 --pdf "$pack_dir/reports/002714-MUYUAN-2025.pdf" --out results/002714.json || status=1

# python "$pack_dir/read_us_report.py" NVDA --out results/NVDA.json || status=1
# python "$pack_dir/read_us_report.py" GOOGL --out results/GOOGL.json || status=1
python "$pack_dir/read_us_report.py" AAPL --out results/AAPL.json || status=1

printf "\n结果目录 %s/results\n" "$PWD"
exit "$status"
