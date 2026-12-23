"""Excel automation engine built on OpenPyXL.

Principles:
- The original upload is never edited. Every change creates a new version file.
- Existing workbook formatting is preserved by loading and saving with OpenPyXL.
- Column mapping is explicit and editable. Nothing is changed without a mapping.
"""
import csv
import hashlib
import io
import re
import zipfile
from copy import copy
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import planning_engine as pe

ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_ROWS = 20000
MAX_COLUMNS = 16384  # Excel worksheet limit
PREVIEW_LIMIT = 200
MAX_XLSX_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
MAX_XLSX_ENTRIES = 5000

# canonical key -> (display label, group, aliases)
FIELDS: Dict[str, Dict[str, Any]] = {
    "order_number": {"label": "Order Number", "type": "text", "aliases": [
        "order number", "order no", "order nr", "order id", "order", "production order", "prod order",
        "prod order no", "prod no", "work order", "work order no", "wo no", "po number", "po no"]},
    "material_number": {"label": "Material Number", "type": "text", "aliases": [
        "material number", "material no", "material nr", "material", "material code", "item number", "item no", "part number", "part no", "sku"]},
    "description": {"label": "Description", "type": "text", "aliases": [
        "description", "material description", "material desc", "item description", "order description", "product description", "desc"]},
    "planned_quantity": {"label": "Planned Quantity", "type": "number", "aliases": [
        "planned quantity", "planned qty", "plan quantity", "plan qty", "planned", "target quantity", "target qty", "order quantity", "order qty"]},
    "actual_quantity": {"label": "Actual Quantity", "type": "number", "aliases": [
        "actual quantity", "actual qty", "produced quantity", "produced qty", "production quantity", "production qty", "confirmed quantity", "confirmed qty", "actual"]},
    "pending_quantity": {"label": "Pending Quantity", "type": "number", "aliases": [
        "pending quantity", "pending qty", "pending", "balance quantity", "balance qty", "balance", "remaining quantity", "remaining qty", "open quantity", "open qty"]},
    "unit_price": {"label": "Unit Price", "type": "number", "aliases": [
        "unit price", "price per unit", "price/unit", "rate per unit", "unit rate", "selling price", "sale price", "price", "rate"]},
    "revenue": {"label": "Revenue", "type": "number", "aliases": [
        "revenue", "sales revenue", "sales value", "sales amount", "total value", "production value", "value", "amount"]},
    "start_date": {"label": "Start Date", "type": "date", "aliases": [
        "start date", "start dt", "planned start date", "production start date", "basic start date", "begin date"]},
    "due_date": {"label": "Due Date", "type": "date", "aliases": [
        "due date", "due dt", "delivery date", "del date", "del dt", "required delivery date", "finish date", "end date", "completion date", "target date", "schedule date"]},
    "operation_number": {"label": "Operation Number", "type": "text", "aliases": [
        "operation number", "operation no", "op number", "op no", "operation", "op", "operation id", "oper no"]},
    "operation_description": {"label": "Operation Description", "type": "text", "aliases": [
        "operation description", "operation desc", "op description", "op desc", "operation text", "op text", "operation name", "work description"]},
    "operation_status": {"label": "Operation Status", "type": "text", "aliases": [
        "operation status", "op status", "ops status", "status", "operation state", "system status", "production status", "order status"]},
    "production_line": {"label": "Production Line", "type": "text", "aliases": [
        "production line", "line", "line name", "prod line", "production lane", "assembly line"]},
    "work_center": {"label": "Work Center", "type": "text", "aliases": [
        "work center", "work centre", "work ctr", "wc", "workcenter", "resource", "machine", "machine center"]},
    "remarks": {"label": "Remarks", "type": "text", "aliases": [
        "remarks", "remark", "notes", "note", "comments", "comment", "reason"]},
}
CANONICAL_LABELS = {k: v["label"] for k, v in FIELDS.items()}
DATE_FIELDS = {k for k, v in FIELDS.items() if v["type"] == "date"}
NUMBER_FIELDS = {k for k, v in FIELDS.items() if v["type"] == "number"}

NAVY = "0B1F3A"
TEAL = "0E7C66"
LIGHT = "F1F5F9"
AMBER_FILL = PatternFill("solid", fgColor="FEF3C7")
RED_FILL = PatternFill("solid", fgColor="FEE2E2")
GREEN_FILL = PatternFill("solid", fgColor="DCFCE7")
RED_FONT = Font(color="991B1B", bold=False)
HEADER_FILL = PatternFill("solid", fgColor=NAVY)
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
THIN = Side(style="thin", color="E2E8F0")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


class ExcelEngineError(Exception):
    pass


