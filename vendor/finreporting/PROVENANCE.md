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

## What we changed

Nothing yet. All modifications live in `src/finreader/adapters/finreporting.py`
and are additive; upstream files are kept byte-identical so a future `git diff`
against upstream stays meaningful.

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
