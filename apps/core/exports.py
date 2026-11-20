"""
Every file the app writes for download (CSV, Excel) goes through this module.

Spreadsheet programs treat a cell that starts with = + - or @ as a formula, so a
value like "=HYPERLINK(...)" typed into a form could run when someone opens the
download ("CSV/formula injection"). safe_cell() prefixes such text with an
apostrophe so it is shown as plain text.
"""

import csv
import io

from openpyxl import Workbook
from openpyxl.styles import Font

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def safe_cell(value):
    """Return a value that is safe to put in a CSV or Excel cell."""
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def to_csv(headers, rows):
    """Build CSV text (UTF-8 with BOM so Excel shows Indian scripts correctly)."""
    buffer = io.StringIO()
    buffer.write("﻿")
    writer = csv.writer(buffer)
    writer.writerow([safe_cell(h) for h in headers])
    for row in rows:
        writer.writerow([safe_cell(v) for v in row])
    return buffer.getvalue()


def to_xlsx(headers, rows, sheet_title="Sheet1"):
    """Build an .xlsx file and return its bytes. Every cell is written as a value, never a formula."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    ws.append([safe_cell(h) for h in headers])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([safe_cell(v) for v in row])
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":  # belt and braces: never store a formula
                cell.data_type = "s"
    for column in ws.columns:
        width = max(len(str(c.value or "")) for c in column[:200])
        ws.column_dimensions[column[0].column_letter].width = min(max(width + 2, 10), 60)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