def _norm(text: Any) -> str:
    s = str(text or "").strip().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def validate_extension(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ExcelEngineError("Unsupported file type. Upload .xlsx, .xls or .csv.")
    return ext


def validate_upload(filename: str, size: int) -> str:
    ext = validate_extension(filename)
    if size <= 0:
        raise ExcelEngineError("The uploaded file is empty.")
    if size > MAX_UPLOAD_BYTES:
        raise ExcelEngineError("The uploaded file is larger than the 25 MB limit.")
    return ext


def auto_map_columns(headers: List[Any]) -> Dict[str, Optional[str]]:
    """Map workbook columns (1-based index as text) to canonical fields.

    Pass 1: exact alias match. Pass 2: alias contained in a longer header.
    Each canonical field is assigned to the first matching column only.
    """
    normalized = [_norm(h) for h in headers]
    mapping: Dict[str, Optional[str]] = {str(i + 1): None for i in range(len(headers))}
    used: set = set()
    alias_rows: List[Tuple[str, str]] = []
    for key, meta in FIELDS.items():
        for alias in meta["aliases"]:
            alias_rows.append((key, _norm(alias)))
    alias_rows.sort(key=lambda x: -len(x[1]))
    for col, header in enumerate(normalized):
        if not header:
            continue
        for key, alias in alias_rows:
            if key in used:
                continue
            if header == alias:
                mapping[str(col + 1)] = key
                used.add(key)
                break
    for col, header in enumerate(normalized):
        if mapping[str(col + 1)] is not None or not header:
            continue
        for key, alias in alias_rows:
            if key in used or len(alias) < 4:
                continue
            if alias in header:
                mapping[str(col + 1)] = key
                used.add(key)
                break
    return mapping


def normalize_mapping(mapping: Dict[str, Any], column_count: int) -> Dict[str, Optional[str]]:
    """Validate and clean a column mapping. A canonical field can map to only one column."""
    valid_keys = set(FIELDS.keys())
    result: Dict[str, Optional[str]] = {str(i + 1): None for i in range(column_count)}
    used: set = set()
    for raw_idx, raw_key in (mapping or {}).items():
        try:
            idx = int(raw_idx)
        except (TypeError, ValueError):
            continue
        key = raw_key if raw_key in valid_keys else None
        if idx < 1 or idx > column_count or key is None or key in used:
            continue
        result[str(idx)] = key
        used.add(key)
    return result


def columns_from_mapping(mapping: Dict[str, Optional[str]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for idx, key in (mapping or {}).items():
        if key and key not in out:
            out[key] = int(idx)
    return out


def _cell_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if value is None:
        return None
    if isinstance(value, (int, float, bool, str)):
        return value
    return str(value)


def coerce_value(field: Optional[str], value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    if field in DATE_FIELDS:
        parsed = pe.safe_date(value)
        return parsed if parsed else value
    if field in NUMBER_FIELDS:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        num = pe.safe_float(value)
        if str(value).strip() != "" and num == 0.0 and not re.fullmatch(r"[-+]?0*\.?0*", str(value).strip().replace(",", "")):
            raise ExcelEngineError(f"'{value}' is not a valid number for {field.replace('_', ' ')}.")
        return num
    if field == "operation_number":
        return str(value).strip()
    return str(value) if not isinstance(value, str) else value


# ----------------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------------

def _convert_xls_or_csv(src: Path, ext: str, dst: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    if ext == ".csv":
        raw = src.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(io.StringIO(text), dialect))
        if len(rows) > MAX_ROWS + 1:
            raise ExcelEngineError(f"File has more than {MAX_ROWS} data rows.")
        if any(len(row) > MAX_COLUMNS for row in rows):
            raise ExcelEngineError(f"File has more than {MAX_COLUMNS} columns, which Excel cannot open.")
        for r_idx, row in enumerate(rows, start=1):
            for c_idx, value in enumerate(row, start=1):
                _set_cell(ws.cell(row=r_idx, column=c_idx), _maybe_number_or_date(value))
    else:
        try:
            import pandas as pd  # xlrd engine for legacy .xls
            frames = pd.read_excel(src, sheet_name=None, header=None, engine="xlrd")
        except Exception as exc:  # pragma: no cover - depends on xlrd
            raise ExcelEngineError(f"Could not read the .xls file: {exc}") from exc
        first = True
        for sheet_name, frame in frames.items():
            target = ws if first else wb.create_sheet(title=str(sheet_name)[:31])
            if first:
                target.title = str(sheet_name)[:31] or "Sheet1"
                first = False
            if len(frame.index) > MAX_ROWS + 1:
                raise ExcelEngineError(f"Sheet '{sheet_name}' has more than {MAX_ROWS} rows.")
            if len(frame.columns) > MAX_COLUMNS:
                raise ExcelEngineError(f"Sheet '{sheet_name}' has more than {MAX_COLUMNS} columns, which Excel cannot open.")
            for r_idx, row in enumerate(frame.itertuples(index=False, name=None), start=1):
                for c_idx, value in enumerate(row, start=1):
                    if value is None or (isinstance(value, float) and pd.isna(value)):
                        continue
                    _set_cell(target.cell(row=r_idx, column=c_idx), _clean_pandas_value(value))
    _style_new_workbook(wb)
    wb.save(dst)


def _clean_pandas_value(value: Any) -> Any:
    try:
        import pandas as pd
        if pd.isna(value):
            return None
        if hasattr(value, "to_pydatetime"):
            return value.to_pydatetime()
    except Exception:
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _maybe_number_or_date(text: str) -> Any:
    s = (text or "").strip()
    if s == "":
        return None
    num = s.replace(",", "")
    if re.fullmatch(r"[-+]?\d+(\.\d+)?", num):
        try:
            f = float(num)
            return int(f) if f.is_integer() else f
        except ValueError:
            pass
    return s


def _style_new_workbook(wb: Workbook) -> None:
    for ws in wb.worksheets:
        for cell in ws[1]:
            if cell.value is not None:
                cell.fill = HEADER_FILL
                cell.font = HEADER_FONT
                cell.alignment = Alignment(vertical="center")
        ws.freeze_panes = "A2"


def _validate_xlsx_archive(src: Path) -> None:
    """Reject zip bombs and broken files before OpenPyXL loads the whole workbook into memory."""
    try:
        with zipfile.ZipFile(src) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise ExcelEngineError("The file is not a valid Excel workbook. It may be corrupt or password protected.") from exc
    if not infos or len(infos) > MAX_XLSX_ENTRIES:
        raise ExcelEngineError("The workbook has an unsupported internal structure.")
    total = sum(info.file_size for info in infos)
    if total > MAX_XLSX_UNCOMPRESSED_BYTES or any(info.file_size > 100 * 1024 * 1024 for info in infos):
        raise ExcelEngineError("The workbook is too large when unpacked and was not opened.")


def _set_cell(cell, value):
    """Write a value and keep any text that starts with '=' as plain text, not an Excel formula."""
    cell.value = value
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"
    return cell


def import_to_xlsx(src: Path, ext: str, dst: Path) -> None:
    """Create the version-1 xlsx working copy. The upload source file is untouched."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if ext == ".xlsx":
        _validate_xlsx_archive(src)
        # Validate and re-save as a clean copy so the original bytes stay intact.
        try:
            wb = load_workbook(src, data_only=False, keep_vba=False)
        except Exception as exc:
            raise ExcelEngineError("The file is not a valid Excel workbook. It may be corrupt or password protected.") from exc
        wb.save(dst)
        wb.close()
    else:
        _convert_xls_or_csv(src, ext, dst)


def read_headers(path: Path, sheet_name: Optional[str] = None, header_row: int = 1) -> Tuple[List[str], List[str], str]:
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        names = wb.sheetnames
        if not names:
            raise ExcelEngineError("The workbook has no worksheets.")
        sheet = sheet_name if sheet_name in names else names[0]
        ws = wb[sheet]
        header_row = max(int(header_row or 1), 1)
        headers: List[str] = []
        for row in ws.iter_rows(min_row=header_row, max_row=header_row, values_only=True):
            headers = [str(v).strip() if v is not None else "" for v in row]
            break
        while headers and headers[-1] == "":
            headers.pop()
        if not headers:
            raise ExcelEngineError("No column headers were found in the selected header row.")
        # Blank header in the middle gets a stable name.
        headers = [h if h else f"Column {i + 1}" for i, h in enumerate(headers)]
        return names, headers, sheet
    finally:
        wb.close()


def read_preview(path: Path, sheet_name: Optional[str] = None, header_row: int = 1,
                 mapping: Optional[Dict[str, Optional[str]]] = None, limit: int = PREVIEW_LIMIT) -> Dict[str, Any]:
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        names = wb.sheetnames
        sheet = sheet_name if sheet_name in names else names[0]
        ws = wb[sheet]
        header_row = max(int(header_row or 1), 1)
        raw_rows = ws.iter_rows(min_row=header_row, values_only=True)
        try:
            header_tuple = next(raw_rows)
        except StopIteration:
            raise ExcelEngineError("The selected sheet is empty.")
        headers = [str(v).strip() if v is not None else "" for v in header_tuple]
        while headers and headers[-1] == "":
            headers.pop()
        if not headers:
            raise ExcelEngineError("No column headers were found in the selected header row.")
        headers = [h if h else f"Column {i + 1}" for i, h in enumerate(headers)]
        if mapping is None:
            mapping = auto_map_columns(headers)
        mapping = normalize_mapping(mapping, len(headers))

        rows: List[Dict[str, Any]] = []
        total = 0
        for excel_row, values in enumerate(raw_rows, start=header_row + 1):
            cells_raw = list(values[:len(headers)]) + [None] * max(0, len(headers) - len(values))
            if all(v is None or (isinstance(v, str) and v.strip() == "") for v in cells_raw):
                continue
            total += 1
            cells = {str(i + 1): _cell_value(cells_raw[i]) for i in range(len(headers))}
            mapped: Dict[str, Any] = {}
            for col_idx, key in mapping.items():
                if key and key not in mapped:
                    mapped[key] = cells[str(int(col_idx))]
            if len(rows) < limit:
                rows.append({"row_number": excel_row, "cells": cells, "values": mapped})
            if total > MAX_ROWS:
                raise ExcelEngineError(f"Sheet '{sheet}' has more than {MAX_ROWS} data rows.")
        return {
            "sheet_names": names,
            "sheet_name": sheet,
            "header_row": header_row,
            "headers": headers,
            "columns": [{"index": i + 1, "letter": get_column_letter(i + 1), "header": h} for i, h in enumerate(headers)],
            "mapping": mapping,
            "rows": rows,
            "row_count": total,
            "truncated": total > len(rows),
        }
    finally:
        wb.close()


def workbook_rows(path: Path, sheet_name: Optional[str], header_row: int = 1,
                  mapping: Optional[Dict[str, Optional[str]]] = None) -> Dict[str, Any]:
    """Read all rows of the active sheet for calculations."""
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        names = wb.sheetnames
        sheet = sheet_name if sheet_name in names else names[0]
        ws = wb[sheet]
        it = ws.iter_rows(min_row=max(header_row, 1), values_only=True)
        try:
            header_tuple = next(it)
        except StopIteration:
            return {"headers": [], "rows": [], "sheet_name": sheet, "sheet_names": names}
        headers = [str(v).strip() if v is not None else "" for v in header_tuple]
        while headers and headers[-1] == "":
            headers.pop()
        headers = [h if h else f"Column {i + 1}" for i, h in enumerate(headers)]
        if mapping is None:
            mapping = auto_map_columns(headers)
        mapping = normalize_mapping(mapping, len(headers))
        cols = columns_from_mapping(mapping)
        rows = []
        for excel_row, values in enumerate(it, start=max(header_row, 1) + 1):
            cells_raw = list(values[:len(headers)]) + [None] * max(0, len(headers) - len(values))
            if all(v is None or (isinstance(v, str) and v.strip() == "") for v in cells_raw):
                continue
            item = {"row_number": excel_row}
            for key, idx in cols.items():
                item[key] = _cell_value(cells_raw[idx - 1])
            rows.append(item)
            if len(rows) > MAX_ROWS:
                raise ExcelEngineError(f"Sheet '{sheet}' has more than {MAX_ROWS} data rows.")
        return {"headers": headers, "rows": rows, "sheet_name": sheet, "sheet_names": names, "mapping": mapping}
    finally:
        wb.close()


# ----------------------------------------------------------------------------
# Analysis of a workbook
# ----------------------------------------------------------------------------

def analyze_rows(rows: List[Dict[str, Any]], today: Optional[date] = None, rules: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    today = today or date.today()
    rules = pe.merge_rules(rules)
    mapped_rows: List[Dict[str, Any]] = []
    order_counts: Dict[str, int] = {}
    order_row_numbers: Dict[str, List[int]] = {}
    for r in rows:
        planned = max(pe.safe_float(r.get("planned_quantity")), 0.0)
        actual = max(pe.safe_float(r.get("actual_quantity")), 0.0)
        unit_price = max(pe.safe_float(r.get("unit_price")), 0.0)
        if r.get("revenue") not in (None, ""):
            revenue = max(pe.safe_float(r.get("revenue")), 0.0)
        else:
            revenue = actual * unit_price
        due = pe.safe_date(r.get("due_date"))
        raw = str(r.get("operation_status") or r.get("remarks") or "")
        calc = pe.classify_status(planned, actual, raw, due, today, rules)
        order_no = str(r.get("order_number") or "").strip()
        if order_no:
            order_counts[order_no] = order_counts.get(order_no, 0) + 1
            if r.get("row_number") is not None:
                order_row_numbers.setdefault(order_no, []).append(int(r["row_number"]))
        mapped_rows.append({
            "row_number": r.get("row_number"),
            "order_number": order_no,
            "planned_quantity": planned,
            "actual_quantity": actual,
            "pending_quantity": calc["pending_quantity"],
            "achievement_pct": calc["achievement_pct"],
            "unit_price": unit_price,
            "revenue": round(revenue, 2),
            "due_date": due.isoformat() if due else None,
            "status": calc["status"],
            "delayed_days": calc["delayed_days"],
            "production_line": str(r.get("production_line") or "Unassigned"),
        })
    summary = pe.summarize_orders(mapped_rows)
    summary["total_revenue"] = round(sum(r["revenue"] for r in mapped_rows), 2)
    summary["rows_with_revenue"] = sum(1 for r in mapped_rows if r["revenue"] > 0)
    duplicates = [{"order_number": k, "count": v, "row_numbers": order_row_numbers.get(k, [])}
                  for k, v in order_counts.items() if v > 1]
    by_line: Dict[str, Dict[str, Any]] = {}
    by_status: Dict[str, int] = {}
    pending_by_line: Dict[str, float] = {}
    for r in mapped_rows:
        line = r["production_line"]
        g = by_line.setdefault(line, {"line": line, "orders": 0, "planned": 0.0, "actual": 0.0, "pending": 0.0, "revenue": 0.0})
        g["orders"] += 1
        g["planned"] += r["planned_quantity"]
        g["actual"] += r["actual_quantity"]
        g["pending"] += r["pending_quantity"]
        g["revenue"] += r["revenue"]
        pending_by_line[line] = pending_by_line.get(line, 0.0) + r["pending_quantity"]
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    lines = []
    for g in by_line.values():
        g["planned"] = round(g["planned"], 2)
        g["actual"] = round(g["actual"], 2)
        g["pending"] = round(g["pending"], 2)
        g["revenue"] = round(g["revenue"], 2)
        g["achievement_pct"] = round(g["actual"] / g["planned"] * 100.0, 1) if g["planned"] > 0 else 0.0
        lines.append(g)
    lines.sort(key=lambda x: -x["pending"])
    status_mix = [{"status": k, "count": v} for k, v in sorted(by_status.items(), key=lambda kv: -kv[1])]
    return {
        "summary": summary,
        "duplicates": duplicates,
        "by_line": lines,
        "status_mix": status_mix,
        "pending_by_line": sorted([{"line": k, "pending": round(v, 2)} for k, v in pending_by_line.items()], key=lambda x: -x["pending"]),
        "rows": mapped_rows,
    }


# ----------------------------------------------------------------------------
# Writing (each function writes to a NEW dst path)
# ----------------------------------------------------------------------------

def _open_for_write(src: Path):
    try:
        return load_workbook(src, data_only=False)
    except Exception as exc:
        raise ExcelEngineError("Could not open the workbook for writing.") from exc


def _get_write_sheet(wb, sheet_name: Optional[str]):
    if sheet_name not in wb.sheetnames:
        raise ExcelEngineError(f"Sheet '{sheet_name}' does not exist in this workbook.")
    return wb[sheet_name]


def _header_map(ws, header_row: int) -> Dict[int, str]:
    headers: Dict[int, str] = {}
    for cell in ws[header_row]:
        if cell.value is not None and str(cell.value).strip() != "":
            headers[cell.column] = str(cell.value).strip()
    return headers


def update_cells(src: Path, dst: Path, sheet_name: str, header_row: int,
                 mapping: Dict[str, Optional[str]], updates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """updates: [{"row_number": int, "field": canonical key, "value": any}]"""
    wb = _open_for_write(src)
    ws = _get_write_sheet(wb, sheet_name)
    cols = columns_from_mapping(mapping)
    applied = []
    for upd in updates:
        field = upd.get("field")
        if field not in cols:
            raise ExcelEngineError(f"Column for '{field}' is not mapped in this workbook.")
        row_number = int(upd["row_number"])
        if row_number <= int(header_row) or row_number > ws.max_row:
            raise ExcelEngineError(f"Row {row_number} is outside the data range.")
        value = coerce_value(field, upd.get("value"))
        cell = ws.cell(row=row_number, column=cols[field])
        before = _cell_value(cell.value)
        _set_cell(cell, value)
        if field in DATE_FIELDS and isinstance(value, date):
            cell.number_format = "yyyy-mm-dd"
        elif field == "operation_number":
            cell.number_format = "@"
        applied.append({"row_number": row_number, "field": field, "column": cols[field],
                        "header": CANONICAL_LABELS.get(field, field), "before": before, "after": _cell_value(value)})
    wb.save(dst)
    wb.close()
    return {"applied": applied, "sheet_name": sheet_name}


def add_row(src: Path, dst: Path, sheet_name: str, header_row: int, mapping: Dict[str, Optional[str]],
            values: Dict[str, Any], row_number: Optional[int] = None, copy_style_from_previous: bool = True) -> Dict[str, Any]:
    """values: {canonical_field: value}. Unmapped fields are rejected."""
    wb = _open_for_write(src)
    ws = _get_write_sheet(wb, sheet_name)
    cols = columns_from_mapping(mapping)
    missing = [f for f in values if f not in cols]
    if missing:
        raise ExcelEngineError("These fields are not mapped to a column: " + ", ".join(missing))
    if not cols:
        wb.close()
        raise ExcelEngineError("No columns are mapped. Set the column mapping first.")
    data_start = int(header_row) + 1
    anchor_col = cols[next(iter(cols))]
    last_data_row = int(header_row)
    for row_cells in ws.iter_rows(min_col=anchor_col, max_col=anchor_col, min_row=data_start, max_row=ws.max_row):
        for c in row_cells:
            if c.value not in (None, ""):
                last_data_row = max(last_data_row, c.row)
    if row_number is None:
        row_number = last_data_row + 1
    row_number = int(row_number)
    if row_number <= int(header_row):
        wb.close()
        raise ExcelEngineError("New rows must be below the header row.")
    written: Dict[str, Any] = {}
    for field, raw in values.items():
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            continue
        col = cols[field]
        cell = ws.cell(row=row_number, column=col)
        value = coerce_value(field, raw)
        if copy_style_from_previous and last_data_row >= data_start and row_number > last_data_row:
            prev = ws.cell(row=last_data_row, column=col)
            cell._style = copy(prev._style)
            cell.number_format = prev.number_format
        _set_cell(cell, value)
        if field in DATE_FIELDS and isinstance(value, date):
            cell.number_format = "yyyy-mm-dd"
        written[CANONICAL_LABELS.get(field, field)] = _cell_value(value)
    wb.save(dst)
    wb.close()
    return {"row_number": row_number, "sheet_name": sheet_name, "written": written}


def delete_row(src: Path, dst: Path, sheet_name: str, header_row: int, row_number: int) -> Dict[str, Any]:
    wb = _open_for_write(src)
    ws = _get_write_sheet(wb, sheet_name)
    row_number = int(row_number)
    if row_number <= int(header_row) or row_number > ws.max_row:
        wb.close()
        raise ExcelEngineError(f"Row {row_number} is outside the data range and cannot be deleted.")
    ws.delete_rows(row_number, 1)
    wb.save(dst)
    wb.close()
    return {"deleted_row": row_number, "sheet_name": sheet_name}


def sort_rows(src: Path, dst: Path, sheet_name: str, header_row: int, mapping: Dict[str, Optional[str]],
              field: str, ascending: bool = True) -> Dict[str, Any]:
    cols = columns_from_mapping(mapping)
    if field not in cols:
        raise ExcelEngineError(f"Column for '{field}' is not mapped. Map it before sorting.")
    wb = _open_for_write(src)
    ws = _get_write_sheet(wb, sheet_name)
    headers = _header_map(ws, header_row)
    max_col = max(headers.keys()) if headers else ws.max_column
    data_start = int(header_row) + 1
    row_numbers = list(range(data_start, ws.max_row + 1))
    # Drop rows that are fully empty.
    row_numbers = [rn for rn in row_numbers if any(ws.cell(row=rn, column=c).value not in (None, "") for c in range(1, max_col + 1))]
    col = cols[field]

    def sort_key(rn: int):
        raw = ws.cell(row=rn, column=col).value
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            return (1, 0, "")
        if isinstance(raw, (datetime, date)):
            d = raw.date() if isinstance(raw, datetime) else raw
            return (0, d.toordinal(), "")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return (0, float(raw), "")
        parsed_date = pe.safe_date(raw) if field in DATE_FIELDS else None
        if parsed_date:
            return (0, parsed_date.toordinal(), "")
        num = pe.safe_float(raw) if field in NUMBER_FIELDS else 0.0
        if field in NUMBER_FIELDS and str(raw).strip() != "":
            return (0, num, "")
        return (0, 0, str(raw).lower())

    # Blanks always go last, regardless of direction.
    blank_rows = [rn for rn in row_numbers if sort_key(rn)[0] == 1]
    non_blank = [rn for rn in row_numbers if sort_key(rn)[0] == 0]
    non_blank.sort(key=sort_key, reverse=not ascending)
    ordered = non_blank + blank_rows
    # Move each cell's value, style and number format together so row formatting follows the row.
    snapshot = {
        rn: [(ws.cell(row=rn, column=c).value, copy(ws.cell(row=rn, column=c)._style),
              ws.cell(row=rn, column=c).number_format) for c in range(1, max_col + 1)]
        for rn in row_numbers
    }
    for target_row, source_row in zip(row_numbers, ordered):
        for c in range(1, max_col + 1):
            value, style, number_format = snapshot[source_row][c - 1]
            cell = ws.cell(row=target_row, column=c)
            cell.value = value
            cell._style = copy(style)
            cell.number_format = number_format
    wb.save(dst)
    wb.close()
    return {"sheet_name": sheet_name, "sorted_by": CANONICAL_LABELS.get(field, field), "ascending": ascending, "rows_sorted": len(row_numbers), "order": ordered}


def _clear_conditional_formatting(ws, range_ref: str) -> None:
    for cf in list(ws.conditional_formatting):
        if str(cf.sqref) == range_ref:
            try:
                ws.conditional_formatting.remove(cf)
            except Exception:
                pass


def apply_formatting(src: Path, dst: Path, sheet_name: str, header_row: int, mapping: Dict[str, Optional[str]],
                     mode: str = "conditional", today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    cols = columns_from_mapping(mapping)
    wb = _open_for_write(src)
    ws = _get_write_sheet(wb, sheet_name)
    headers = _header_map(ws, header_row)
    if not headers:
        wb.close()
        raise ExcelEngineError("The selected sheet has no header row to format.")
    max_col = max(headers.keys())
    data_start = int(header_row) + 1
    row_numbers = [rn for rn in range(data_start, ws.max_row + 1)
                   if any(ws.cell(row=rn, column=c).value not in (None, "") for c in range(1, max_col + 1))]
    result = {"mode": mode, "sheet_name": sheet_name, "rows_highlighted": 0, "rules_added": []}
    if not row_numbers:
        wb.close()
        raise ExcelEngineError("The selected sheet has no data rows to format.")
    last_col_letter = get_column_letter(max_col)
    last_row = max(row_numbers)
    data_range = f"A{data_start}:{last_col_letter}{last_row}"

    # Remove our previous conditional rules on this range to avoid stacking duplicates.
    _clear_conditional_formatting(ws, data_range)

    if mode in {"overdue", "conditional", "all"}:
        if mode in {"conditional", "all"}:
            if "pending_quantity" in cols:
                letter = get_column_letter(cols["pending_quantity"])
                _clear_conditional_formatting(ws, f"{letter}{data_start}:{letter}{last_row}")
                ws.conditional_formatting.add(
                    f"{letter}{data_start}:{letter}{last_row}",
                    CellIsRule(operator="greaterThan", formula=["0"], fill=AMBER_FILL, font=Font(color="92400E")),
                )
                result["rules_added"].append("Pending Quantity > 0 is amber")
            if "actual_quantity" in cols:
                letter = get_column_letter(cols["actual_quantity"])
                _clear_conditional_formatting(ws, f"{letter}{data_start}:{letter}{last_row}")
                ws.conditional_formatting.add(
                    f"{letter}{data_start}:{letter}{last_row}",
                    CellIsRule(operator="greaterThan", formula=["0"], fill=GREEN_FILL, font=Font(color="166534")),
                )
                result["rules_added"].append("Actual Quantity > 0 is green")
        if mode in {"overdue", "all"}:
            if "due_date" not in cols:
                wb.close()
                raise ExcelEngineError("Map a Due Date column before highlighting overdue orders.")
            due_col = cols["due_date"]
            actual_col = cols.get("actual_quantity")
            planned_col = cols.get("planned_quantity")
            status_col = cols.get("operation_status")
            highlighted = 0
            for rn in row_numbers:
                due = pe.safe_date(ws.cell(row=rn, column=due_col).value)
                if not due or due >= today:
                    continue
                complete = False
                if status_col:
                    s = str(ws.cell(row=rn, column=status_col).value or "").upper()
                    complete = any(m in s for m in ("COMPLETE", "CLOSED", "DONE", "TECO", "FINISHED"))
                elif actual_col and planned_col:
                    planned = pe.safe_float(ws.cell(row=rn, column=planned_col).value)
                    actual = pe.safe_float(ws.cell(row=rn, column=actual_col).value)
                    complete = planned > 0 and actual >= planned
                if complete:
                    continue
                for c in range(1, max_col + 1):
                    cell = ws.cell(row=rn, column=c)
                    cell.fill = copy(RED_FILL)
                    cell.font = copy(RED_FONT)
                highlighted += 1
            result["rows_highlighted"] = highlighted
            result["rules_added"].append("Overdue incomplete rows are highlighted in red")
    else:
        wb.close()
        raise ExcelEngineError("Unknown formatting mode. Use conditional, overdue or all.")
    wb.save(dst)
    wb.close()
    return result


# ----------------------------------------------------------------------------
# New workbook generation
# ----------------------------------------------------------------------------

ORDER_COLUMNS = [
    ("Order Number", "order_number", 15), ("Material Number", "material_number", 17), ("Description", "description", 32),
    ("Planned Quantity", "planned_quantity", 16), ("Actual Quantity", "actual_quantity", 15), ("Pending Quantity", "pending_quantity", 16),
    ("Achievement %", "achievement_pct", 14), ("Start Date", "start_date", 12), ("Due Date", "due_date", 12),
    ("Status", "status", 14), ("Delay Days", "delayed_days", 11), ("Production Line", "production_line", 15),
    ("Work Center", "work_center", 15), ("Remarks", "remarks", 40),
]
OP_COLUMNS = [
    ("Order Number", "order_number", 15), ("Operation Number", "operation_number", 16), ("Operation Description", "description", 30),
    ("Work Center", "work_center", 16), ("Production Line", "production_line", 15), ("Planned Qty", "planned_qty", 13),
    ("Actual Qty", "actual_qty", 13), ("Pending Qty", "pending_qty", 13), ("Status", "status", 14),
    ("Start Date", "start_date", 12), ("End Date", "end_date", 12),
]


def _write_table(ws, columns: List[Tuple[str, str, int]], rows: List[Dict[str, Any]]) -> None:
    for c_idx, (label, _key, width) in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=c_idx, value=label)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", horizontal="left")
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c_idx)].width = width
    ws.row_dimensions[1].height = 24
    for r_idx, row in enumerate(rows, start=2):
        for c_idx, (_label, key, _width) in enumerate(columns, start=1):
            value = row.get(key)
            if key in DATE_FIELDS and isinstance(value, str):
                value = pe.safe_date(value) or value
            cell = _set_cell(ws.cell(row=r_idx, column=c_idx), value)
            cell.border = BORDER
            if key in DATE_FIELDS and isinstance(value, date):
                cell.number_format = "yyyy-mm-dd"
            if key in {"planned_quantity", "actual_quantity", "pending_quantity", "planned_qty", "actual_qty", "pending_qty"}:
                cell.number_format = "#,##0.##"
            if key == "achievement_pct":
                cell.number_format = '0.0"%"'
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(len(rows) + 1, 1)}"


def create_tracking_workbook(path: Path, orders: List[Dict[str, Any]], operations: List[Dict[str, Any]],
                             meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Create a new, styled production tracking workbook with three sheets."""
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Production Orders"
    order_rows = []
    for o in orders:
        row = dict(o)
        row["start_date"] = o.get("start_date") or ""
        row["due_date"] = o.get("due_date") or ""
        row["remarks"] = o.get("remarks") or ""
        order_rows.append(row)
    _write_table(ws, ORDER_COLUMNS, order_rows)
    last = len(order_rows) + 1
    if order_rows:
        for col_name, color, font_color in (("Pending Quantity", "FEF3C7", "92400E"),):
            letter = get_column_letter([c[0] for c in ORDER_COLUMNS].index(col_name) + 1)
            ws.conditional_formatting.add(f"{letter}2:{letter}{last}", CellIsRule(operator="greaterThan", formula=["0"], fill=PatternFill("solid", fgColor=color), font=Font(color=font_color)))
        status_letter = get_column_letter([c[0] for c in ORDER_COLUMNS].index("Status") + 1)
        from openpyxl.formatting.rule import FormulaRule
        ws.conditional_formatting.add(
            f"A2:{get_column_letter(len(ORDER_COLUMNS))}{last}",
            FormulaRule(formula=[f'${status_letter}2="Delayed"'], fill=PatternFill("solid", fgColor="FEE2E2"), font=Font(color="991B1B")),
        )

    ws2 = wb.create_sheet("Operation Status")
    _write_table(ws2, OP_COLUMNS, operations)
    ws3 = wb.create_sheet("Summary")
    ws3.sheet_view.showGridLines = False
    ws3.column_dimensions["A"].width = 32
    ws3.column_dimensions["B"].width = 18
    ws3.column_dimensions["C"].width = 18
    ws3.column_dimensions["D"].width = 18
    ws3.column_dimensions["E"].width = 18
    ws3["A1"] = "Production Tracking Summary"
    ws3["A1"].font = Font(size=16, bold=True, color=NAVY)
    ws3["A2"] = "Generated by AI Production Planner"
    ws3["A2"].font = Font(size=10, color="64748B")
    if meta:
        ws3["A3"] = f"Source: {meta.get('source', 'planner')} | Generated: {meta.get('generated_at', '')}"
        ws3["A3"].font = Font(size=9, color="64748B")
    summary = pe.summarize_orders(order_rows)
    labels = [
        ("Total Orders", "total_orders", "#,##0"), ("Completed Orders", "completed_orders", "#,##0"),
        ("Pending Orders", "pending_orders", "#,##0"), ("Delayed Orders", "delayed_orders", "#,##0"),
        ("Planned Quantity", "planned_quantity", "#,##0.##"), ("Actual Quantity", "actual_quantity", "#,##0.##"),
        ("Pending Quantity", "pending_quantity", "#,##0.##"), ("Achievement %", "achievement_pct", '0.0"%"'),
    ]
    r = 5
    ws3.cell(row=r, column=1, value="Key Figure").fill = HEADER_FILL
    ws3.cell(row=r, column=1).font = HEADER_FONT
    ws3.cell(row=r, column=2, value="Value").fill = HEADER_FILL
    ws3.cell(row=r, column=2).font = HEADER_FONT
    for label, key, fmt in labels:
        r += 1
        ws3.cell(row=r, column=1, value=label).border = BORDER
        c = ws3.cell(row=r, column=2, value=summary[key])
        c.border = BORDER
        c.number_format = fmt

    # Pivot-style summary by line using Excel SUMIFS formulas.
    r += 3
    ws3.cell(row=r, column=1, value="By Production Line").font = Font(bold=True, color=NAVY, size=11)
    r += 1
    for c_idx, label in enumerate(["Production Line", "Orders", "Planned Qty", "Actual Qty", "Pending Qty"], start=1):
        cell = ws3.cell(row=r, column=c_idx, value=label)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER
    lines = sorted({str(o.get("production_line") or "Unassigned") for o in order_rows})
    first_pivot = r + 1
    for line in lines:
        r += 1
        _set_cell(ws3.cell(row=r, column=1), line).border = BORDER
        ws3.cell(row=r, column=2, value=f'=COUNTIF(\'Production Orders\'!$L$2:$L${max(last, 2)},A{r})').border = BORDER
        ws3.cell(row=r, column=3, value=f'=SUMIF(\'Production Orders\'!$L$2:$L${max(last, 2)},A{r},\'Production Orders\'!$D$2:$D${max(last, 2)})').border = BORDER
        ws3.cell(row=r, column=4, value=f'=SUMIF(\'Production Orders\'!$L$2:$L${max(last, 2)},A{r},\'Production Orders\'!$E$2:$E${max(last, 2)})').border = BORDER
        ws3.cell(row=r, column=5, value=f'=SUMIF(\'Production Orders\'!$L$2:$L${max(last, 2)},A{r},\'Production Orders\'!$F$2:$F${max(last, 2)})').border = BORDER
        for c_idx in range(2, 6):
            ws3.cell(row=r, column=c_idx).number_format = "#,##0.##"
    if lines:
        r += 1
        ws3.cell(row=r, column=1, value="Total").font = Font(bold=True)
        for c_idx, col_letter in ((2, "B"), (3, "C"), (4, "D"), (5, "E")):
            cell = ws3.cell(row=r, column=c_idx, value=f"=SUM({col_letter}{first_pivot}:{col_letter}{r - 1})")
            cell.font = Font(bold=True)
            cell.number_format = "#,##0.##"

    # Status mix.
    r += 3
    ws3.cell(row=r, column=1, value="By Order Status").font = Font(bold=True, color=NAVY, size=11)
    r += 1
    for c_idx, label in enumerate(["Status", "Orders"], start=1):
        cell = ws3.cell(row=r, column=c_idx, value=label)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER
    status_counts: Dict[str, int] = {}
    for o in order_rows:
        status_counts[o.get("status", "Unknown")] = status_counts.get(o.get("status", "Unknown"), 0) + 1
    for status, count in sorted(status_counts.items(), key=lambda kv: -kv[1]):
        r += 1
        _set_cell(ws3.cell(row=r, column=1), status).border = BORDER
        ws3.cell(row=r, column=2, value=count).border = BORDER
    sheets = list(wb.sheetnames)
    wb.save(path)
    wb.close()
    return {"summary": summary, "sheets": sheets, "orders": len(order_rows), "operations": len(operations)}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
