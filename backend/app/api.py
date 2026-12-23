"""REST API for AI Production Planner."""
import logging
import math
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import models
from .ai import orchestrator
from .ai.tools import ToolContext
from .config import settings
from .database import get_db
from .sap.sap_connection import SAPError, SAPNotConfigured, SAP_SETTINGS_KEY, get_connection_settings, get_sap_status
from .security import create_access_token, decode_token, verify_password
from .services import approvals_service as approvals
from .services import excel_engine as xe
from .services import excel_service as xls
from .services import insights_service as insights
from .services import report_service as reports
from .services.audit_service import audit_to_dict, iso_utc, log_action
from .services.planner_service import (all_operations, get_order_detail, get_rules, list_orders, set_rules)
from .services.planning_engine import merge_rules, safe_float
from .services.sync_service import sync_sap

router = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dependencies and schemas
# ---------------------------------------------------------------------------

def get_current_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer), db: Session = Depends(get_db)) -> models.User:
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=401, detail="Sign in is required.", headers={"WWW-Authenticate": "Bearer"})
    payload = decode_token(creds.credentials)
    if not payload or not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired. Sign in again.", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(models.User, payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User account is not available.")
    return user


def require_planner(user: models.User = Depends(get_current_user)) -> models.User:
    if user.role not in {"admin", "planner"}:
        raise HTTPException(status_code=403, detail="Your role cannot create or approve changes.")
    return user


def require_admin(user: models.User = Depends(get_current_user)) -> models.User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only an administrator can change planning rules.")
    return user


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class ChatRequest(BaseModel):
    message: str = ""
    conversation_id: Optional[str] = None
    attachment_file_id: Optional[str] = None


class MappingRequest(BaseModel):
    sheet_name: Optional[str] = None
    header_row: Optional[int] = None
    mapping: Optional[Dict[str, Any]] = None


class SapOrderProposal(BaseModel):
    order_number: str
    changes: Dict[str, Any]


class SapOperationProposal(BaseModel):
    order_number: str
    operation_number: str
    changes: Dict[str, Any]


class ExcelUpdateProposal(BaseModel):
    row_number: Optional[int] = None
    order_number: Optional[str] = None
    changes: Dict[str, Any]


class ExcelAddRowProposal(BaseModel):
    values: Dict[str, Any]


class ExcelDeleteRowProposal(BaseModel):
    row_number: int


class ExcelSortProposal(BaseModel):
    field: str = "due_date"
    ascending: bool = True


class ExcelFormatProposal(BaseModel):
    mode: str = "conditional"


class ExcelBulkUpdateProposal(BaseModel):
    field: str = "operation_status"
    match_value: Any
    new_value: Any


class ExcelFillDatesProposal(BaseModel):
    field: str = "due_date"
    start_date: Any
    step_days: int = 1


class WorkbookCreateRequest(BaseModel):
    title: Optional[str] = None


class ReportGenerateRequest(BaseModel):
    report_type: str = "daily"
    report_date: Optional[date] = None


class ApprovalEditRequest(BaseModel):
    changes: Optional[Dict[str, Any]] = None
    values: Optional[Dict[str, Any]] = None


class ApprovalRejectRequest(BaseModel):
    note: str = ""


class SapSettingsUpdate(BaseModel):
    mode: Optional[str] = None
    adapter: Optional[str] = None
    odata_base_url: Optional[str] = None
    middleware_base_url: Optional[str] = None
    gui_runner_url: Optional[str] = None
    orders_path: Optional[str] = None
    operations_path: Optional[str] = None
    materials_path: Optional[str] = None
    client: Optional[str] = None
    verify_ssl: Optional[bool] = None


def _user_dict(user: models.User) -> Dict[str, Any]:
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}


def _approval_or_404(db: Session, approval_id: str) -> models.ApprovalRequest:
    a = approvals._get_approval(db, approval_id)
    if not a:
        raise HTTPException(status_code=404, detail="Approval request was not found.")
    return a


