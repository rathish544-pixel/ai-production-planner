"""Database-facing Excel workspace service: uploads, versions, mapping and new workbooks."""
import logging
import os
import re
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import models
from ..config import settings
from . import excel_engine as xe
from .audit_service import iso_utc, log_action


logger = logging.getLogger(__name__)


class ExcelServiceError(Exception):
    pass


def _clean_filename(filename: str) -> str:
    name = os.path.basename(filename or "workbook.xlsx")
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return (name or "workbook.xlsx")[:200]


def file_to_dict(file: models.UploadedFile) -> Dict[str, Any]:
    return {
        "id": file.id,
        "filename": file.filename,
        "file_type": file.file_type,
        "size_bytes": file.size_bytes,
        "sheet_names": file.sheet_names or [],
        "active_sheet": file.active_sheet,
        "header_row": file.header_row,
        "row_count": file.row_count,
        "current_version": file.current_version,
        "status": file.status,
        "uploaded_by": file.uploaded_by,
        "created_at": iso_utc(file.created_at),
        "updated_at": iso_utc(file.updated_at),
        "download_url": f"/api/excel/files/{file.id}/download",
        "versions": [{"version": v.version, "description": v.description, "row_count": v.row_count,
                      "created_by": v.created_by, "created_at": iso_utc(v.created_at)}
                     for v in sorted(file.versions, key=lambda x: x.version)],
    }


def get_file(db: Session, file_id: str) -> Optional[models.UploadedFile]:
    return db.scalars(select(models.UploadedFile).options(selectinload(models.UploadedFile.versions))
                      .where(models.UploadedFile.id == file_id)).first()


def list_files(db: Session, limit: int = 50) -> List[models.UploadedFile]:
    return list(db.scalars(select(models.UploadedFile).options(selectinload(models.UploadedFile.versions))
                           .order_by(models.UploadedFile.updated_at.desc()).limit(limit)).all())


def latest_file(db: Session) -> Optional[models.UploadedFile]:
    return db.scalars(select(models.UploadedFile).options(selectinload(models.UploadedFile.versions))
                      .order_by(models.UploadedFile.updated_at.desc())).first()


def resolve_file(db: Session, file_id: Optional[str] = None, name_query: Optional[str] = None) -> Optional[models.UploadedFile]:
    if file_id:
        return get_file(db, file_id)
    files = list_files(db)
    if not files:
        return None
    if name_query:
        q = name_query.lower().strip()
        for f in files:
            if q in f.filename.lower():
                return f
    return files[0]


def file_detail(db: Session, file: models.UploadedFile, preview_limit: int = xe.PREVIEW_LIMIT) -> Dict[str, Any]:
    path = settings.upload_dir / file.stored_name
    data = file_to_dict(file)
    data["columns"] = file.columns_json or []
    data["mapping"] = file.mapping_json or {}
    data["preview"] = None
    data["preview_error"] = None
    if not path.exists():
        data["preview_error"] = "The stored workbook file is missing on disk."
        return data
    try:
        preview = xe.read_preview(path, file.active_sheet, file.header_row, file.mapping_json, limit=preview_limit)
        data["preview"] = preview
        data["row_count"] = preview["row_count"]
    except xe.ExcelEngineError as exc:
        data["preview_error"] = str(exc)
    return data


def save_upload(db: Session, user: models.User, filename: str, content: bytes) -> models.UploadedFile:
    clean_name = _clean_filename(filename)
    ext = xe.validate_extension(clean_name)
    xe.validate_upload(clean_name, len(content))
    settings.ensure_dirs()
    file_id = str(uuid.uuid4())
    original_path = settings.upload_dir / f"{file_id}_original{ext}"
    working_name = f"{file_id}_v1.xlsx"
    working_path = settings.upload_dir / working_name
    original_path.write_bytes(content)
    try:
        xe.import_to_xlsx(original_path, ext, working_path)
        sheet_names, _headers, sheet = xe.read_headers(working_path, None, 1)
        preview = xe.read_preview(working_path, sheet, 1, None, limit=5)
    except xe.ExcelEngineError:
        for p in (original_path, working_path):
            if p.exists():
                p.unlink()
        raise
    except Exception as exc:
        # Corrupt CSV/XLS content or unexpected library errors must not leave orphan files or a 500 with internals.
        logger.exception("Workbook import failed for %s", clean_name)
        for p in (original_path, working_path):
            if p.exists():
                p.unlink()
        raise xe.ExcelEngineError("Could not read this workbook. Check that the file is not corrupt and try again.") from exc
    columns = [{"index": c["index"], "letter": c["letter"], "header": c["header"]} for c in preview["columns"]]
    file = models.UploadedFile(
        id=file_id, filename=clean_name, stored_name=working_name, file_type=ext.lstrip("."),
        size_bytes=len(content), sheet_names=sheet_names, active_sheet=sheet, columns_json=columns,
        mapping_json=preview["mapping"], header_row=1, row_count=preview["row_count"], current_version=1,
        status="uploaded", uploaded_by=user.email,
    )
    db.add(file)
    db.flush()
    db.add(models.ExcelVersion(file_id=file.id, version=1, stored_name=working_name, row_count=preview["row_count"],
                               description="Original upload (working copy, unchanged)", created_by=user.email))
    db.commit()
    log_action(db, "excel_uploaded", user_id=user.id, user_email=user.email, entity_type="excel_file", entity_id=file.id,
               details={"filename": clean_name, "rows": preview["row_count"], "sheet": sheet, "columns": len(columns)})
    return get_file(db, file.id)


