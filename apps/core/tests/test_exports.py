import io

from django.test import SimpleTestCase
from openpyxl import load_workbook

from apps.core.exports import safe_cell, to_csv, to_xlsx


class SafeExportTests(SimpleTestCase):
    def test_formula_like_text_is_prefixed(self):
        for value in ["=1+1", "+91 90000", "-5", "@SUM(A1)", "\tx"]:
            self.assertEqual(safe_cell(value), "'" + value)

    def test_normal_values_are_unchanged(self):
        for value in ["Asha", "9000000000", 42, -5, 3.5]:
            self.assertEqual(safe_cell(value), value)
        self.assertEqual(safe_cell(None), "")

    def test_csv_and_xlsx_use_safe_cells(self):
        self.assertIn("'=cmd", to_csv(["h"], [["=cmd"]]))
        ws = load_workbook(io.BytesIO(to_xlsx(["h"], [["=cmd"]]))).active
        self.assertEqual((ws["A2"].value, ws["A2"].data_type), ("'=cmd", "s"))
