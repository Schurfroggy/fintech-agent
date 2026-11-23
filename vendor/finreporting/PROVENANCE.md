# Provenance

- Upstream: https://github.com/ZF-Utokyo/FinReporting
- Commit: `67b5b4609fab507d27fb736978f61e7cfca6d9c4` (2026-06-30)
- Vendored: 2026-11-23
- Paper: arXiv 2604.05966 (ACL 2026 System Demonstrations)

## Licence status — READ BEFORE DISTRIBUTING

The upstream repository has **no LICENSE file**, so by default it is
"all rights reserved". This copy is vendored for **internal research use inside
this project**. Do not redistribute this directory, publish it, or ship it in a
product until the authors grant a licence.

## What we changed (and why)

Three defects found by validating against real A-share filings (see docs/09):

1. **`extract_consolidated_statements.py`**
   - added `trim_parent_company_pages()`: a statement's page range now stops at the
     母公司资产负债表 / 母公司利润表 / 母公司现金流量表 that follows it. Previously the
     parent-company tables overwrote consolidated line items (300750 total assets came
     from the parent balance sheet).
   - added "Rule 2b": when table headers are lost (camelot returns bare `col_1/col_2`),
     choose the leftmost material numeric column, which is the CN convention
     (期末余额 first, 上年年末余额 second). Previously it picked the prior-year column.
   - added an `FR_DEBUG_COLS` debug hook (off by default).
2. **`CN/export_three_statements_excel_cn.py`**
   - `enrich_bs_map_from_pdf_text()` now stops at 母公司资产负债表 and only **fills
     missing** codes instead of overwriting good table values (it was replacing
     TOTASSET with the parent-company figure).
   - `extract_reported_unit_from_pdf()` falls back to scanning the document for
     "金额单位为人民币百万元"-style sentences (601318 was read as 元 and off by 1e6).

3. **`extract_consolidated_statements.py` / `CN/export_three_statements_excel_cn.py`
   (page evidence, 2026-11-23)**
   - Camelot's `Table.page` is attached to each extracted table and carried into
     every raw record (`page` column), so facts can point at the PDF page.
   - The CN income statement now also exports `operating_revenue` (营业收入) and
     `net_income_attributable_to_parent` (归母净利润), so the two revenue/profit
     definitions can be kept apart instead of silently mixed.

Effect (4 headline values x 4 filings, vs Eastmoney): total assets went from
33-36% wrong to exact on all three industrials, and 601318's unit scale is now
correct. After the definition split the score is 15/16 exact; the only remaining
gap is 600519's 归母净利润, which the CN schema did not match (PARENETP empty).

## Upstream entry points we rely on

| Path | Purpose |
|---|---|
| `US/export_three_statements_excel.py` | SEC XBRL -> 3-statement Excel (IS/BS/CF + candidate facts) |
| `US/extract_xbrl_cash_flow.py` | cash-flow only extraction |
| `eval/compute_accuracy.py` | coverage / accuracy from a manual check workbook |
| `schemas/CN_Schemas.xlsx` | Chinese canonical field schema (only shipped schema) |

## Not vendored

`imgs/`, `.git/`, notebooks/binaries. The evaluation company lists referenced by
`eval/README.md` (`eval/us_non_fin_20.csv` etc.) **are not present upstream**.
