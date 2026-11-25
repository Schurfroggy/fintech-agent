"""Offline regression tests for the frozen FinAR crosswalk and source witnesses."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import freeze_r00


class ReferenceFreezeTests(unittest.TestCase):
    def test_reversed_year_columns(self):
        data = ("# 利润表\n| 项目 | 2022年12月31日 | 2023年12月31日 |\n"
                "|----|----|----|\n| 净利润 | 9.00 | 0.00 |")
        self.assertEqual(list(freeze_r00.parse_reference(data)), [("利润表", "净利润", "0.00", 4)])

    def test_field_must_be_exposed_by_both_pinned_cn_workbooks_and_adapter(self):
        _, shared, columns = freeze_r00.lookup_concepts()
        for field in ("operating_revenue", "net_income_attributable_to_parent"):
            self.assertIn(field, columns["R-P"]["income_statement"])
            self.assertNotIn(field, columns["R-U"]["income_statement"])
            self.assertNotIn(field, shared["利润表"])
        for arm in ("R-U", "R-P"):
            self.assertFalse(columns[arm]["balance_sheet"]["short_term_investments"]["exposed"])
        self.assertNotIn("short_term_investments", shared["资产负债表"])
        self.assertIn("total_equity", shared["资产负债表"])

    def test_eps_footnote_number_is_not_part_of_fy2023_value(self):
        printable = ("合并资产负债表\n2023年12月31日\n单位:元 币种:人民币\n"
                     "合并利润表\n2023年1—12月\n单位:元 币种:人民币\n"
                     "（一）基本每股收益(元/股) 十八、2 1.89 1.74\n"
                     "（二）稀释每股收益(元/股) 十八、2 1.89 1.74\n"
                     "母公司利润表\n（一）基本每股收益(元/股) 4.19 3.52\n"
                     "合并现金流量表\n2023年1—12月\n单位:元 币种:人民币")
        page = MagicMock()
        page.extract_text.return_value = printable
        with patch.object(freeze_r00.pdfplumber, "open") as open_pdf:
            open_pdf.return_value.__enter__.return_value.pages = [page]
            headers, eps = freeze_r00.excerpt_evidence(b"synthetic")
        self.assertEqual(set(headers), set(freeze_r00.SECTION))
        self.assertEqual([v["pdf_value"] for v in eps.values()], ["1.89", "1.89"])


if __name__ == "__main__":
    unittest.main()