def update_mapping(db: Session, user: models.User, file: models.UploadedFile, sheet_name: Optional[str] = None,
                   header_row: Optional[int] = None, mapping: Optional[Dict[str, Any]] = None) -> models.UploadedFile:
    """Change the active sheet, header row or column mapping. This does not change any workbook cell."""
    path = settings.upload_dir / file.stored_name
    if not path.exists():
        raise ExcelServiceError("The stored workbook file is missing on disk.")
    sheet = sheet_name or file.active_sheet
    hrow = max(int(header_row or file.header_row or 1), 1)
    try:
        names, headers, sheet = xe.read_headers(path, sheet, hrow)
    except xe.ExcelEngineError as exc:
        raise ExcelServiceError(str(exc)) from exc
    if mapping is None or sheet != file.active_sheet or hrow != file.header_row:
        # Auto-map when the target sheet or header row changes, unless the caller sent a mapping for this sheet.
        new_mapping = xe.auto_map_columns(headers) if mapping is None else xe.normalize_mapping(mapping, len(headers))
    else:
        new_mapping = xe.normalize_mapping(mapping, len(headers))
    # A canonical field can only be mapped to one column. If the caller sent duplicates, reject clearly.
    if mapping is not None:
        seen = set()
        for key in (mapping or {}).values():
            if key in seen and key is not None:
                raise ExcelServiceError("Each production field can be mapped to only one column.")
            if key is not None:
                seen.add(key)
    columns = [{"index": i + 1, "letter": xe.get_column_letter(i + 1), "header": h} for i, h in enumerate(headers)]
    preview = xe.read_preview(path, sheet, hrow, new_mapping, limit=1)
    file.active_sheet = sheet
    file.header_row = hrow
    file.mapping_json = new_mapping
    file.columns_json = columns
    file.row_count = preview["row_count"]
    file.updated_at = models.utcnow()
    db.commit()
    log_action(db, "excel_mapping_updated", user_id=user.id, user_email=user.email, entity_type="excel_file",
               entity_id=file.id, details={"sheet": sheet, "header_row": hrow,
                                           "mapped_fields": sorted([v for v in new_mapping.values() if v])})
    return get_file(db, file.id)


def create_tracking_workbook(db: Session, user: models.User, title: Optional[str] = None,
                             orders: Optional[List[Dict[str, Any]]] = None,
                             operations: Optional[List[Dict[str, Any]]] = None,
                             source_label: str = "Planner orders") -> models.UploadedFile:
    """Create a brand-new workbook. Existing files are never touched, so no approval is required."""
    from .planner_service import all_operations, list_orders

    settings.ensure_dirs()
    safe_title = re.sub(r"[^A-Za-z0-9 _-]+", "", title or "").strip().replace(" ", "_") or "Production_Tracker"
    if len(safe_title) > 60:
        safe_title = safe_title[:60]
    if not safe_title.lower().endswith(".xlsx"):
        filename = f"{safe_title}.xlsx"
    else:
        filename = safe_title
    file_id = str(uuid.uuid4())
    stored_name = f"{file_id}_v1.xlsx"
    path = settings.upload_dir / stored_name
    orders = orders if orders is not None else list_orders(db, sort="due_date")
    operations = operations if operations is not None else all_operations(db)
    meta = {"source": source_label, "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")}
    xe.create_tracking_workbook(path, orders, operations, meta)
    sheet_names, headers, sheet = xe.read_headers(path, "Production Orders", 1)
    preview = xe.read_preview(path, sheet, 1, None, limit=1)
    columns = [{"index": c["index"], "letter": c["letter"], "header": c["header"]} for c in preview["columns"]]
    file = models.UploadedFile(
        id=file_id, filename=filename, stored_name=stored_name, file_type="xlsx",
        size_bytes=path.stat().st_size, sheet_names=sheet_names, active_sheet=sheet, columns_json=columns,
        mapping_json=preview["mapping"], header_row=1, row_count=len(orders), current_version=1,
        status="generated", uploaded_by=user.email,
    )
    db.add(file)
    db.flush()
    db.add(models.ExcelVersion(file_id=file.id, version=1, stored_name=stored_name, row_count=len(orders),
                               description="New tracking workbook generated from planner data", created_by=user.email))
    db.commit()
    log_action(db, "excel_workbook_created", user_id=user.id, user_email=user.email, entity_type="excel_file",
               entity_id=file.id, details={"filename": filename, "orders": len(orders), "operations": len(operations),
                                           "source": source_label})
    return get_file(db, file.id)


def analyze_file(db: Session, file: models.UploadedFile, today: Optional[date] = None) -> Dict[str, Any]:
    from .planner_service import get_rules
    path = settings.upload_dir / file.stored_name
    if not path.exists():
        raise ExcelServiceError("The stored workbook file is missing on disk.")
    try:
        wb = xe.workbook_rows(path, file.active_sheet, file.header_row, file.mapping_json)
    except xe.ExcelEngineError as exc:
        raise ExcelServiceError(str(exc)) from exc
    analysis = xe.analyze_rows(wb["rows"], today=today or date.today(), rules=get_rules(db))
    analysis["file"] = file_to_dict(file)
    analysis["sheet_name"] = wb["sheet_name"]
    analysis["headers"] = wb["headers"]
    return analysis
