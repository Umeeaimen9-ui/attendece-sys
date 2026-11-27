"""Excel (.xlsx) export utilities for teacher attendance reports."""

from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADERS = [
    "Roll No / Username",
    "Student Name",
    "Subject Code",
    "Subject Name",
    "Date",
    "Time",
    "Status",
    "Marked By",
]

CENTER_COLS = {1, 3, 5, 6, 7, 8}
CENTER_ALIGN = Alignment(horizontal="center", vertical="center")
LEFT_ALIGN = Alignment(horizontal="left", vertical="center")

STATUS_STYLES = {
    "present": (
        Font(bold=True, color="0F5132"),
        PatternFill("solid", fgColor="D1E7DD"),
    ),
    "absent": (
        Font(bold=True, color="842029"),
        PatternFill("solid", fgColor="F8D7DA"),
    ),
    "not marked": (
        Font(italic=True, color="495057"),
        PatternFill("solid", fgColor="E9ECEF"),
    ),
}


def _style_banner(ws, subject_info, start_date, end_date):
    """Write the report title and date range banner."""
    ws.merge_cells("A1:H1")
    code = subject_info["code"]
    name = subject_info["name"]
    ws["A1"] = f"Attendance Report - {code}: {name}"
    ws["A1"].font = Font(bold=True, size=14, color="1F2937")
    ws["A1"].alignment = LEFT_ALIGN
    ws.row_dimensions[1].height = 24

    ws.merge_cells("A2:H2")
    if start_date == end_date:
        date_label = start_date
    else:
        date_label = f"{start_date} to {end_date}"
    ws["A2"] = f"Date Range: {date_label}"
    ws["A2"].font = Font(italic=True, size=10, color="4B5563")
    ws.row_dimensions[2].height = 18


def _write_headers(ws, headers, border, header_row=4):
    """Write styled column headers on the specified row."""
    fill = PatternFill("solid", fgColor="0D6EFD")
    font = Font(bold=True, color="FFFFFF", size=11)
    ws.row_dimensions[header_row].height = 22

    for col_idx, heading in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=heading)
        cell.fill = fill
        cell.font = font
        cell.alignment = CENTER_ALIGN
        cell.border = border


def _write_data_rows(ws, rows, subject_info, start_date, border):
    """Populate attendance rows and apply status styles."""
    for idx, rec in enumerate(rows, start=5):
        raw_status = (rec["status"] or "not marked").lower()
        values = [
            rec["username"],
            rec["full_name"],
            subject_info["code"],
            subject_info["name"],
            rec["attendance_date"] or start_date,
            rec["attendance_time"] or "-",
            raw_status.title(),
            (rec["marked_by"] or "-").title(),
        ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=idx, column=col_idx, value=val)
            cell.border = border
            if col_idx in CENTER_COLS:
                cell.alignment = CENTER_ALIGN
            else:
                cell.alignment = LEFT_ALIGN
            if col_idx == 7 and raw_status in STATUS_STYLES:
                cell.font, cell.fill = STATUS_STYLES[raw_status]


def _auto_fit_columns(ws, headers, start_row=4):
    """Auto-adjust column widths based on cell content."""
    for col_idx, heading in enumerate(headers, start=1):
        max_len = len(heading)
        for row_idx in range(start_row + 1, ws.max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = max_len + 5


def build_attendance_workbook(rows, subject_info, start_date, end_date):
    """Build a formatted .xlsx report and return a BytesIO buffer."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Attendance Report"

    thin = Side(border_style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    _style_banner(ws, subject_info, start_date, end_date)
    _write_headers(ws, HEADERS, border, header_row=4)
    _write_data_rows(ws, rows, subject_info, start_date, border)
    _auto_fit_columns(ws, HEADERS, start_row=4)

    ws.freeze_panes = "A5"
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