# ---------------------------------------------------------------------------
# Health and auth
# ---------------------------------------------------------------------------

@router.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name, "time": models.utcnow().isoformat() + "Z", "sap_mode": settings.sap_mode}


@router.get("/auth/config")
def auth_config():
    """Public login screen options. Demo accounts are never exposed in production."""
    if settings.is_production:
        return {"demo_enabled": False, "demo_users": []}
    return {
        "demo_enabled": True,
        "demo_users": [
            {"role": "Admin", "email": "admin@demo.local", "password": "Demo@1234", "note": "Full access incl. planning rules"},
            {"role": "Planner", "email": "planner@demo.local", "password": "Planner@1234", "note": "Plan, propose and approve changes"},
        ],
    }


@router.post("/auth/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.scalars(select(models.User).where(models.User.email == email)).first()
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_access_token(user.id, user.role)
    log_action(db, "user_login", user_id=user.id, user_email=user.email, entity_type="user", entity_id=user.id, details={"role": user.role})
    return {"access_token": token, "token_type": "bearer", "expires_in_minutes": settings.access_token_expire_minutes, "user": _user_dict(user)}


@router.get("/auth/me")
def me(user: models.User = Depends(get_current_user)):
    return _user_dict(user)


# ---------------------------------------------------------------------------
# Dashboard, orders, operations
# ---------------------------------------------------------------------------

@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return insights.build_dashboard(db)


@router.get("/orders")
def orders(status: Optional[str] = None, search: Optional[str] = None, sort: str = "priority",
           db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return {"items": list_orders(db, status=status, search=search, sort=sort)}


@router.get("/orders/{order_number}")
def order_detail(order_number: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    detail = get_order_detail(db, order_number)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Production order {order_number} was not found.")
    return detail


@router.get("/operations")
def operations(order_number: Optional[str] = None, status: Optional[str] = None, search: Optional[str] = None,
               db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    rows = all_operations(db, order_number=order_number, status=status, search=search)
    return {"items": rows, "total": len(rows)}


@router.get("/sap/status")
def sap_status(refresh: bool = False, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return get_sap_status(db, check=refresh)


@router.post("/sap/test")
def sap_test(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    status = get_sap_status(db, check=True)
    log_action(db, "sap_connection_test", user_id=user.id, user_email=user.email, entity_type="sap_connection",
               entity_id="sap-default", status="success" if status.get("connected") else "failed",
               details={"mode": status.get("mode"), "adapter": status.get("adapter"), "message": status.get("message")})
    return status


@router.post("/sap/sync")
def sap_sync(db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    try:
        return sync_sap(db, user.id, user.email)
    except SAPNotConfigured as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "missing_config": exc.missing})
    except SAPError as exc:
        raise HTTPException(status_code=502, detail={"message": str(exc)})


def _sap_settings_response(db: Session) -> Dict[str, Any]:
    row = db.get(models.AppSetting, SAP_SETTINGS_KEY)
    overrides = dict(row.value_json) if row and isinstance(row.value_json, dict) else {}
    cfg = get_connection_settings(db)
    env_defaults = {
        "mode": settings.sap_mode, "adapter": settings.sap_adapter,
        "odata_base_url": settings.sap_odata_base_url or "",
        "middleware_base_url": settings.sap_ecc_middleware_url or "",
        "gui_runner_url": settings.sap_gui_runner_url or "",
        "orders_path": settings.sap_orders_path, "operations_path": settings.sap_operations_path,
        "materials_path": settings.sap_materials_path or "", "client": settings.sap_client,
        "verify_ssl": settings.sap_verify_ssl,
    }
    return {
        "effective": cfg, "overrides": overrides, "env_defaults": env_defaults,
        "updated_at": iso_utc(row.updated_at) if row else None,
        "updated_by": row.updated_by if row else None,
        "secrets_set": {
            "SAP_USERNAME": bool(settings.sap_username), "SAP_PASSWORD": bool(settings.sap_password),
            "SAP_ECC_MIDDLEWARE_TOKEN": bool(settings.sap_ecc_middleware_token),
            "SAP_GUI_RUNNER_TOKEN": bool(settings.sap_gui_runner_token),
        },
        "secret_note": "Usernames, passwords and tokens are read only from backend/.env. They are never stored in the database or returned to the browser.",
        "status": get_sap_status(db),
    }


@router.get("/sap/settings")
def sap_settings_get(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return _sap_settings_response(db)


@router.put("/sap/settings")
def sap_settings_update(body: SapSettingsUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_admin)):
    current = _sap_settings_response(db)
    new = dict(current["overrides"])
    data = body.model_dump(exclude_unset=True)

    def _clean_url(value: Any, label: str) -> Optional[str]:
        text = str(value or "").strip()
        if not text:
            return None
        if len(text) > 500 or any(ch.isspace() for ch in text):
            raise ValueError(f"{label} must be one URL of at most 500 characters without spaces.")
        if not re.match(r"^https?://[^/\s]+(?:/[^\s]*)?$", text, re.IGNORECASE):
            raise ValueError(f"{label} must start with http:// or https://.")
        return text.rstrip("/")

    def _clean_path(value: Any, label: str) -> Optional[str]:
        text = str(value or "").strip()
        if not text:
            return None
        if len(text) > 500 or any(ch.isspace() for ch in text):
            raise ValueError(f"{label} must be a path without spaces, up to 500 characters.")
        if not text.startswith("/") or ".." in text or "//" in text:
            raise ValueError(f"{label} must start with / and must not contain .. or //.")
        return text

    try:
        if "mode" in data and data["mode"] is not None:
            mode = str(data["mode"]).strip().lower()
            if mode not in {"demo", "live"}:
                raise ValueError("Mode must be demo or live.")
            new["mode"] = mode
        if "adapter" in data and data["adapter"] is not None:
            adapter = str(data["adapter"]).strip().lower()
            if adapter not in {"odata", "ecc_middleware", "gui_runner"}:
                raise ValueError("Adapter must be odata, ecc_middleware or gui_runner.")
            new["adapter"] = adapter
        for key, label in (("odata_base_url", "SAP OData base URL"), ("middleware_base_url", "Middleware base URL"),
                           ("gui_runner_url", "GUI runner URL")):
            if key in data:
                cleaned = _clean_url(data[key], label)
                if cleaned:
                    new[key] = cleaned
                else:
                    new.pop(key, None)
        for key, label in (("orders_path", "Orders path"), ("operations_path", "Operations path"), ("materials_path", "Materials path")):
            if key in data:
                cleaned = _clean_path(data[key], label)
                if cleaned:
                    new[key] = cleaned
                else:
                    new.pop(key, None)
        if "client" in data and data["client"] is not None:
            client = str(data["client"]).strip()
            if client and (len(client) > 10 or not re.fullmatch(r"[A-Za-z0-9_]+", client)):
                raise ValueError("SAP client must be up to 10 letters, digits or underscores.")
            if client:
                new["client"] = client
            else:
                new.pop("client", None)
        if "verify_ssl" in data and data["verify_ssl"] is not None:
            if not isinstance(data["verify_ssl"], bool):
                raise ValueError("verify_ssl must be true or false.")
            new["verify_ssl"] = data["verify_ssl"]
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid SAP setting: {exc}")

    row = db.get(models.AppSetting, SAP_SETTINGS_KEY)
    if row is None:
        row = models.AppSetting(key=SAP_SETTINGS_KEY, value_json=new, updated_by=user.email)
        db.add(row)
    else:
        row.value_json = new
        row.updated_by = user.email
        row.updated_at = models.utcnow()
    db.commit()
    log_action(db, "sap_settings_updated", user_id=user.id, user_email=user.email, entity_type="sap_connection",
               entity_id="sap-default", details={"overrides": new})
    return _sap_settings_response(db)


# ---------------------------------------------------------------------------
# Excel workspace
# ---------------------------------------------------------------------------

@router.get("/excel/files")
def excel_files(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return {"items": [xls.file_to_dict(f) for f in xls.list_files(db)]}


@router.post("/excel/upload")
async def excel_upload(file: UploadFile = File(...), db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    filename = file.filename or "workbook.xlsx"
    try:
        xe.validate_extension(filename)
    except xe.ExcelEngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    content = await file.read(xe.MAX_UPLOAD_BYTES + 1)
    if len(content) > xe.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The uploaded file is larger than the 25 MB limit.")
    try:
        saved = xls.save_upload(db, user, filename, content)
    except xe.ExcelEngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return xls.file_detail(db, saved, preview_limit=200)


def _file_or_404(db: Session, file_id: str) -> models.UploadedFile:
    f = xls.get_file(db, file_id)
    if not f:
        raise HTTPException(status_code=404, detail="Workbook was not found.")
    return f


@router.get("/excel/files/{file_id}")
def excel_file_detail(file_id: str, limit: int = Query(default=200, ge=1, le=1000), db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return xls.file_detail(db, _file_or_404(db, file_id), preview_limit=limit)


@router.put("/excel/files/{file_id}/mapping")
def excel_mapping(file_id: str, body: MappingRequest, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    try:
        updated = xls.update_mapping(db, user, file, body.sheet_name, body.header_row, body.mapping)
    except xls.ExcelServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return xls.file_detail(db, updated, preview_limit=200)


@router.get("/excel/files/{file_id}/analysis")
def excel_analysis(file_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    file = _file_or_404(db, file_id)
    try:
        return xls.analyze_file(db, file)
    except xls.ExcelServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/excel/files/{file_id}/download")
def excel_download(file_id: str, version: Optional[int] = None, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    file = _file_or_404(db, file_id)
    # Every stored version is an XLSX working copy, including uploads that started as .xls or .csv.
    download_name = f"{Path(file.filename).stem}.xlsx"
    stored_name = file.stored_name
    if version is not None and version != file.current_version:
        ver = next((v for v in file.versions if v.version == version), None)
        if not ver:
            raise HTTPException(status_code=404, detail="That workbook version was not found.")
        stored_name = ver.stored_name
        download_name = f"{Path(file.filename).stem}_v{version}.xlsx"
    path = (settings.upload_dir / stored_name).resolve()
    if settings.upload_dir.resolve() not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="The stored workbook file was not found.")
    return FileResponse(path, filename=download_name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/excel/files/{file_id}/propose/update")
def excel_propose_update(file_id: str, body: ExcelUpdateProposal, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    row_number = body.row_number
    if row_number is None:
        if not body.order_number:
            raise HTTPException(status_code=400, detail="Give a row number or an order number.")
        try:
            preview = xe.read_preview(settings.upload_dir / file.stored_name, file.active_sheet, file.header_row, file.mapping_json, limit=xe.MAX_ROWS)
        except xe.ExcelEngineError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        matches = [r for r in preview["rows"] if str(r["values"].get("order_number") or "").strip() == str(body.order_number).strip()]
        if not matches:
            raise HTTPException(status_code=404, detail=f"Order {body.order_number} was not found in {file.filename}.")
        row_number = matches[0]["row_number"]
    try:
        a = approvals.propose_excel_update(db, user, file, file.active_sheet, int(row_number), body.changes)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/excel/files/{file_id}/propose/add-row")
def excel_propose_add_row(file_id: str, body: ExcelAddRowProposal, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    try:
        a = approvals.propose_excel_add_row(db, user, file, file.active_sheet, body.values)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/excel/files/{file_id}/propose/delete-row")
def excel_propose_delete_row(file_id: str, body: ExcelDeleteRowProposal, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    try:
        a = approvals.propose_excel_delete_row(db, user, file, file.active_sheet, body.row_number)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/excel/files/{file_id}/propose/sort")
def excel_propose_sort(file_id: str, body: ExcelSortProposal, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    try:
        a = approvals.propose_excel_sort(db, user, file, file.active_sheet, body.field, body.ascending)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/excel/files/{file_id}/propose/format")
def excel_propose_format(file_id: str, body: ExcelFormatProposal, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    try:
        a = approvals.propose_excel_format(db, user, file, file.active_sheet, body.mode)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/excel/files/{file_id}/propose/bulk-update")
def excel_propose_bulk_update(file_id: str, body: ExcelBulkUpdateProposal, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    try:
        a = approvals.propose_excel_bulk_update(db, user, file, file.active_sheet, body.field, body.match_value, body.new_value)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/excel/files/{file_id}/propose/fill-dates")
def excel_propose_fill_dates(file_id: str, body: ExcelFillDatesProposal, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    file = _file_or_404(db, file_id)
    try:
        a = approvals.propose_excel_fill_dates(db, user, file, file.active_sheet, body.field, body.start_date, body.step_days)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/excel/workbooks")
def excel_create_workbook(body: WorkbookCreateRequest, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    try:
        file = xls.create_tracking_workbook(db, user, title=body.title)
    except Exception:
        logger.exception("Could not create a tracking workbook")
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not create the workbook on the server. Check the server log.")
    return xls.file_detail(db, file, preview_limit=50)


# ---------------------------------------------------------------------------
# Planning and analytics
# ---------------------------------------------------------------------------

@router.get("/planning/overview")
def planning_overview(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return insights.build_planning_overview(db)


@router.get("/analytics")
def analytics(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return insights.build_analytics(db)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

@router.post("/reports/generate")
def report_generate(body: ReportGenerateRequest, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    try:
        return reports.generate_report(db, user, body.report_type, body.report_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/reports")
def report_list(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    rows = db.scalars(select(models.DailyReport).order_by(models.DailyReport.created_at.desc()).limit(100)).all()
    return {"items": [reports.report_to_dict(r) for r in rows]}


def _report_or_404(db: Session, report_id: str) -> models.DailyReport:
    report = db.get(models.DailyReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report was not found.")
    return report


@router.get("/reports/{report_id}")
def report_detail(report_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return reports.report_to_dict(_report_or_404(db, report_id), include_summary=True)


@router.get("/reports/{report_id}/download")
def report_download(report_id: str, format: str = "pdf", db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    report = _report_or_404(db, report_id)
    fmt = format.lower()
    if fmt not in {"xlsx", "pdf"}:
        raise HTTPException(status_code=400, detail="Format must be xlsx or pdf.")
    filename = report.excel_path if fmt == "xlsx" else report.pdf_path
    path = (settings.report_dir / filename).resolve()
    if settings.report_dir.resolve() not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="The report file was not found.")
    media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if fmt == "xlsx" else "application/pdf"
    safe_type = report.report_type.title()
    return FileResponse(path, filename=f"Production_{safe_type}_Report_{report.report_date.isoformat()}.{fmt}", media_type=media)


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------

@router.get("/approvals")
def approval_list(status: Optional[str] = None, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return {"items": approvals.list_approvals(db, status=status, limit=200)}


@router.get("/approvals/{approval_id}")
def approval_detail(approval_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return approvals.approval_to_dict(_approval_or_404(db, approval_id))


@router.post("/approvals/{approval_id}/approve")
def approval_approve(approval_id: str, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    _approval_or_404(db, approval_id)
    try:
        a = approvals.approve_approval(db, approval_id, user)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.post("/approvals/{approval_id}/reject")
def approval_reject(approval_id: str, body: ApprovalRejectRequest, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    try:
        a = approvals.reject_approval(db, approval_id, user, body.note)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


@router.put("/approvals/{approval_id}")
def approval_edit(approval_id: str, body: ApprovalEditRequest, db: Session = Depends(get_db), user: models.User = Depends(require_planner)):
    new_values: Dict[str, Any] = {}
    if body.changes is not None:
        new_values["changes"] = body.changes
    if body.values is not None:
        new_values["values"] = body.values
    if not new_values:
        raise HTTPException(status_code=400, detail="Provide edited changes or values.")
    try:
        a = approvals.edit_approval(db, approval_id, user, new_values)
    except approvals.ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return approvals.approval_to_dict(a)


# ---------------------------------------------------------------------------
# Audit, settings, chat
# ---------------------------------------------------------------------------

@router.get("/audit")
def audit_list(action: Optional[str] = None, status: Optional[str] = None, limit: int = Query(default=150, ge=1, le=500),
               db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    stmt = select(models.AuditLog).order_by(models.AuditLog.created_at.desc()).limit(limit)
    if action and action != "all":
        stmt = stmt.where(models.AuditLog.action == action)
    if status and status != "all":
        stmt = stmt.where(models.AuditLog.status == status)
    rows = db.scalars(stmt).all()
    return {"items": [audit_to_dict(r) for r in rows]}


@router.get("/settings")
def settings_get(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    sap = get_sap_status(db)
    active_ai = settings.active_ai_provider
    if active_ai == "openai":
        model = settings.openai_model
    elif active_ai == "anthropic":
        model = settings.anthropic_model
    else:
        model = "Built-in intent engine (no LLM key needed)"
    return {
        "planning_rules": get_rules(db),
        "sap": sap,
        "ai": {
            "requested_provider": settings.ai_provider,
            "active_provider": active_ai,
            "llm_configured": active_ai in {"openai", "anthropic"},
            "model": model,
            "fallback": "Built-in intent engine",
            "openai_key_set": bool(settings.openai_api_key),
            "anthropic_key_set": bool(settings.anthropic_api_key),
        },
        "app": {"name": settings.app_name, "env": settings.app_env, "database": "postgresql" if not settings.is_sqlite else "sqlite",
                "require_approval_for_writes": True, "version": "1.0.0"},
        "demo": ({"users": [], "demo_password": "Demo accounts are disabled in production."}
                 if settings.is_production else
                 {"users": [{"email": "admin@demo.local", "role": "admin"}, {"email": "planner@demo.local", "role": "planner"}],
                  "demo_password": "Demo@1234 / Planner@1234"}),
    }


@router.put("/settings/planning-rules")
def settings_update_rules(payload: Dict[str, Any], db: Session = Depends(get_db), user: models.User = Depends(require_admin)):
    allowed = {"risk_window_days", "completion_threshold_pct", "default_daily_capacity", "line_capacity", "working_days",
               "on_hold_markers", "completed_markers", "in_progress_markers", "shifts"}
    unknown = [k for k in payload if k not in allowed]
    if unknown:
        raise HTTPException(status_code=400, detail="Unknown planning rule field(s): " + ", ".join(unknown))
    current = merge_rules(get_rules(db))
    new = dict(current)
    try:
        if "risk_window_days" in payload:
            v = int(payload["risk_window_days"])
            if v < 0 or v > 30:
                raise ValueError("risk_window_days must be between 0 and 30.")
            new["risk_window_days"] = v
        if "completion_threshold_pct" in payload:
            v = float(payload["completion_threshold_pct"])
            if not math.isfinite(v) or v < 50 or v > 150:
                raise ValueError("completion_threshold_pct must be a number between 50 and 150.")
            new["completion_threshold_pct"] = v
        if "default_daily_capacity" in payload:
            v = float(payload["default_daily_capacity"])
            if not math.isfinite(v) or v < 0 or v > 10_000_000:
                raise ValueError("default_daily_capacity must be finite and zero or positive.")
            new["default_daily_capacity"] = v
        if "line_capacity" in payload:
            raw = payload["line_capacity"]
            if not isinstance(raw, dict) or len(raw) > 50:
                raise ValueError("line_capacity must be an object with at most 50 lines.")
            cleaned = {}
            for k, val in raw.items():
                key = str(k).strip()
                if not key or len(key) > 60:
                    raise ValueError("Line names must be 1-60 characters.")
                num = float(val)
                if not math.isfinite(num) or num < 0 or num > 10_000_000:
                    raise ValueError("Line capacity must be finite and zero or positive.")
                cleaned[key] = num
            new["line_capacity"] = cleaned
        if "working_days" in payload:
            raw = payload["working_days"]
            if not isinstance(raw, list) or not raw:
                raise ValueError("working_days must be a non-empty list (0=Monday ... 6=Sunday).")
            days = sorted({int(d) for d in raw})
            if any(d < 0 or d > 6 for d in days):
                raise ValueError("working_days values must be between 0 and 6.")
            new["working_days"] = days
        for marker_key in ("on_hold_markers", "completed_markers", "in_progress_markers"):
            if marker_key in payload:
                raw = payload[marker_key]
                if isinstance(raw, str):
                    raw = [x.strip() for x in raw.split(",")]
                if not isinstance(raw, list) or not raw or len(raw) > 30:
                    raise ValueError(f"{marker_key} must be a non-empty list of up to 30 items.")
                new[marker_key] = [str(x).strip().upper() for x in raw if str(x).strip()]
                if not new[marker_key]:
                    raise ValueError(f"{marker_key} must contain at least one marker.")
        if "shifts" in payload:
            raw = payload["shifts"]
            if not isinstance(raw, list) or not raw or len(raw) > 6:
                raise ValueError("shifts must be a list of 1 to 6 shift definitions.")
            cleaned_shifts = []
            seen_names = set()
            for item in raw:
                if not isinstance(item, dict):
                    raise ValueError("Each shift must have a name and share_pct.")
                name = str(item.get("name") or "").strip()
                if not name or len(name) > 40:
                    raise ValueError("Shift names must be 1-40 characters.")
                if name.lower() in seen_names:
                    raise ValueError(f"Shift name '{name}' appears more than once.")
                seen_names.add(name.lower())
                share = float(item.get("share_pct"))
                if not math.isfinite(share) or share <= 0 or share > 100:
                    raise ValueError("Shift share_pct must be a finite number above 0 and up to 100.")
                cleaned_shifts.append({"name": name, "share_pct": round(share, 4)})
            total_share = sum(s["share_pct"] for s in cleaned_shifts)
            if abs(total_share - 100.0) > 0.01:
                raise ValueError(f"Shift shares must add up to 100%. Current total is {total_share:g}%.")
            new["shifts"] = cleaned_shifts
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid planning rule: {exc}")
    rules = set_rules(db, new, user.email)
    log_action(db, "settings_updated", user_id=user.id, user_email=user.email, entity_type="planning_rules", entity_id="planning_rules",
               details={"planning_rules": rules})
    return {"planning_rules": rules}


@router.post("/chat")
def chat(body: ChatRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    message = body.message or ""
    if len(message) > 4000:
        raise HTTPException(status_code=400, detail="Message is too long. Use 4000 characters or fewer.")
    if body.attachment_file_id:
        attachment = xls.get_file(db, body.attachment_file_id)
        if not attachment:
            raise HTTPException(status_code=404, detail="The attached workbook was not found.")
    if not message.strip() and not body.attachment_file_id:
        raise HTTPException(status_code=400, detail="Type a command or attach a file.")
    try:
        return orchestrator.process_chat(db, user, message, body.conversation_id, body.attachment_file_id)
    except Exception:
        # Keep internal details (SQL, paths, provider errors) in the server log, not in the API reply.
        logger.exception("Chat request failed for user %s", user.email)
        db.rollback()
        raise HTTPException(status_code=500, detail="The chat request failed on the server. Check the server log and try again.")


@router.get("/chat/conversations")
def chat_conversations(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return {"items": orchestrator.list_conversations(db, user.id)}


@router.get("/chat/conversations/{conversation_id}")
def chat_conversation(conversation_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    conv = orchestrator.get_conversation(db, user.id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    return conv
