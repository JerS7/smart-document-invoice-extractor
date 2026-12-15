"""CSV and Excel (.xlsx) export generators for extracted documents."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.models import DocumentRecord


def export_documents_to_csv(records: Sequence[DocumentRecord]) -> bytes:
    """Serialize document records into a UTF-8 (with BOM) CSV byte stream."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)

    writer.writerow(
        [
            "ID",
            "Filename",
            "File Type",
            "Document Type",
            "Vendor / Sender",
            "Document Date",
            "Currency",
            "Total Amount",
            "Line Items Count",
            "Line Items Breakdown",
            "Summary",
            "Extraction Mode",
            "AI Model",
            "Created At (UTC)",
        ]
    )

    for rec in records:
        items = rec.line_items or []
        items_text = "; ".join(
            f"{item.get('description', 'Item')} (x{item.get('qty', 1)} @ {item.get('unit_price', 0)})"
            for item in items
        )
        created_iso = rec.created_at.isoformat() if rec.created_at else ""
        writer.writerow(
            [
                rec.id,
                rec.filename,
                rec.file_type.upper(),
                rec.document_type,
                rec.vendor_or_sender,
                rec.document_date or "",
                rec.currency,
                f"{rec.total_amount:.2f}",
                len(items),
                items_text,
                rec.summary,
                rec.extraction_mode,
                rec.ai_model or "",
                created_iso,
            ]
        )

    # utf-8-sig ensures Excel opens UTF-8 characters properly
    return buffer.getvalue().encode("utf-8-sig")


def export_documents_to_xlsx(records: Sequence[DocumentRecord]) -> bytes:
    """Build a styled two-sheet Excel (.xlsx) workbook (Documents Overview + Line Items)."""
    wb = Workbook()

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    thin_side = Side(border_style="thin", color="E2E8F0")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # --- Sheet 1: Documents Overview ---
    ws_docs = wb.active
    ws_docs.title = "Documents Overview"

    doc_headers = [
        "ID",
        "Filename",
        "Document Type",
        "Vendor / Sender",
        "Document Date",
        "Currency",
        "Total Amount",
        "Items Count",
        "Summary",
        "Extraction Mode",
        "AI Model",
        "Created At (UTC)",
    ]
    ws_docs.append(doc_headers)

    for col_idx in range(1, len(doc_headers) + 1):
        cell = ws_docs.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for rec in records:
        items = rec.line_items or []
        created_str = (
            rec.created_at.strftime("%Y-%m-%d %H:%M:%S") if rec.created_at else ""
        )
        ws_docs.append(
            [
                rec.id,
                rec.filename,
                rec.document_type,
                rec.vendor_or_sender,
                rec.document_date or "-",
                rec.currency,
                float(rec.total_amount or 0.0),
                len(items),
                rec.summary,
                rec.extraction_mode,
                rec.ai_model or "-",
                created_str,
            ]
        )

    for row in ws_docs.iter_rows(min_row=2, max_row=ws_docs.max_row):
        for cell in row:
            cell.border = cell_border
            cell.alignment = Alignment(vertical="top", wrap_text=(cell.column == 9))
        # Format Total Amount column (col 7)
        row[6].number_format = "#,##0.00"

    ws_docs.freeze_panes = "A2"
    _auto_fit_columns(ws_docs, max_width=55)

    # --- Sheet 2: Line Items ---
    ws_items = wb.create_sheet(title="Line Items")
    item_headers = [
        "Document ID",
        "Filename",
        "Document Type",
        "Vendor / Sender",
        "Document Date",
        "Item #",
        "Description",
        "Qty",
        "Unit Price",
        "Line Total",
        "Currency",
    ]
    ws_items.append(item_headers)

    for col_idx in range(1, len(item_headers) + 1):
        cell = ws_items.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for rec in records:
        for idx, item in enumerate(rec.line_items or [], start=1):
            qty = float(item.get("qty", 1.0))
            unit_price = float(item.get("unit_price", 0.0))
            line_total = float(item.get("line_total", round(qty * unit_price, 2)))
            ws_items.append(
                [
                    rec.id,
                    rec.filename,
                    rec.document_type,
                    rec.vendor_or_sender,
                    rec.document_date or "-",
                    idx,
                    str(item.get("description", "")),
                    qty,
                    unit_price,
                    line_total,
                    rec.currency,
                ]
            )

    for row in ws_items.iter_rows(min_row=2, max_row=ws_items.max_row):
        for cell in row:
            cell.border = cell_border
        row[7].number_format = "#,##0.##"
        row[8].number_format = "#,##0.00"
        row[9].number_format = "#,##0.00"

    ws_items.freeze_panes = "A2"
    _auto_fit_columns(ws_items, max_width=50)

    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def _auto_fit_columns(worksheet, max_width: int = 50) -> None:
    for col_cells in worksheet.columns:
        col_letter = get_column_letter(col_cells[0].column)
        longest = max(
            len(str(cell.value or "")) for cell in col_cells
        )
        worksheet.column_dimensions[col_letter].width = min(max(longest + 4, 12), max_width)
