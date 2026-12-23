"""Internal tools for the single AI Production Planner agent, plus the built-in intent router.

The built-in router works without an API key. When an LLM is configured, the LLM chooses the same tools.
Write tools only create approval proposals. They never modify SAP or workbook data directly.
"""
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..sap.sap_connection import SAPError, SAPNotConfigured, get_adapter, get_sap_status
from ..sap.sap_materials import materials_for_orders
from ..sap.sap_operations import operation_status_counts
from ..sap.sap_orders import get_last_completed_operation, get_next_pending_operation
from ..services import approvals_service as approvals
from ..services import excel_engine as xe
from ..services import excel_service as xls
from ..services import insights_service as insights
from ..services import planning_engine as pe
from ..services import report_service as reports
from ..services.audit_service import log_action
from ..services.audit_service import iso_utc
from ..services.planner_service import (all_operations, all_records, get_order_detail, get_order_row, get_rules,
                                        list_orders as svc_list_orders)
from ..services.sync_service import sync_sap

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    db: Session
    user: models.User
    today: date = field(default_factory=date.today)
    file_id_hint: Optional[str] = None
    order_hint: Optional[str] = None


# ---------------------------------------------------------------------------
# Block helpers
# ---------------------------------------------------------------------------

def table(title: str, columns: List[Dict[str, str]], rows: List[Dict[str, Any]], empty_text: str = "No records found.",
          total: Optional[int] = None) -> Dict[str, Any]:
    return {"type": "table", "title": title, "columns": columns, "rows": rows, "empty_text": empty_text,
            "total": total if total is not None else len(rows)}


def kpis(title: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "kpis", "title": title, "items": items}


def note(text: str, tone: str = "info", title: Optional[str] = None) -> Dict[str, Any]:
    return {"type": "note", "tone": tone, "title": title, "text": text}


def approval_block(a: models.ApprovalRequest) -> Dict[str, Any]:
    return {"type": "approval", "approval": approvals.approval_to_dict(a)}


def download_block(title: str, filename: str, url: str, description: str = "") -> Dict[str, Any]:
    return {"type": "download", "title": title, "filename": filename, "url": url, "description": description}


def kpi(label: str, value: Any, tone: str = "neutral", hint: Optional[str] = None) -> Dict[str, Any]:
    item = {"label": label, "value": value, "tone": tone}
    if hint:
        item["hint"] = hint
    return item


def num(value: Any) -> str:
    try:
        f = float(value)
        return f"{f:,.0f}" if abs(f - round(f)) < 1e-9 else f"{f:,.2f}"
    except (TypeError, ValueError):
        return str(value)


ORDER_COLS = [
    {"key": "order_number", "label": "Order"}, {"key": "description", "label": "Description"},
    {"key": "production_line", "label": "Line"}, {"key": "due_date", "label": "Due"},
    {"key": "status", "label": "Status"}, {"key": "planned_quantity", "label": "Planned", "align": "right"},
    {"key": "actual_quantity", "label": "Actual", "align": "right"},
    {"key": "pending_quantity", "label": "Pending", "align": "right"},
    {"key": "achievement_pct", "label": "Ach. %", "align": "right"},
]
OP_COLS = [
    {"key": "order_number", "label": "Order"}, {"key": "operation_number", "label": "Op"},
    {"key": "description", "label": "Operation description"}, {"key": "work_center", "label": "Work center"},
    {"key": "status", "label": "Status"}, {"key": "planned_qty", "label": "Planned", "align": "right"},
    {"key": "actual_qty", "label": "Actual", "align": "right"}, {"key": "pending_qty", "label": "Pending", "align": "right"},
]
PRIORITY_COLS = [
    {"key": "order_number", "label": "Order"}, {"key": "description", "label": "Description"},
    {"key": "production_line", "label": "Line"}, {"key": "due_date", "label": "Due"},
    {"key": "status", "label": "Status"}, {"key": "pending_quantity", "label": "Pending", "align": "right"},
    {"key": "delayed_days", "label": "Delay days", "align": "right"},
    {"key": "priority_score", "label": "Priority", "align": "right"},
]
EXCEL_ORDER_FIELDS = ["order_number", "material_number", "description", "planned_quantity", "actual_quantity",
                      "pending_quantity", "unit_price", "revenue", "due_date", "start_date", "operation_number",
                      "operation_description", "operation_status", "production_line", "work_center", "remarks"]


ERROR = "error"


class ToolError(Exception):
    pass


# ---------------------------------------------------------------------------
# SAP tools
# ---------------------------------------------------------------------------

def tool_sync_sap_orders(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    try:
        res = sync_sap(ctx.db, ctx.user.id, ctx.user.email)
    except SAPNotConfigured as exc:
        return {"ok": False, "message": "SAP Live Mode is not configured. Missing: " + ", ".join(exc.missing),
                "blocks": [note("SAP Live Mode is not configured, so no orders were fetched. Missing server settings: " +
                                ", ".join(exc.missing) + ". Add them to backend/.env and restart the backend. "
                                "No demo data was substituted.", "warning", "SAP not connected")]}
    except SAPError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), ERROR, "SAP sync failed")]}
    rows = svc_list_orders(ctx.db, status="pending", sort="priority", limit=10)
    tone = "demo" if res.get("demo") else "success"
    title = "SAP Demo Mode" if res.get("demo") else "SAP Live Mode"
    blocks = [note(res["message"], tone, title)]
    blocks.append(table("Priority orders after sync", ORDER_COLS, rows, "No open production orders."))
    return {"ok": True, "message": res["message"], "blocks": blocks, "summary": res}


def tool_list_orders(ctx: ToolContext, status: str = "open", search: Optional[str] = None, sort: str = "priority",
                     limit: int = 25, **kwargs) -> Dict[str, Any]:
    limit = max(1, min(int(limit or 25), 100))
    status = (status or "open").lower().replace(" ", "_")
    rows = svc_list_orders(ctx.db, status=status, search=search, sort=sort, limit=limit)
    label = {"open": "open", "pending": "pending", "completed": "completed", "delayed": "delayed",
             "in_progress": "in-progress", "not_started": "not-started", "on_hold": "on-hold", "at_risk": "at-risk",
             "all": "", "in progress": "in-progress"}.get(status, status.replace("_", " "))
    title = {"open": "Open production orders", "pending": "Pending production orders",
             "completed": "Completed production orders", "delayed": "Delayed production orders",
             "in_progress": "In-progress production orders", "at_risk": "Orders at risk",
             "all": "All production orders"}.get(status, f"Production orders: {label}")
    if not rows:
        return {"ok": True, "message": f"No {label + ' ' if label else ''}production orders found.",
                "blocks": [note(f"No {label + ' ' if label else ''}production orders match.", "info")]}
    blocks = [table(title, ORDER_COLS, rows)]
    msg = f"Found {len(rows)} {label + ' ' if label else ''}production order(s)."
    if status in {"open", "pending"}:
        pending_qty = sum(r["pending_quantity"] for r in rows)
        msg += f" Total pending quantity is {num(pending_qty)}."
    return {"ok": True, "message": msg, "blocks": blocks}


def _ensure_order(ctx: ToolContext, order_number: Optional[str]) -> Optional[str]:
    if order_number:
        return str(order_number).strip()
    return ctx.order_hint


def tool_get_order_details(ctx: ToolContext, order_number: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    order_no = _ensure_order(ctx, order_number)
    if not order_no:
        return {"ok": False, "message": "Please give the production order number.", "blocks": [note("Which production order? Example: 'Show details of order 10000401'.", "info")]}
    order = get_order_detail(ctx.db, order_no)
    if not order:
        return {"ok": False, "message": f"Production order {order_no} was not found.", "blocks": [note(f"Production order {order_no} was not found in the planner data.", "warning")]}
    ctx.order_hint = order["order_number"]
    mat = order.get("material") or {}
    mat_text = "Material data is not available." if not order.get("planned_quantity") and not mat else (
        f"Material: {mat.get('status', 'n/a')}" + (f" (available {num(mat.get('available_qty', 0))} of {num(mat.get('required_qty', 0))}; source: {mat.get('source', 'n/a')})" if mat.get("confirmed") else " (unconfirmed or unavailable)"))
    blocks = [
        kpis(f"Order {order['order_number']}", [
            kpi("Planned", num(order["planned_quantity"])), kpi("Actual", num(order["actual_quantity"]), "green"),
            kpi("Pending", num(order["pending_quantity"]), "amber"), kpi("Achievement", f"{order['achievement_pct'] or 0:.1f}%"),
            kpi("Status", order["status"], "red" if order["delayed_days"] > 0 else ("green" if order["status"] == "Completed" else "navy")),
        ]),
        note(f"{order['description']} | Material {order['material_number']} | Line {order['production_line'] or '-'} | "
             f"Work center {order['work_center'] or '-'} | Start {order['start_date'] or '-'} | Due {order['due_date'] or '-'} | "
             f"Delay {order['delayed_days']} day(s) | {mat_text}." +
             (f" Data issues: {'; '.join(order['data_issues'])}." if order.get("data_issues") else ""), "info", "Order summary"),
        table("Operations", OP_COLS, order.get("operations", []), "No operations found for this order."),
    ]
    msg = (f"Order {order['order_number']} - {order['description']}: {order['status']}. Planned {num(order['planned_quantity'])}, "
           f"actual {num(order['actual_quantity'])}, pending {num(order['pending_quantity'])}.")
    if order["delayed_days"] > 0:
        msg += f" It is overdue by {order['delayed_days']} day(s)."
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_get_operation_status(ctx: ToolContext, order_number: Optional[str] = None, status: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    order_no = str(order_number).strip() if order_number else None
    if order_no:
        ctx.order_hint = order_no
    rows = all_operations(ctx.db, order_number=order_no, status=status)
    if order_no and not rows:
        return {"ok": False, "message": f"No operations found for order {order_no}.", "blocks": [note(f"No operations found for order {order_no}.", "warning")]}
    counts = operation_status_counts(rows)
    blocks = [kpis("Operation status", [
        kpi("Total", len(rows)), kpi("Completed", counts.get("Completed", 0), "green"),
        kpi("In progress", counts.get("In Progress", 0), "navy"), kpi("Pending", counts.get("Pending", 0), "amber"),
        kpi("On hold", counts.get("On Hold", 0), "red"),
    ])]
    shown = rows[:80]
    blocks.append(table("Operation-wise status" + (f" - order {order_no}" if order_no else ""), OP_COLS, shown,
                        "No operations found.", total=len(rows)))
    msg = f"{len(rows)} operation(s): {counts.get('Completed', 0)} completed, {counts.get('In Progress', 0)} in progress, {counts.get('Pending', 0)} pending, {counts.get('On Hold', 0)} on hold."
    if len(rows) > len(shown):
        msg += f" Showing the first {len(shown)} rows."
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_last_completed_operations(ctx: ToolContext, order_number: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    ops = all_operations(ctx.db, order_number=str(order_number) if order_number else None)
    orders = svc_list_orders(ctx.db, search=str(order_number) if order_number else None, sort="order_number")
    last = get_last_completed_operation(ops)
    rows = []
    for o in orders:
        item = last.get(o["order_number"])
        rows.append({"order_number": o["order_number"], "description": o["description"],
                     "operation_number": item["operation_number"] if item else "-",
                     "operation_description": item["description"] if item else "No completed operation",
                     "work_center": item["work_center"] if item else "-"})
    cols = [{"key": "order_number", "label": "Order"}, {"key": "description", "label": "Order description"},
            {"key": "operation_number", "label": "Last completed op"}, {"key": "operation_description", "label": "Operation description"},
            {"key": "work_center", "label": "Work center"}]
    done = sum(1 for r in rows if r["operation_number"] != "-")
    return {"ok": True, "message": f"{done} of {len(rows)} order(s) have at least one completed operation.",
            "blocks": [table("Last completed operation per order", cols, rows, "No orders found.", total=len(rows))]}


def tool_next_pending_operations(ctx: ToolContext, order_number: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    ops = all_operations(ctx.db, order_number=str(order_number) if order_number else None)
    orders = svc_list_orders(ctx.db, search=str(order_number) if order_number else None, sort="order_number")
    nxt = get_next_pending_operation(ops)
    rows = []
    for o in orders:
        item = nxt.get(o["order_number"])
        if o["status"] == "Completed" or not item:
            rows.append({"order_number": o["order_number"], "order_status": o["status"], "operation_number": "-",
                         "operation_description": "No pending operation (order complete)" if o["status"] == "Completed" else "No operation data",
                         "operation_status": "-", "work_center": "-"})
        else:
            rows.append({"order_number": o["order_number"], "order_status": o["status"],
                         "operation_number": item["operation_number"], "operation_description": item["description"],
                         "operation_status": item["status"], "work_center": item["work_center"]})
    cols = [{"key": "order_number", "label": "Order"}, {"key": "order_status", "label": "Order status"},
            {"key": "operation_number", "label": "Next pending op"}, {"key": "operation_description", "label": "Operation description"},
            {"key": "operation_status", "label": "Op status"}, {"key": "work_center", "label": "Work center"}]
    open_count = sum(1 for r in rows if r["operation_number"] != "-")
    return {"ok": True, "message": f"{open_count} open order(s) have a next pending operation. Completed orders are marked.",
            "blocks": [table("Next pending operation per order", cols, rows, "No orders found.", total=len(rows))]}


def tool_compare_plan_actual(ctx: ToolContext, order_number: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    orders = svc_list_orders(ctx.db, search=str(order_number) if order_number else None, sort="due_date")
    if not orders:
        return {"ok": False, "message": "No production orders found for that filter.", "blocks": [note("No matching production orders.", "warning")]}
    summary = pe.summarize_orders(orders)
    cols = [{"key": "order_number", "label": "Order"}, {"key": "status", "label": "Status"},
            {"key": "planned_quantity", "label": "Planned", "align": "right"}, {"key": "actual_quantity", "label": "Actual", "align": "right"},
            {"key": "pending_quantity", "label": "Pending", "align": "right"}, {"key": "achievement_pct", "label": "Ach. %", "align": "right"},
            {"key": "variance", "label": "Variance", "align": "right"}]
    blocks = [
        kpis("Planned vs actual", [kpi("Planned", num(summary["planned_quantity"])), kpi("Actual", num(summary["actual_quantity"]), "green"),
                                    kpi("Pending", num(summary["pending_quantity"]), "amber"),
                                    kpi("Achievement", f"{summary['achievement_pct']:.1f}%", "navy")]),
        table("Planned vs actual by order", cols, orders, "No orders."),
    ]
    return {"ok": True, "message": f"Planned {num(summary['planned_quantity'])}, actual {num(summary['actual_quantity'])}, "
                                   f"pending {num(summary['pending_quantity'])}, achievement {summary['achievement_pct']:.1f}%.", "blocks": blocks}


def tool_material_availability(ctx: ToolContext, order_number: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    adapter = get_adapter(ctx.db)
    orders = svc_list_orders(ctx.db, search=str(order_number) if order_number else None, sort="due_date")
    if order_number and not orders:
        return {"ok": False, "message": f"Order {order_number} was not found.", "blocks": [note(f"Order {order_number} was not found.", "warning")]}
    rows = []
    if adapter.mode == "demo":
        for o in orders:
            if o["status"] == "Completed":
                continue
            mat = o.get("material") or {}
            if not mat:
                continue
            rows.append({"order_number": o["order_number"], "material_number": o["material_number"],
                         "description": o["description"], "available_qty": mat.get("available_qty", 0),
                         "required_qty": mat.get("required_qty", o["planned_quantity"]),
                         "shortage_qty": mat.get("shortage_qty", 0), "status": mat.get("status", "Unknown"),
                         "source": mat.get("source", "SAP demo dataset"), "confirmed": bool(mat.get("confirmed"))})
        note_block = note("SAP Demo Mode: these material quantities are synthetic sample data, not live SAP stock.", "demo", "Demo data")
    else:
        order_nos = [o["order_number"] for o in orders]
        material_nos = [o["material_number"] for o in orders if o.get("material_number")]
        res = materials_for_orders(order_nos, adapter, material_nos)
        if not res.get("available"):
            return {"ok": False, "message": res.get("message", "Material availability is not available."),
                    "blocks": [note(res.get("message", "Material availability is not available from SAP."), "warning", "Material data unavailable")]}
        mats = res.get("materials", {})
        for o in orders:
            if o["status"] == "Completed":
                continue
            mat = mats.get(o["material_number"]) or mats.get(o["order_number"]) or {}
            pending = max(o["planned_quantity"] - o["actual_quantity"], 0.0)
            avail = pe.safe_float(mat.get("available_qty"))
            status = "Available" if avail >= pending else "Shortage"
            rows.append({"order_number": o["order_number"], "material_number": o["material_number"],
                         "description": o["description"], "available_qty": avail, "required_qty": pending,
                         "shortage_qty": round(max(pending - avail, 0.0), 2), "status": mat.get("status") or status,
                         "source": res.get("source", "SAP live material API"), "confirmed": True})
        note_block = note(f"Material data source: {res.get('source', 'SAP live')}.", "info")
        if not rows and not mats:
            return {"ok": False, "message": "SAP returned no material records for these orders.", "blocks": [note("SAP returned no material records for these orders.", "warning")]}
    cols = [{"key": "order_number", "label": "Order"}, {"key": "material_number", "label": "Material"},
            {"key": "description", "label": "Description"}, {"key": "required_qty", "label": "Required", "align": "right"},
            {"key": "available_qty", "label": "Available", "align": "right"}, {"key": "shortage_qty", "label": "Shortage", "align": "right"},
            {"key": "status", "label": "Status"}, {"key": "source", "label": "Source"}]
    shortages = [r for r in rows if str(r["status"]).lower() == "shortage"]
    msg = f"{len(rows)} open order(s) checked; {len(shortages)} confirmed shortage(s)." if adapter.mode == "live" else \
          f"SAP Demo Mode: {len(rows)} open order(s) checked; {len(shortages)} synthetic shortage(s) confirmed in the demo data."
    return {"ok": True, "message": msg, "blocks": [note_block, table("Material availability", cols, rows, "No open orders with material data.")]}


def _normalize_change_keys(kind: str, changes: Any) -> Dict[str, Any]:
    if isinstance(changes, str):
        try:
            changes = json.loads(changes)
        except json.JSONDecodeError:
            raise ToolError("Changes must be a JSON object of field names and new values.")
    if not isinstance(changes, dict):
        raise ToolError("Changes must be an object of field names and new values.")
    out: Dict[str, Any] = {}
    for raw_key, value in changes.items():
        key = re.sub(r"[^a-z0-9]+", "_", str(raw_key).strip().lower()).strip("_")
        if kind == "order":
            key = {"actual": "actual_quantity", "actual_qty": "actual_quantity", "actual_quantity": "actual_quantity",
                   "planned": "planned_quantity", "planned_qty": "planned_quantity",
                   "due": "due_date", "delivery_date": "due_date", "due_date": "due_date", "start": "start_date",
                   "start_date": "start_date", "remark": "remarks", "remarks": "remarks", "notes": "remarks",
                   "note": "remarks", "status": "raw_status", "raw_status": "raw_status",
                   "description": "description", "desc": "description"}.get(key, key)
        elif kind == "operation":
            key = {"actual": "actual_qty", "actual_qty": "actual_qty", "actual_quantity": "actual_qty",
                   "quantity": "actual_qty", "qty": "actual_qty", "status": "status", "operation_status": "status",
                   "description": "description", "operation_description": "description",
                   "work_center": "work_center", "workcenter": "work_center"}.get(key, key)
        out[key] = value
    return out


def _approval_result(a: models.ApprovalRequest, prefix: str = "I prepared a proposal") -> Dict[str, Any]:
    diff = ", ".join(f"{d['field']}: {d['before'] or '(empty)'} -> {d['after']}" for d in approvals.approval_to_dict(a)["diff"])
    msg = f"{prefix}: {a.title}. {diff}. It is waiting for your approval. Nothing has been changed yet."
    return {"ok": True, "message": msg, "blocks": [approval_block(a)], "approval_id": a.id}


def tool_propose_sap_order_update(ctx: ToolContext, order_number: str, changes: Any, **kwargs) -> Dict[str, Any]:
    clean = _normalize_change_keys("order", changes)
    order = get_order_row(ctx.db, order_number)
    if not order:
        return {"ok": False, "message": f"Production order {order_number} was not found.", "blocks": [note(f"Production order {order_number} was not found.", "warning")]}
    try:
        a = approvals.propose_sap_order_update(ctx.db, ctx.user, order.order_number, clean)
    except (approvals.ApprovalError, SAPError) as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    ctx.order_hint = order.order_number
    return _approval_result(a, "I prepared a SAP production order update proposal")


def tool_propose_sap_operation_update(ctx: ToolContext, order_number: str, operation_number: str, changes: Any, **kwargs) -> Dict[str, Any]:
    clean = _normalize_change_keys("operation", changes)
    try:
        a = approvals.propose_sap_operation_update(ctx.db, ctx.user, str(order_number).strip(), str(operation_number).strip(), clean)
    except (approvals.ApprovalError, SAPError) as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    ctx.order_hint = str(order_number).strip()
    return _approval_result(a, "I prepared a SAP operation update proposal")


def tool_list_approvals(ctx: ToolContext, status: str = "pending", **kwargs) -> Dict[str, Any]:
    rows = approvals.list_approvals(ctx.db, status=status, limit=50)
    cols = [{"key": "title", "label": "Proposal"}, {"key": "action_type", "label": "Type"}, {"key": "target_name", "label": "Target"},
            {"key": "status", "label": "Status"}, {"key": "created_at", "label": "Created"}]
    if not rows:
        return {"ok": True, "message": f"No {status} approval requests.", "blocks": [note(f"No {status} approval requests.", "info")]}
    return {"ok": True, "message": f"{len(rows)} {status} approval request(s). Open the Approval Center to approve, reject or edit them.",
            "blocks": [table(f"Approval requests ({status})", cols, rows)]}


# ---------------------------------------------------------------------------
# Excel tools
# ---------------------------------------------------------------------------

def _resolve(ctx: ToolContext, file_id: Optional[str] = None) -> Optional[models.UploadedFile]:
    f = xls.resolve_file(ctx.db, file_id=file_id or ctx.file_id_hint)
    if f:
        ctx.file_id_hint = f.id
    return f


def _mapped_fields(mapping: Dict[str, Optional[str]]) -> List[Tuple[int, str]]:
    return sorted([(int(i), k) for i, k in (mapping or {}).items() if k in xe.FIELDS], key=lambda x: x[0])


def _excel_preview_table(preview: Dict[str, Any], title: str, limit: int = 25) -> Dict[str, Any]:
    mapped = _mapped_fields(preview.get("mapping") or {})
    if mapped:
        columns = [{"key": "_row", "label": "Row"}]
        for _, k in mapped:
            col = {"key": k, "label": xe.CANONICAL_LABELS[k]}
            if k in xe.NUMBER_FIELDS:
                col["align"] = "right"
            columns.append(col)
        rows = []
        for r in preview["rows"][:limit]:
            item = {"_row": r["row_number"]}
            item.update({k: r["values"].get(k) for _, k in mapped})
            rows.append(item)
    else:
        cols_meta = preview["columns"][:6]
        columns = [{"key": "_row", "label": "Row"}] + [{"key": f"c{c['index']}", "label": c["header"]} for c in cols_meta]
        rows = []
        for r in preview["rows"][:limit]:
            item = {"_row": r["row_number"]}
            for c in cols_meta:
                item[f"c{c['index']}"] = r["cells"].get(str(c["index"]))
            rows.append(item)
    return table(title, columns, rows, "This sheet has no data rows.", total=preview["row_count"])


def _excel_ctx_note(file: models.UploadedFile, preview: Dict[str, Any]) -> Dict[str, Any]:
    mapped = [xe.CANONICAL_LABELS.get(k, k) for k in (preview.get("mapping") or {}).values() if k]
    unmapped = len([v for v in (preview.get("mapping") or {}).values() if not v])
    return note(f"File: {file.filename} | Sheet: {preview['sheet_name']} | Version {file.current_version} | "
                f"{preview['row_count']} data row(s) | Mapped fields: {', '.join(mapped) if mapped else 'none'}"
                + (f" | {unmapped} unmapped column(s)" if unmapped else ""), "info")


def tool_excel_list_files(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    files = xls.list_files(ctx.db)
    if not files:
        return {"ok": True, "message": "The Excel workspace is empty. Upload a workbook with the paperclip or ask me to create a new tracking workbook.",
                "blocks": [note("No workbooks in the Excel workspace yet.", "info")]}
    cols = [{"key": "filename", "label": "File"}, {"key": "active_sheet", "label": "Sheet"}, {"key": "row_count", "label": "Rows", "align": "right"},
            {"key": "current_version", "label": "Version", "align": "right"}, {"key": "updated_at", "label": "Updated"}]
    rows = [{**xls.file_to_dict(f)} for f in files]
    return {"ok": True, "message": f"{len(files)} workbook(s) in the Excel workspace.", "blocks": [table("Excel workspace files", cols, rows)]}


def tool_excel_read(ctx: ToolContext, file_id: Optional[str] = None, name_query: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace. Upload a file with the paperclip, or ask me to create a new tracking workbook.",
                "blocks": [note("No workbook found. Use the paperclip in the chat input, or open Excel Workspace and upload a file.", "warning")]}
    detail = xls.file_detail(ctx.db, file, preview_limit=25)
    if detail.get("preview_error") or not detail.get("preview"):
        return {"ok": False, "message": detail.get("preview_error") or "The workbook could not be read.",
                "blocks": [note(detail.get("preview_error") or "The workbook could not be read.", ERROR)]}
    preview = detail["preview"]
    blocks = [_excel_ctx_note(file, preview), _excel_preview_table(preview, f"{file.filename} - {preview['sheet_name']}")]
    msg = f"Read {file.filename} (sheet '{preview['sheet_name']}', version {file.current_version}, {preview['row_count']} rows)."
    if preview.get("truncated"):
        msg += " The table shows the first 25 rows."
    return {"ok": True, "message": msg, "blocks": blocks}


def _load_analysis(ctx: ToolContext, file_id: Optional[str] = None) -> Tuple[Optional[models.UploadedFile], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    file = _resolve(ctx, file_id)
    if not file:
        return None, None, {"ok": False, "message": "No workbook is in the Excel workspace. Upload a file first.",
                            "blocks": [note("No workbook found. Upload a file in Excel Workspace or with the chat paperclip.", "warning")]}
    try:
        analysis = xls.analyze_file(ctx.db, file, ctx.today)
    except xls.ExcelServiceError as exc:
        return file, None, {"ok": False, "message": str(exc), "blocks": [note(str(exc), ERROR)]}
    return file, analysis, None


def _analysis_kpis(analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
    s = analysis["summary"]
    items = [kpi("Rows", s["total_orders"]), kpi("Completed", s["completed_orders"], "green"),
             kpi("Open / pending", s["pending_orders"], "amber"), kpi("Delayed", s["delayed_orders"], "red"),
             kpi("Planned", num(s["planned_quantity"])), kpi("Actual", num(s["actual_quantity"]), "green"),
             kpi("Pending qty", num(s["pending_quantity"]), "amber"), kpi("Achievement", f"{s['achievement_pct']:.1f}%", "navy")]
    if s.get("total_revenue"):
        items.append(kpi("Revenue", num(s["total_revenue"]), "green"))
    return items


def tool_excel_analyze(ctx: ToolContext, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file, analysis, err = _load_analysis(ctx, file_id)
    if err:
        return err
    s = analysis["summary"]
    cols = [{"key": "_row", "label": "Row"}, {"key": "order_number", "label": "Order"}, {"key": "status", "label": "Status"},
            {"key": "planned_quantity", "label": "Planned", "align": "right"}, {"key": "actual_quantity", "label": "Actual", "align": "right"},
            {"key": "pending_quantity", "label": "Pending", "align": "right"},
            {"key": "achievement_pct", "label": "Ach. %", "align": "right"}, {"key": "revenue", "label": "Revenue", "align": "right"},
            {"key": "due_date", "label": "Due"}]
    blocks = [note(f"Analysis of {file.filename}, sheet '{analysis['sheet_name']}'. Calculations use the mapped columns.", "info"),
              kpis(f"Workbook summary - {file.filename}", _analysis_kpis(analysis)),
              table("Workbook rows with pending quantity", cols, [{**r, "_row": r.get("row_number")} for r in analysis["rows"] if (r.get("pending_quantity") or 0) > 0][:50],
                    "No rows with a pending quantity."),
              table("Pivot summary by production line", [
                  {"key": "line", "label": "Line"}, {"key": "orders", "label": "Rows", "align": "right"},
                  {"key": "planned", "label": "Planned", "align": "right"}, {"key": "actual", "label": "Actual", "align": "right"},
                  {"key": "pending", "label": "Pending", "align": "right"}, {"key": "revenue", "label": "Revenue", "align": "right"},
                  {"key": "achievement_pct", "label": "Ach. %", "align": "right"}],
                  analysis["by_line"], "No production line column is mapped.")]
    msg = (f"{file.filename}: {s['total_orders']} rows, planned {num(s['planned_quantity'])}, actual {num(s['actual_quantity'])}, "
           f"pending {num(s['pending_quantity'])}, achievement {s['achievement_pct']:.1f}%.")
    if s.get("total_revenue"):
        msg += f" Total revenue is {num(s['total_revenue'])}."
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_excel_revenue(ctx: ToolContext, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file, analysis, err = _load_analysis(ctx, file_id)
    if err:
        return err
    s = analysis["summary"]
    mapped = set((file.mapping_json or {}).values())
    if not ({"unit_price", "revenue"} & mapped) or not s.get("total_revenue"):
        msg = (f"No revenue values were calculated for {file.filename}. Map a Unit Price column (revenue = actual quantity x unit price) "
               f"or a Revenue column, then try again.")
        return {"ok": True, "message": msg, "blocks": [note(msg, "warning", "Revenue data not available")]}
    rows = [{**r, "_row": r.get("row_number")} for r in analysis["rows"] if (r.get("revenue") or 0) > 0]
    cols = [{"key": "_row", "label": "Row"}, {"key": "order_number", "label": "Order"}, {"key": "description", "label": "Description"},
            {"key": "actual_quantity", "label": "Actual qty", "align": "right"}, {"key": "unit_price", "label": "Unit price", "align": "right"},
            {"key": "revenue", "label": "Revenue", "align": "right"}]
    blocks = [note(f"Revenue for {file.filename}, sheet '{analysis['sheet_name']}'. Uses the mapped Revenue column when present; otherwise actual quantity x unit price.", "info"),
              kpis(f"Revenue summary - {file.filename}", [kpi("Total revenue", num(s["total_revenue"]), "green"),
                                                           kpi("Rows with revenue", s.get("rows_with_revenue", len(rows)), "navy"),
                                                           kpi("Actual quantity", num(s["actual_quantity"]), "neutral")]),
              table("Revenue by production line", [{"key": "line", "label": "Line"}, {"key": "orders", "label": "Rows", "align": "right"},
                                                     {"key": "actual", "label": "Actual qty", "align": "right"}, {"key": "revenue", "label": "Revenue", "align": "right"}],
                    analysis["by_line"], "No line data."),
              table("Revenue by row", cols, rows[:50], "No rows with revenue.", total=len(rows))]
    return {"ok": True, "message": f"Total revenue for {file.filename} is {num(s['total_revenue'])} across {len(rows)} row(s).", "blocks": blocks}


def tool_excel_pending_orders(ctx: ToolContext, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file, analysis, err = _load_analysis(ctx, file_id)
    if err:
        return err
    rows = [{**r, "_row": r.get("row_number")} for r in analysis["rows"] if (r.get("pending_quantity") or 0) > 0 and r.get("status") != "Completed"]
    if not rows:
        return {"ok": True, "message": f"No pending rows found in {file.filename} using the mapped Planned/Actual columns.",
                "blocks": [note(f"No rows with pending quantity > 0 in {file.filename}. Check the column mapping if this looks wrong.", "info")]}
    cols = [{"key": "_row", "label": "Row"}, {"key": "order_number", "label": "Order"}, {"key": "due_date", "label": "Due"},
            {"key": "status", "label": "Status"}, {"key": "planned_quantity", "label": "Planned", "align": "right"},
            {"key": "actual_quantity", "label": "Actual", "align": "right"}, {"key": "pending_quantity", "label": "Pending", "align": "right"},
            {"key": "achievement_pct", "label": "Ach. %", "align": "right"}, {"key": "delayed_days", "label": "Delay days", "align": "right"}]
    total_pending = sum(r["pending_quantity"] for r in rows)
    return {"ok": True, "message": f"{len(rows)} pending row(s) in {file.filename}; total pending quantity {num(total_pending)}. "
                                   f"Achievement for all rows: {analysis['summary']['achievement_pct']:.1f}%.",
            "blocks": [_excel_ctx_note(file, {"sheet_name": analysis["sheet_name"], "row_count": analysis["file"]["row_count"],
                                               "mapping": file.mapping_json or {}}),
                       table(f"Pending rows - {file.filename}", cols, rows[:50], "No pending rows.", total=len(rows))]}


def tool_excel_duplicates(ctx: ToolContext, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    files = xls.list_files(ctx.db)
    if files:
        file, analysis, err = _load_analysis(ctx, file_id)
        if err:
            return err
        dups = analysis["duplicates"]
        if not dups:
            return {"ok": True, "message": f"No duplicate order IDs found in {file.filename}.",
                    "blocks": [note(f"No duplicate order numbers found in the mapped Order Number column of {file.filename}.", "success")]}
        rows = [{"_row": ", ".join(str(n) for n in d.get("row_numbers", [])), "order_number": d["order_number"], "count": d["count"]} for d in dups]
        cols = [{"key": "order_number", "label": "Order number"}, {"key": "count", "label": "Occurrences", "align": "right"},
                {"key": "_row", "label": "Excel row numbers"}]
        return {"ok": True, "message": f"Found {len(dups)} duplicate order ID(s) in {file.filename}.",
                "blocks": [table(f"Duplicate order IDs - {file.filename}", cols, rows)]}
    orders = svc_list_orders(ctx.db, status="all", sort="order_number")
    dups = pe.duplicate_orders(orders)
    if not dups:
        return {"ok": True, "message": "No duplicate order IDs found in planner orders, and the Excel workspace is empty.",
                "blocks": [note("No duplicate order numbers in planner orders. Upload a workbook to check it for duplicates.", "success")]}
    return {"ok": True, "message": f"Found {len(dups)} duplicate order ID(s).",
            "blocks": [table("Duplicate order IDs", [{"key": "order_number", "label": "Order number"}, {"key": "count", "label": "Count", "align": "right"}],
                             [{"order_number": d["order_number"], "count": d["count"]} for d in dups])]}


def tool_excel_achievement(ctx: ToolContext, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file, analysis, err = _load_analysis(ctx, file_id)
    if err:
        return err
    s = analysis["summary"]
    blocks = [note(f"Source: {file.filename}, sheet '{analysis['sheet_name']}', using mapped Planned and Actual Quantity columns.", "info"),
              kpis(f"Production achievement - {file.filename}", _analysis_kpis(analysis)),
              table("Achievement by line", [{"key": "line", "label": "Line"}, {"key": "orders", "label": "Rows", "align": "right"},
                                            {"key": "planned", "label": "Planned", "align": "right"}, {"key": "actual", "label": "Actual", "align": "right"},
                                            {"key": "pending", "label": "Pending", "align": "right"}, {"key": "achievement_pct", "label": "Ach. %", "align": "right"}],
                    analysis["by_line"], "No line data.")]
    return {"ok": True, "message": f"Production achievement for {file.filename}: {s['achievement_pct']:.1f}% "
                                   f"({num(s['actual_quantity'])} actual / {num(s['planned_quantity'])} planned).", "blocks": blocks}


def tool_excel_pivot(ctx: ToolContext, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file, analysis, err = _load_analysis(ctx, file_id)
    if err:
        return err
    blocks = [note(f"Pivot-style summary of {file.filename}, sheet '{analysis['sheet_name']}'.", "info"),
              table("By production line", [{"key": "line", "label": "Line"}, {"key": "orders", "label": "Rows", "align": "right"},
                                           {"key": "planned", "label": "Planned", "align": "right"}, {"key": "actual", "label": "Actual", "align": "right"},
                                           {"key": "pending", "label": "Pending", "align": "right"}, {"key": "achievement_pct", "label": "Ach. %", "align": "right"}],
                    analysis["by_line"], "No line data."),
              table("By order status", [{"key": "status", "label": "Status"}, {"key": "count", "label": "Rows", "align": "right"}],
                    analysis["status_mix"], "No status data.")]
    return {"ok": True, "message": f"Pivot summary created for {file.filename}: {len(analysis['by_line'])} line(s), {len(analysis['status_mix'])} status group(s).", "blocks": blocks}


def tool_propose_excel_update(ctx: ToolContext, changes: Any, row_number: Optional[int] = None, order_number: Optional[str] = None,
                              file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace. Upload a tracker first.",
                "blocks": [note("No workbook found. Upload a tracker, or ask me to create a new tracking workbook.", "warning")]}
    clean = _normalize_excel_changes(changes)
    if not clean:
        return {"ok": False, "message": "Tell me which value to change. Example: 'Update row 5 actual quantity to 40 in my tracker'.",
                "blocks": [note("Which cell value should change? Example: 'Update row 5 actual quantity to 40 in my tracker'.", "info")]}
    if row_number is None:
        if not order_number:
            return {"ok": False, "message": "Give me the Excel row number or the order number to update.",
                    "blocks": [note("Which row should I update? Give a row number (for example 'row 5') or an order number.", "info")]}
        try:
            path = settings.upload_dir / file.stored_name
            preview = xe.read_preview(path, file.active_sheet, file.header_row, file.mapping_json, limit=xe.MAX_ROWS)
        except xe.ExcelEngineError as exc:
            return {"ok": False, "message": str(exc), "blocks": [note(str(exc), ERROR)]}
        matches = [r for r in preview["rows"] if str(r["values"].get("order_number") or "").strip() == str(order_number).strip()]
        if not matches:
            return {"ok": False, "message": f"Order {order_number} was not found in {file.filename}.",
                    "blocks": [note(f"Order {order_number} was not found in the mapped Order Number column of {file.filename}.", "warning")]}
        row_number = matches[0]["row_number"]
    try:
        a = approvals.propose_excel_update(ctx.db, ctx.user, file, file.active_sheet, int(row_number), clean)
    except approvals.ApprovalError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    return _approval_result(a, f"I prepared an Excel update proposal for {file.filename}")


def _normalize_excel_changes(changes: Any) -> Dict[str, Any]:
    if isinstance(changes, str):
        try:
            changes = json.loads(changes)
        except json.JSONDecodeError:
            raise ToolError("Changes must be a JSON object of field names and new values.")
    if not isinstance(changes, dict):
        raise ToolError("Changes must be an object of mapped field names and values.")
    out: Dict[str, Any] = {}
    for raw_key, value in changes.items():
        key = raw_key if raw_key in xe.FIELDS else canonical_field_from_text(str(raw_key))
        if key:
            out[key] = value
    return out


def tool_propose_excel_add_row(ctx: ToolContext, values: Any, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace. Upload a tracker or create a new tracking workbook first.",
                "blocks": [note("No workbook found.", "warning")]}
    clean = _normalize_excel_changes(values)
    if not clean:
        return {"ok": False, "message": "Give me the values for the new row, for example: 'Add order 10000500 material FG-PUMP-900 planned 100 due 2026-12-30'.",
                "blocks": [note("I need at least an order number and one value for the new row.", "info")]}
    try:
        a = approvals.propose_excel_add_row(ctx.db, ctx.user, file, file.active_sheet, clean)
    except approvals.ApprovalError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    return _approval_result(a, f"I prepared a new record proposal for {file.filename}")


def tool_propose_excel_delete_row(ctx: ToolContext, row_number: int, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace.", "blocks": [note("No workbook found.", "warning")]}
    try:
        a = approvals.propose_excel_delete_row(ctx.db, ctx.user, file, file.active_sheet, int(row_number))
    except approvals.ApprovalError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    return _approval_result(a, f"I prepared a row deletion proposal for {file.filename}")


def tool_propose_excel_sort(ctx: ToolContext, field: str = "due_date", ascending: bool = True,
                            file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace. Upload a tracker first.",
                "blocks": [note("No workbook found. Upload a tracker or ask me to create a new tracking workbook.", "warning")]}
    key = canonical_field_from_text(field) or (field if field in xe.FIELDS else None)
    if not key or key not in set((file.mapping_json or {}).values()):
        return {"ok": False, "message": f"Cannot sort by '{field}'. Map that column first. Available mapped sort fields: " +
                                        ", ".join(sorted(set(k for k in (file.mapping_json or {}).values() if k))) + ".",
                "blocks": [note(f"'{field}' is not a mapped column. Update the column mapping in Excel Workspace, then try again.", "warning")]}
    if isinstance(ascending, str):
        ascending = ascending.strip().lower() not in {"false", "desc", "descending", "no", "0"}
    try:
        a = approvals.propose_excel_sort(ctx.db, ctx.user, file, file.active_sheet, key, bool(ascending))
    except approvals.ApprovalError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    return _approval_result(a, f"I prepared a sort proposal for {file.filename}")


def tool_propose_excel_format(ctx: ToolContext, mode: str = "conditional", file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace. Upload a tracker first.",
                "blocks": [note("No workbook found. Upload a tracker or ask me to create a new tracking workbook.", "warning")]}
    mode = (mode or "conditional").lower()
    if mode in {"overdue", "highlight overdue", "overdue highlight"}:
        mode = "overdue"
    try:
        a = approvals.propose_excel_format(ctx.db, ctx.user, file, file.active_sheet, mode)
    except approvals.ApprovalError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    return _approval_result(a, f"I prepared a formatting proposal for {file.filename}")


def tool_propose_excel_bulk_update(ctx: ToolContext, field: str = "operation_status", match_value: Any = None,
                                   new_value: Any = None, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace. Upload a tracker first.",
                "blocks": [note("No workbook found. Upload a tracker or ask me to create a new tracking workbook.", "warning")]}
    key = canonical_field_from_text(field) or (field if field in xe.FIELDS else None)
    if not key:
        return {"ok": False, "message": f"Unknown Excel field '{field}'.",
                "blocks": [note(f"Unknown Excel field '{field}'.", "warning", "Bulk update not prepared")]}
    if match_value is None or new_value is None:
        return {"ok": False, "message": "Give the current value to match and the new value to set.",
                "blocks": [note("I need both the value to match and the new value. Example: 'Update completed orders to closed in my tracker'.", "info")]}
    try:
        a = approvals.propose_excel_bulk_update(ctx.db, ctx.user, file, file.active_sheet, key, match_value, new_value)
    except approvals.ApprovalError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    return _approval_result(a, f"I prepared a bulk update proposal for {file.filename}")


def tool_propose_excel_fill_dates(ctx: ToolContext, field: str = "due_date", start_date: Any = None,
                                  step_days: int = 1, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is in the Excel workspace. Upload a tracker first.",
                "blocks": [note("No workbook found. Upload a tracker or ask me to create a new tracking workbook.", "warning")]}
    key = canonical_field_from_text(field) or (field if field in xe.DATE_FIELDS else None)
    if key not in xe.DATE_FIELDS:
        key = "due_date"
    if not start_date:
        return {"ok": False, "message": "Tell me which date the fill should start from.",
                "blocks": [note("Which start date should I use? Example: 'Fill dates starting from 18/11/2026 in my tracker'.", "info")]}
    try:
        a = approvals.propose_excel_fill_dates(ctx.db, ctx.user, file, file.active_sheet, key, start_date, step_days)
    except approvals.ApprovalError as exc:
        return {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning", "Proposal not created")]}
    return _approval_result(a, f"I prepared a date fill proposal for {file.filename}")


def tool_create_tracking_workbook(ctx: ToolContext, title: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    try:
        file = xls.create_tracking_workbook(ctx.db, ctx.user, title=title)
    except Exception:
        logger.exception("create_tracking_workbook tool failed")
        msg = "Could not create the workbook on the server. Check the server log for details."
        return {"ok": False, "message": msg, "blocks": [note(msg, ERROR)]}
    ctx.file_id_hint = file.id
    d = xls.file_to_dict(file)
    blocks = [note(f"Created a new production tracking workbook '{file.filename}' with {file.row_count} order rows and an operation sheet. "
                   f"Existing files were not changed, so no approval was needed for this new file.", "success", "Workbook created"),
              download_block("Download new tracking workbook", file.filename, d["download_url"], "Excel workbook with Production Orders, Operation Status and Summary sheets.")]
    return {"ok": True, "message": f"Created a new tracking workbook: {file.filename} ({file.row_count} orders). Download link is ready.", "blocks": blocks}


def tool_excel_download(ctx: ToolContext, file_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    file = _resolve(ctx, file_id)
    if not file:
        return {"ok": False, "message": "No workbook is available to download. Upload one or create a new tracking workbook.",
                "blocks": [note("No workbook available.", "warning")]}
    d = xls.file_to_dict(file)
    return {"ok": True, "message": f"Download {file.filename} (version {file.current_version}). Older versions stay available in the version history.",
            "blocks": [download_block(f"Download {file.filename}", file.filename, d["download_url"], f"Version {file.current_version}, {file.row_count} rows")]}


# ---------------------------------------------------------------------------
# Planning tools
# ---------------------------------------------------------------------------

def _priority_rows(orders: List[Dict[str, Any]], action: bool = False) -> List[Dict[str, Any]]:
    rows = []
    for i, o in enumerate(orders, start=1):
        item = {**o, "rank": i}
        if action:
            item["suggested_action"] = insights._suggest_action(o)
        rows.append(item)
    return rows


def tool_today_plan(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    rows = _priority_rows(ov["today_plan"][:12], action=True)
    k = ov["kpis"]
    blocks = [kpis("Today's production plan", [kpi("Open orders", k["pending_orders"], "navy"), kpi("Focus today", len(ov["today_plan"]), "amber"),
                                               kpi("Overdue", k["delayed_orders"], "red"), kpi("At risk", k["at_risk_orders"], "amber"),
                                               kpi("Pending qty", num(k["pending_quantity"]), "amber")]),
              table("Today's focus list (overdue, due today and at risk)", PRIORITY_COLS + [{"key": "suggested_action", "label": "Suggested action"}],
                    rows, "No orders need immediate action today."),
              note("Focus list rule: incomplete orders that are overdue, due today, or inside the configured risk window.", "info")]
    top = rows[0] if rows else None
    msg = f"{len(ov['today_plan'])} order(s) need attention today; {k['delayed_orders']} overdue and {k['at_risk_orders']} at risk."
    if top:
        msg += f" Start with {top['order_number']} - {top['description']}."
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_overdue_orders(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    rows = ov["overdue"]
    if not rows:
        return {"ok": True, "message": "No overdue production orders. No incomplete order is past its due date.", "blocks": [note("No overdue orders.", "success")]}
    total_pending = sum(r["pending_quantity"] for r in rows)
    blocks = [table("Overdue production orders", PRIORITY_COLS, rows, "No overdue orders."),
              note(f"Overdue rule: the order is incomplete and today is after the due date. Total pending quantity on overdue orders: {num(total_pending)}.", "info")]
    oldest = max(rows, key=lambda r: r["delayed_days"])
    return {"ok": True, "message": f"{len(rows)} overdue order(s). The oldest is {oldest['order_number']} ({oldest['delayed_days']} day(s) late). "
                                   f"Total pending quantity on overdue orders: {num(total_pending)}.", "blocks": blocks}


def tool_risk_orders(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    rows = ov["at_risk"]
    window = ov["rules"].get("risk_window_days", 3)
    if not rows:
        return {"ok": True, "message": f"No incomplete orders are due within the next {window} day(s).", "blocks": [note(f"No orders in the {window}-day risk window.", "success")]}
    blocks = [table(f"Orders at risk (due within {window} day(s))", PRIORITY_COLS, rows, "No orders at risk."),
              note(f"Risk rule: incomplete order with a due date from today to today + {window} days (configurable in Settings).", "info")]
    return {"ok": True, "message": f"{len(rows)} order(s) are at risk of missing their due date within {window} day(s).", "blocks": blocks}


def tool_remaining_quantity(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    rows = [o for o in svc_list_orders(ctx.db, status="pending", sort="pending_quantity") if o["pending_quantity"] > 0]
    summary = pe.summarize_orders(svc_list_orders(ctx.db, status="all", sort="order_number"))
    cols = [{"key": "order_number", "label": "Order"}, {"key": "description", "label": "Description"}, {"key": "due_date", "label": "Due"},
            {"key": "status", "label": "Status"}, {"key": "planned_quantity", "label": "Planned", "align": "right"},
            {"key": "actual_quantity", "label": "Actual", "align": "right"}, {"key": "pending_quantity", "label": "Remaining", "align": "right"}]
    blocks = [kpis("Remaining production quantity", [kpi("Total remaining", num(summary["pending_quantity"]), "amber"),
                                                        kpi("Open orders with pending qty", len(rows), "navy")]),
              table("Remaining quantity by order", cols, rows[:25], "No remaining production quantity.", total=len(rows))]
    return {"ok": True, "message": f"Total remaining production quantity is {num(summary['pending_quantity'])} across {len(rows)} open order(s).", "blocks": blocks}


def tool_bottleneck_analysis(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    rows = ov["bottlenecks"]
    if not rows:
        return {"ok": True, "message": "No open operations were found, so no bottleneck can be identified.", "blocks": [note("No open operations.", "info")]}
    cols = [{"key": "operation", "label": "Operation"}, {"key": "work_center", "label": "Work center"},
            {"key": "open_ops", "label": "Open ops", "align": "right"}, {"key": "pending_ops", "label": "Not started", "align": "right"},
            {"key": "in_progress_ops", "label": "In progress", "align": "right"}, {"key": "on_hold_ops", "label": "On hold", "align": "right"},
            {"key": "pending_qty", "label": "Pending qty", "align": "right"}, {"key": "completion_rate_pct", "label": "Completion %", "align": "right"},
            {"key": "confirmed_issue", "label": "Confirmed from data"}, {"key": "possible_cause", "label": "Possible cause (not confirmed)"}]
    top = rows[:10]
    msg = f"{len(rows)} operation(s) have open work. Highest open-work count: {top[0]['operation']} ({top[0]['open_ops']} open operation(s))."
    if len(rows) > 1:
        msg += f" Next: {top[1]['operation']} ({top[1]['open_ops']})."
    blocks = [table("Operation-wise bottleneck analysis", cols, top, "No open operations."),
              note("Counts are confirmed from operation records. 'Possible cause' text is a hypothesis to check, not a confirmed reason for delay.", "info")]
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_compare_days(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    compare = pe.compare_days(all_records(ctx.db), ctx.today)
    direction = {"up": "higher", "down": "lower", "flat": "the same"}[compare["direction"]]
    change_text = f"{'+' if compare['change'] > 0 else ''}{num(compare['change'])}"
    if compare["change_pct"] is not None:
        change_text += f" ({compare['change_pct']:+.1f}%)"
    blocks = [kpis("Production comparison", [kpi("Today's output", num(compare["today_quantity"]), "navy"),
                                             kpi("Yesterday's output", num(compare["yesterday_quantity"])),
                                             kpi("Change", change_text, "green" if compare["direction"] == "up" else ("red" if compare["direction"] == "down" else "neutral"))]),
              table("Daily production trend (last 14 days)", [{"key": "date", "label": "Date"}, {"key": "planned", "label": "Planned", "align": "right"},
                                                              {"key": "actual", "label": "Actual", "align": "right"}], compare["trend"], "No daily output records.")]
    msg = (f"Today's recorded output is {num(compare['today_quantity'])} against {num(compare['yesterday_quantity'])} yesterday "
           f"({change_text}). Output today is {direction} than yesterday." if compare["yesterday_quantity"] > 0 else
           f"Today's recorded output is {num(compare['today_quantity'])}. No output was recorded yesterday, so a percentage change is not available.")
    return {"ok": True, "message": msg, "blocks": blocks}


def _priority_from_overview(ctx: ToolContext, action: bool) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    rows = ov["revised_priority"]
    if not rows:
        return {"ok": True, "message": "No open orders need prioritisation.", "blocks": [note("No open production orders.", "success")]}
    cols = [{"key": "rank", "label": "#", "align": "right"}, {"key": "order_number", "label": "Order"}, {"key": "description", "label": "Description"},
            {"key": "production_line", "label": "Line"}, {"key": "due_date", "label": "Due"}, {"key": "status", "label": "Status"},
            {"key": "pending_quantity", "label": "Pending", "align": "right"}, {"key": "priority_score", "label": "Score", "align": "right"}]
    if action:
        cols.append({"key": "suggested_action", "label": "Suggested action"})
    blocks = [table("Revised production priority list" if action else "Production priority list", cols, rows, "No open orders."),
              note("Priority order: overdue orders first (by days late), then due today, then orders in the risk window, then later due dates. "
                   "Pending quantity breaks close calls.", "info")]
    first = rows[0]
    return {"ok": True, "message": f"Suggested priority list has {len(rows)} open order(s). Start with {first['order_number']} - {first['description']} "
                                   f"(priority score {first['priority_score']:.0f})." + (" Reasons and suggested actions are shown in the table." if action else ""),
            "blocks": blocks}


def tool_prioritize_orders(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    return _priority_from_overview(ctx, False)


def tool_revised_priority(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    return _priority_from_overview(ctx, True)


def tool_capacity_analysis(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    cap = ov["capacity"]
    if not cap.get("available"):
        return {"ok": True, "message": cap["message"], "blocks": [note(cap["message"], "warning", "Capacity data not available")]}
    lines = cap["lines"]
    cols = [{"key": "line", "label": "Line"}, {"key": "capacity_per_day", "label": "Capacity / day", "align": "right"},
            {"key": "required_per_day", "label": "Required / day", "align": "right"}, {"key": "load_pct", "label": "Load %", "align": "right"},
            {"key": "status", "label": "Status"}, {"key": "orders", "label": "Open orders", "align": "right"},
            {"key": "pending_qty", "label": "Pending qty", "align": "right"}]
    overloaded = [l for l in lines if l["status"] == "Overloaded"]
    blocks = [table("Capacity analysis by line", cols, lines, "No line capacity data."),
              note(cap["message"] + " " + cap.get("assumption", "") + " Load > 100% is overloaded; 85-100% is tight.", "info")]
    if overloaded:
        msg = f"{len(overloaded)} line(s) are overloaded: " + ", ".join(f"{l['line']} ({l['load_pct']:.0f}%)" for l in overloaded) + "."
    else:
        msg = "No line is overloaded against the configured daily capacity. Highest load: " + ", ".join(f"{l['line']} ({l['load_pct']:.0f}%)" for l in lines[:2]) + "."
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_data_quality(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    rows = ov["exceptions"]
    if not rows:
        return {"ok": True, "message": "No missing or inconsistent data was found in the production orders, operations and material records.",
                "blocks": [note("No data quality issues found.", "success")]}
    cols = [{"key": "severity", "label": "Severity"}, {"key": "entity", "label": "Entity"}, {"key": "reference", "label": "Reference"}, {"key": "issue", "label": "Issue"}]
    return {"ok": True, "message": f"{len(rows)} missing, inconsistent or confirmed exception item(s) found. Review the table and fix master data at the source.",
            "blocks": [table("Missing and inconsistent data", cols, rows)]}


def tool_production_kpi(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    dash = insights.build_dashboard(ctx.db)
    k = dash["kpis"]
    blocks = [kpis("Production KPIs", [kpi("Total orders", k["total_orders"]), kpi("Completed", k["completed_orders"], "green"),
                                       kpi("In progress", k["in_progress_orders"], "navy"), kpi("Delayed", k["delayed_orders"], "red"),
                                       kpi("At risk", k["at_risk_orders"], "amber"), kpi("Planned qty", num(k["planned_quantity"])),
                                       kpi("Actual qty", num(k["actual_quantity"]), "green"), kpi("Pending qty", num(k["pending_quantity"]), "amber"),
                                       kpi("Achievement", f"{k['achievement_pct']:.1f}%", "navy")]),
              table("Planned vs actual by line", [{"key": "line", "label": "Line"}, {"key": "orders", "label": "Orders", "align": "right"},
                                                  {"key": "planned", "label": "Planned", "align": "right"}, {"key": "actual", "label": "Actual", "align": "right"},
                                                  {"key": "pending", "label": "Pending", "align": "right"}, {"key": "achievement_pct", "label": "Ach. %", "align": "right"}],
                    dash["charts"]["planned_vs_actual"], "No line data.")]
    return {"ok": True, "message": f"Production achievement is {k['achievement_pct']:.1f}%: {num(k['actual_quantity'])} actual against {num(k['planned_quantity'])} planned. "
                                   f"{k['delayed_orders']} order(s) are delayed and {k['at_risk_orders']} are at risk.", "blocks": blocks}


def tool_kpis_exceptions(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    dash = insights.build_dashboard(ctx.db)
    ov = insights.build_planning_overview(ctx.db)
    k = dash["kpis"]
    exc_cols = [{"key": "severity", "label": "Severity"}, {"key": "entity", "label": "Entity"}, {"key": "reference", "label": "Reference"}, {"key": "issue", "label": "Issue"}]
    blocks = [kpis("Production KPIs", [kpi("Total orders", k["total_orders"]), kpi("Completed", k["completed_orders"], "green"),
                                       kpi("In progress", k["in_progress_orders"], "navy"), kpi("Delayed", k["delayed_orders"], "red"),
                                       kpi("At risk", k["at_risk_orders"], "amber"), kpi("Achievement", f"{k['achievement_pct']:.1f}%", "navy"),
                                       kpi("Planned qty", num(k["planned_quantity"])), kpi("Actual qty", num(k["actual_quantity"]), "green"),
                                       kpi("Pending qty", num(k["pending_quantity"]), "amber")]),
              table("Exceptions", exc_cols, ov["exceptions"], "No exceptions or data quality issues found.")]
    return {"ok": True, "message": f"KPIs: {k['achievement_pct']:.1f}% achievement, {k['delayed_orders']} delayed, {k['at_risk_orders']} at risk. "
                                   f"{len(ov['exceptions'])} exception(s) or data issue(s) are listed.", "blocks": blocks}


def tool_generate_report(ctx: ToolContext, report_type: str = "daily", team_update: bool = False, **kwargs) -> Dict[str, Any]:
    rt = (report_type or "daily").lower()
    if rt not in {"daily", "weekly", "monthly"}:
        rt = "daily"
    try:
        report = reports.generate_report(ctx.db, ctx.user, rt, ctx.today)
    except Exception:
        logger.exception("generate_report tool failed")
        ctx.db.rollback()
        msg = "Report generation failed on the server. Check the server log and try again."
        return {"ok": False, "message": msg, "blocks": [note(msg, ERROR)]}
    data = report["summary"]
    blocks = [{"type": "report", "report": report}]
    if team_update:
        blocks.append(note(data.get("team_update", report.get("team_update", "")), "info", "Team update (copy-ready)"))
    k = data["kpis"]
    msg = (f"{report['title']} is ready. {k['total_orders']} orders, planned {num(k['planned_quantity'])}, actual {num(k['actual_quantity'])}, "
           f"achievement {k['achievement_pct']:.1f}%, pending {num(k['pending_quantity'])}. Download the Excel or PDF below.")
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_daily_production_targets(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    st = ov.get("shift_targets") or {}
    if not st.get("available"):
        msg = st.get("message") or "Capacity data is not configured."
        return {"ok": True, "message": msg, "blocks": [note(msg, "warning", "Daily targets not available")]}
    shifts = st.get("shifts") or []
    cols = [{"key": "line", "label": "Line"}, {"key": "required_per_day", "label": "Required / day", "align": "right"},
            {"key": "capacity_per_day", "label": "Capacity / day", "align": "right"},
            {"key": "load_pct", "label": "Load %", "align": "right"}, {"key": "status", "label": "Status"}]
    for i, s in enumerate(shifts):
        cols.append({"key": f"shift_{i}", "label": f"{s['name']} target ({s['share_pct']:g}%)", "align": "right"})
    rows = []
    for line in st.get("lines", []):
        row = {k: line[k] for k in ("line", "required_per_day", "capacity_per_day", "load_pct", "status")}
        for i, s in enumerate(line.get("shifts", [])):
            row[f"shift_{i}"] = s["target_qty"]
        rows.append(row)
    total_cols = [{"key": "shift", "label": "Shift"}, {"key": "share_pct", "label": "Share %", "align": "right"},
                  {"key": "target_qty", "label": "Target qty / day", "align": "right"},
                  {"key": "capacity_qty", "label": "Capacity / day", "align": "right"},
                  {"key": "load_pct", "label": "Load %", "align": "right"}]
    total_req = sum(l["required_per_day"] for l in st.get("lines", []))
    total_cap = sum(l["capacity_per_day"] for l in st.get("lines", []))
    overloaded = [l for l in st.get("lines", []) if l["status"] == "Overloaded"]
    blocks = [table("Daily production targets by line and shift", cols, rows, "No line capacity data."),
              table("Shift totals", total_cols, st.get("totals", []), "No shift data."),
              note(st.get("message", "") + " Targets are the required daily quantity split by the configured shift share. "
                   "They are not a promise that capacity exists.", "info")]
    msg = f"Total daily target is {num(total_req)} against configured capacity {num(total_cap)}."
    if overloaded:
        msg += f" {len(overloaded)} line(s) are overloaded: " + ", ".join(f"{l['line']} ({l['load_pct']:.0f}%)" for l in overloaded) + "."
    else:
        msg += " No line is overloaded."
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_tomorrow_plan(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    plan = ov.get("tomorrow_plan") or {}
    orders = plan.get("orders") or []
    if not orders:
        return {"ok": True, "message": "No open orders with pending quantity exist for tomorrow's plan.",
                "blocks": [note("No open orders with pending quantity.", "success")]}
    cols = [{"key": "rank", "label": "#", "align": "right"}, {"key": "order_number", "label": "Order"},
            {"key": "description", "label": "Description"}, {"key": "production_line", "label": "Line"},
            {"key": "due_date", "label": "Due"}, {"key": "status", "label": "Status"},
            {"key": "pending_quantity", "label": "Pending", "align": "right"},
            {"key": "planned_qty_tomorrow", "label": "Plan tomorrow", "align": "right"},
            {"key": "backlog_after_tomorrow", "label": "Backlog after", "align": "right"},
            {"key": "note", "label": "Note"}]
    line_cols = [{"key": "line", "label": "Line"}, {"key": "capacity_per_day", "label": "Capacity / day", "align": "right"},
                 {"key": "allocated_qty", "label": "Allocated", "align": "right"},
                 {"key": "unused_capacity", "label": "Unused", "align": "right"}]
    shifts = plan.get("shifts") or []
    for i, s in enumerate(shifts):
        line_cols.append({"key": f"shift_{i}", "label": f"{s['name']} target ({s['share_pct']:g}%)", "align": "right"})
    line_rows = []
    for line in plan.get("lines", []):
        row = {k: line[k] for k in ("line", "capacity_per_day", "allocated_qty", "unused_capacity")}
        for i, s in enumerate(line.get("shifts", [])):
            row[f"shift_{i}"] = s["target_qty"]
        line_rows.append(row)
    blocks = [kpis(f"Plan for {plan.get('date')}", [kpi("Planned qty", num(plan.get("total_planned_qty", 0)), "navy"),
                                                       kpi("Total pending", num(plan.get("total_pending_qty", 0)), "amber"),
                                                       kpi("Orders", len(orders), "neutral")]),
              table(f"Tomorrow's production plan - {plan.get('date')}", cols, orders, "No open orders."),
              table("Line and shift allocation for tomorrow", line_cols, line_rows, "No line capacity configured."),
              note(plan.get("message", "") + " Orders are ranked by the same priority score used in the planning engine. "
                   "No quantity is invented; unallocated work stays in the backlog.", "info")]
    msg = (f"Plan for {plan.get('date')}: {num(plan.get('total_planned_qty', 0))} of {num(plan.get('total_pending_qty', 0))} "
           f"pending quantity allocated across {len(orders)} open order(s).")
    if not plan.get("available"):
        msg += " No daily capacity is configured, so no quantity was allocated."
    return {"ok": True, "message": msg, "blocks": blocks}


def tool_work_center_loading(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    ov = insights.build_planning_overview(ctx.db)
    rows = ov.get("work_center_loading") or []
    if not rows:
        return {"ok": True, "message": "No work center data is available in the operation records.",
                "blocks": [note("No operations with work center data.", "info")]}
    cols = [{"key": "work_center", "label": "Work center"}, {"key": "order_count", "label": "Orders", "align": "right"},
            {"key": "total_ops", "label": "Total ops", "align": "right"}, {"key": "open_ops", "label": "Open ops", "align": "right"},
            {"key": "pending_ops", "label": "Not started", "align": "right"}, {"key": "in_progress_ops", "label": "In progress", "align": "right"},
            {"key": "on_hold_ops", "label": "On hold", "align": "right"}, {"key": "planned_qty", "label": "Planned qty", "align": "right"},
            {"key": "actual_qty", "label": "Actual qty", "align": "right"}, {"key": "pending_qty", "label": "Pending qty", "align": "right"},
            {"key": "achievement_pct", "label": "Ach. %", "align": "right"}]
    top = rows[0]
    blocks = [table("Work center loading from operation records", cols, rows, "No work center data."),
              note("Counts and quantities are confirmed from operation records. Work center loading shows open work, not a time-based capacity percentage.", "info")]
    return {"ok": True, "message": f"{len(rows)} work center(s) have operation data. Highest open work: {top['work_center']} "
                                   f"({top['open_ops']} open operation(s), {num(top['pending_qty'])} pending qty).", "blocks": blocks}


def tool_routing_info(ctx: ToolContext, order_number: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    order_no = str(order_number).strip() if order_number else None
    ops = all_operations(ctx.db, order_number=order_no)
    if not ops:
        msg = f"No routing or operation data found for order {order_no}." if order_no else "No routing or operation data found."
        return {"ok": False, "message": msg, "blocks": [note(msg, "warning")]}
    cols = [{"key": "order_number", "label": "Order"}, {"key": "operation_number", "label": "Op"},
            {"key": "description", "label": "Operation description"}, {"key": "work_center", "label": "Work center"},
            {"key": "status", "label": "Status"}, {"key": "planned_qty", "label": "Planned", "align": "right"},
            {"key": "actual_qty", "label": "Actual", "align": "right"}, {"key": "pending_qty", "label": "Pending", "align": "right"}]
    rows = [{**op, "pending_qty": round(max(pe.safe_float(op.get("planned_qty")) - pe.safe_float(op.get("actual_qty")), 0.0), 2)
             if op.get("status") != "Completed" else 0.0} for op in ops]
    wcs = sorted({str(op.get("work_center") or "Unassigned") for op in ops})
    blocks = [table("Routing and work center information" + (f" - order {order_no}" if order_no else ""), cols, rows[:100],
                    "No routing data.", total=len(rows)),
              note(f"Work centers in this routing data: {', '.join(wcs)}. Data comes from the synced SAP operation records.", "info")]
    return {"ok": True, "message": f"{len(rows)} routing operation(s) across {len(wcs)} work center(s)" + (f" for order {order_no}." if order_no else "."),
            "blocks": blocks}


# ---------------------------------------------------------------------------
# Help / clarify
# ---------------------------------------------------------------------------

def tool_clarify(ctx: ToolContext, message: str = "Please give me more detail.", **kwargs) -> Dict[str, Any]:
    return {"ok": False, "message": message, "blocks": [note(message, "info")]}


HELP_TEXT = (
    "I am your single production planning agent. Ask in plain language. Examples:\n"
    "- Fetch today's production orders from SAP.\n"
    "- Show all pending production orders.\n"
    "- Show details of order 10000401.\n"
    "- Find the last operation completed for each order.\n"
    "- Update actual quantity of order 10000401 to 150. (creates an approval request)\n"
    "- Upload an Excel tracker, then: Sort my tracker by delivery date. (creates an approval request)\n"
    "- Create a new production tracking workbook.\n"
    "- Identify overdue orders and orders at risk.\n"
    "- Analyze operation-wise bottlenecks.\n"
    "- Compare yesterday's and today's production.\n"
    "- Generate today's production report.\n"
    "SAP and Excel changes always wait for your approval. Nothing is changed without it."
)


def tool_help(ctx: ToolContext, **kwargs) -> Dict[str, Any]:
    return {"ok": True, "message": "Here is what I can do.", "blocks": [note(HELP_TEXT, "info", "How to use me")]}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

def _schema(properties: Optional[Dict[str, Any]] = None, required: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"type": "object", "properties": properties or {}, "required": required or [], "additionalProperties": False}


TOOL_DEFS: List[Dict[str, Any]] = [
    {"name": "clarify", "description": "Ask the user one short clarifying question when required information is missing.", "parameters": _schema({"message": {"type": "string"}}, ["message"]), "handler": tool_clarify},
    {"name": "help", "description": "Show how to use the assistant and example commands.", "parameters": _schema(), "handler": tool_help},
    # SAP
    {"name": "sync_sap_orders", "description": "Fetch/synchronise production orders and operations from SAP (demo or configured live adapter) into the planner.", "parameters": _schema(), "handler": tool_sync_sap_orders},
    {"name": "list_orders", "description": "List production orders by status filter (open, pending, completed, in_progress, not_started, on_hold, delayed, at_risk, all).", "parameters": _schema({"status": {"type": "string"}, "search": {"type": "string"}, "sort": {"type": "string", "enum": ["priority", "due_date", "order_number", "pending_quantity", "achievement_pct"]}, "limit": {"type": "integer"}}), "handler": tool_list_orders},
    {"name": "get_order_details", "description": "Get one production order with header data, quantities, material status and all operations.", "parameters": _schema({"order_number": {"type": "string"}}, ["order_number"]), "handler": tool_get_order_details},
    {"name": "get_operation_status", "description": "Show operation-wise status, optionally for one order.", "parameters": _schema({"order_number": {"type": "string"}, "status": {"type": "string"}}), "handler": tool_get_operation_status},
    {"name": "last_completed_operations", "description": "Find the last completed operation for each production order.", "parameters": _schema({"order_number": {"type": "string"}}), "handler": tool_last_completed_operations},
    {"name": "next_pending_operations", "description": "Find the next pending operation for each production order.", "parameters": _schema({"order_number": {"type": "string"}}), "handler": tool_next_pending_operations},
    {"name": "compare_plan_actual", "description": "Compare planned and actual quantities, pending quantity, achievement and variance per order.", "parameters": _schema({"order_number": {"type": "string"}}), "handler": tool_compare_plan_actual},
    {"name": "material_availability", "description": "Retrieve material availability for production orders when data is accessible.", "parameters": _schema({"order_number": {"type": "string"}}), "handler": tool_material_availability},
    {"name": "propose_sap_order_update", "description": "Create a PENDING approval proposal to update a SAP production order. Does not execute anything. Allowed fields: planned_quantity, actual_quantity, due_date (YYYY-MM-DD), start_date (YYYY-MM-DD), remarks, description, raw_status.", "parameters": _schema({"order_number": {"type": "string"}, "changes": {"type": "object"}}, ["order_number", "changes"]), "handler": tool_propose_sap_order_update},
    {"name": "propose_sap_operation_update", "description": "Create a PENDING approval proposal to update a SAP operation. Does not execute anything. Allowed fields: status (Pending, In Progress, Completed, On Hold), actual_qty, description, work_center.", "parameters": _schema({"order_number": {"type": "string"}, "operation_number": {"type": "string"}, "changes": {"type": "object"}}, ["order_number", "operation_number", "changes"]), "handler": tool_propose_sap_operation_update},
    {"name": "list_approvals", "description": "List approval requests by status.", "parameters": _schema({"status": {"type": "string"}}), "handler": tool_list_approvals},
    # Excel
    {"name": "excel_list_files", "description": "List uploaded and generated workbooks in the Excel workspace.", "parameters": _schema(), "handler": tool_excel_list_files},
    {"name": "excel_read", "description": "Read and preview the active sheet of a workbook (latest uploaded file by default).", "parameters": _schema({"file_id": {"type": "string"}, "name_query": {"type": "string"}}), "handler": tool_excel_read},
    {"name": "excel_analyze", "description": "Analyze a workbook: pending quantities, achievement, line pivot, status summary.", "parameters": _schema({"file_id": {"type": "string"}}), "handler": tool_excel_analyze},
    {"name": "excel_pending_orders", "description": "Filter rows of a workbook that have pending quantity and are not complete.", "parameters": _schema({"file_id": {"type": "string"}}), "handler": tool_excel_pending_orders},
    {"name": "excel_duplicates", "description": "Find duplicate order IDs in the workbook (or planner orders when no workbook exists).", "parameters": _schema({"file_id": {"type": "string"}}), "handler": tool_excel_duplicates},
    {"name": "excel_achievement", "description": "Calculate production achievement from a workbook.", "parameters": _schema({"file_id": {"type": "string"}}), "handler": tool_excel_achievement},
    {"name": "excel_pivot", "description": "Create a pivot-table-style summary of a workbook by production line and status.", "parameters": _schema({"file_id": {"type": "string"}}), "handler": tool_excel_pivot},
    {"name": "propose_excel_update", "description": "Create a PENDING approval proposal to update cells in an existing workbook row. Provide row_number OR order_number, plus changes keyed by canonical field names (e.g. actual_quantity).", "parameters": _schema({"row_number": {"type": "integer"}, "order_number": {"type": "string"}, "changes": {"type": "object"}, "file_id": {"type": "string"}}, ["changes"]), "handler": tool_propose_excel_update},
    {"name": "propose_excel_add_row", "description": "Create a PENDING approval proposal to add a new record to the active sheet. Values keyed by canonical field names.", "parameters": _schema({"values": {"type": "object"}, "file_id": {"type": "string"}}, ["values"]), "handler": tool_propose_excel_add_row},
    {"name": "propose_excel_delete_row", "description": "Create a PENDING approval proposal to delete one row from the active sheet.", "parameters": _schema({"row_number": {"type": "integer"}, "file_id": {"type": "string"}}, ["row_number"]), "handler": tool_propose_excel_delete_row},
    {"name": "propose_excel_sort", "description": "Create a PENDING approval proposal to sort rows in the active sheet.", "parameters": _schema({"field": {"type": "string"}, "ascending": {"type": "boolean"}, "file_id": {"type": "string"}}), "handler": tool_propose_excel_sort},
    {"name": "propose_excel_format", "description": "Create a PENDING approval proposal to apply conditional formatting or overdue highlighting to the active sheet. mode: conditional, overdue, all.", "parameters": _schema({"mode": {"type": "string"}, "file_id": {"type": "string"}}), "handler": tool_propose_excel_format},
    {"name": "propose_excel_bulk_update", "description": "Create a PENDING approval proposal to update the same mapped field on every row that matches a value (for example change status Completed to Closed).", "parameters": _schema({"field": {"type": "string"}, "match_value": {}, "new_value": {}, "file_id": {"type": "string"}}, ["field", "match_value", "new_value"]), "handler": tool_propose_excel_bulk_update},
    {"name": "propose_excel_fill_dates", "description": "Create a PENDING approval proposal to fill a mapped date column from a start date, one day apart per row.", "parameters": _schema({"field": {"type": "string"}, "start_date": {"type": "string"}, "step_days": {"type": "integer"}, "file_id": {"type": "string"}}, ["start_date"]), "handler": tool_propose_excel_fill_dates},
    {"name": "create_tracking_workbook", "description": "Create a new downloadable production tracking workbook from planner orders. This is a new file and needs no approval.", "parameters": _schema({"title": {"type": "string"}}), "handler": tool_create_tracking_workbook},
    {"name": "excel_download", "description": "Give a download link for the latest workbook.", "parameters": _schema({"file_id": {"type": "string"}}), "handler": tool_excel_download},
    # Planning
    {"name": "today_plan", "description": "Show today's production plan and focus orders.", "parameters": _schema(), "handler": tool_today_plan},
    {"name": "overdue_orders", "description": "List incomplete orders past their due date.", "parameters": _schema(), "handler": tool_overdue_orders},
    {"name": "risk_orders", "description": "List incomplete orders at risk of missing their due date inside the risk window.", "parameters": _schema(), "handler": tool_risk_orders},
    {"name": "remaining_quantity", "description": "Calculate remaining production quantity by order and in total.", "parameters": _schema(), "handler": tool_remaining_quantity},
    {"name": "bottleneck_analysis", "description": "Analyze operation-wise bottlenecks with confirmed counts and separate possible causes.", "parameters": _schema(), "handler": tool_bottleneck_analysis},
    {"name": "compare_days", "description": "Compare yesterday's and today's production output and show the 14-day trend.", "parameters": _schema(), "handler": tool_compare_days},
    {"name": "prioritize_orders", "description": "Prioritise open orders by delivery date and urgency.", "parameters": _schema(), "handler": tool_prioritize_orders},
    {"name": "revised_priority", "description": "Suggest a revised production priority list with a suggested action for each order.", "parameters": _schema(), "handler": tool_revised_priority},
    {"name": "capacity_analysis", "description": "Analyze production capacity by line using configured daily capacities.", "parameters": _schema(), "handler": tool_capacity_analysis},
    {"name": "daily_production_targets", "description": "Calculate daily production targets by line and split them by configured shift share.", "parameters": _schema(), "handler": tool_daily_production_targets},
    {"name": "tomorrow_plan", "description": "Generate tomorrow's finite-capacity production plan from open orders in priority order, with line and shift allocation.", "parameters": _schema(), "handler": tool_tomorrow_plan},
    {"name": "work_center_loading", "description": "Show work center loading from operation records: open operations, status counts and pending quantity.", "parameters": _schema(), "handler": tool_work_center_loading},
    {"name": "routing_info", "description": "Show routing and work center information from operation records, optionally for one order.", "parameters": _schema({"order_number": {"type": "string"}}), "handler": tool_routing_info},
    {"name": "data_quality", "description": "Identify missing, inconsistent or duplicate production data.", "parameters": _schema(), "handler": tool_data_quality},
    {"name": "production_kpi", "description": "Show production KPIs and planned vs actual by line.", "parameters": _schema(), "handler": tool_production_kpi},
    {"name": "kpis_exceptions", "description": "Show production KPIs and exceptions.", "parameters": _schema(), "handler": tool_kpis_exceptions},
    {"name": "generate_report", "description": "Generate a daily, weekly or monthly production report as Excel and PDF, and optionally show a team update.", "parameters": _schema({"report_type": {"type": "string", "enum": ["daily", "weekly", "monthly"]}, "team_update": {"type": "boolean"}}), "handler": tool_generate_report},
]

TOOLS: Dict[str, Dict[str, Any]] = {t["name"]: t for t in TOOL_DEFS}
LLM_TOOL_SCHEMAS: List[Dict[str, Any]] = [{"name": t["name"], "description": t["description"], "parameters": t["parameters"]} for t in TOOL_DEFS]


def execute_tool(ctx: ToolContext, name: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    args = dict(args or {})
    spec = TOOLS.get(name)
    if not spec:
        return {"ok": False, "message": f"Unknown tool '{name}'.", "blocks": [note(f"I do not have a tool called '{name}'.", ERROR)]}
    # Drop null optional args so defaults apply.
    args = {k: v for k, v in args.items() if v is not None}
    try:
        result = spec["handler"](ctx, **args)
    except TypeError as exc:
        result = {"ok": False, "message": f"Invalid arguments for {name}: {exc}", "blocks": [note(f"Invalid arguments for {name}: {exc}", ERROR)]}
    except ToolError as exc:
        result = {"ok": False, "message": str(exc), "blocks": [note(str(exc), "warning")]}
    except (approvals.ApprovalError, SAPError, xe.ExcelEngineError, xls.ExcelServiceError) as exc:
        result = {"ok": False, "message": str(exc), "blocks": [note(str(exc), ERROR)]}
    except Exception:  # Never hide an unexpected error, but keep internals out of the reply.
        logger.exception("Tool %s failed", name)
        result = {"ok": False, "message": f"Unexpected server error in {name}. Check the server log for details.",
                  "blocks": [note(f"Unexpected server error in {name}. Check the server log for details.", ERROR)]}
    result.setdefault("ok", True)
    result.setdefault("blocks", [])
    if not result.get("message"):
        result["message"] = "Done." if result["ok"] else "The request could not be completed."
    result.setdefault("summary", {"ok": result["ok"]})
    return result


# ---------------------------------------------------------------------------
# Local intent router (used when AI_PROVIDER=local, or as fallback)
# ---------------------------------------------------------------------------

ORDER_NUM_RE = re.compile(r"\b(?:WO|PO|MO)[-_ ]?\d{3,}\b|\b\d{7,12}\b", re.IGNORECASE)
ORDER_AFTER_RE = re.compile(r"\border\s*(?:number|no\.?|#)?\s*[:=]?\s*([A-Za-z0-9][A-Za-z0-9_-]{3,})\b", re.IGNORECASE)
OP_RE = re.compile(r"\b(?:operation|op)\s*(?:number|no\.?|#)?\s*([0-9]{1,8})\b", re.IGNORECASE)
ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
DMY_DATE_RE = re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b")
EXCEL_MARKERS = ("excel", "tracker", "workbook", "worksheet", "spreadsheet", "sheet", ".xlsx", ".xls", ".csv")


def canonical_field_from_text(text: str) -> Optional[str]:
    norm = str(text or "").strip()
    if norm in xe.FIELDS:
        return norm
    mapping = xe.auto_map_columns([norm])
    key = mapping.get("1")
    return key if key in xe.FIELDS else None


def extract_order_number(text: str) -> Optional[str]:
    m = ORDER_NUM_RE.search(text or "")
    return m.group(0).strip() if m else None


def extract_operation_number(text: str) -> Optional[str]:
    m = OP_RE.search(text or "")
    if not m:
        return None
    raw = m.group(1)
    return raw.zfill(4) if len(raw) < 4 else raw


def _date_near(text: str, keywords: List[str]) -> Optional[str]:
    """Find the first date-shaped value shortly after a keyword. Order numbers in between are ignored."""
    for kw in keywords:
        m = re.search(kw, text, re.IGNORECASE)
        if not m:
            continue
        window = text[m.end(): m.end() + 70]
        dm = re.search(r"\d{4}-\d{2}-\d{2}|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", window)
        if dm:
            d = pe.safe_date(dm.group(0))
            if d:
                return d.isoformat()
    return None


def _first_date(text: str) -> Optional[str]:
    m = ISO_DATE_RE.search(text) or DMY_DATE_RE.search(text)
    if not m:
        return None
    d = pe.safe_date(m.group(1))
    return d.isoformat() if d else None


def _quantity_near(text: str, keywords: List[str]) -> Optional[str]:
    """Read a quantity that belongs to a keyword, allowing words and an order number in between.

    Examples: 'actual quantity of order 10000410 to 12', 'planned 50', 'planned quantity is 200'.
    """
    for kw in keywords:
        m = re.search(kw, text, re.IGNORECASE)
        if not m:
            continue
        window = text[m.end(): m.end() + 70]
        vm = re.search(r"(?:to|as|is|=|:)\s*([0-9][0-9,]*\.?\d*)", window, re.IGNORECASE)
        if vm:
            return vm.group(1)
        vm = re.match(r"\s*([0-9][0-9,]*\.?\d*)", window)
        if vm:
            return vm.group(1)
    return None


def _text_near(text: str, keywords: List[str], stop_pattern: Optional[str] = None) -> Optional[str]:
    """Read a free-text value that follows a keyword, for example 'remarks for order 10000409 to Priority review'."""
    for kw in keywords:
        m = re.search(kw, text, re.IGNORECASE)
        if not m:
            continue
        window = text[m.end(): m.end() + 160]
        vm = re.search(r"(?:\b(?:to|as|is)\b|=|:)\s*(.+)$", window, re.IGNORECASE)
        if not vm:
            continue
        value = vm.group(1)
        if stop_pattern:
            value = re.split(stop_pattern, value, maxsplit=1, flags=re.IGNORECASE)[0]
        value = value.strip().rstrip(".;, ")
        if value:
            return value
    return None


def _value_after(text: str, patterns: List[str]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.group(1).strip().rstrip(".,;")
    return None


def _is_excel_context(text: str, ctx: ToolContext) -> bool:
    if any(marker in text for marker in EXCEL_MARKERS):
        return True
    return False


def _excel_write_parse(text: str) -> Dict[str, Any]:
    changes: Dict[str, Any] = {}
    val = _quantity_near(text, [r"\bplanned(?:\s+(?:production\s+)?(?:quantity|qty))?\b"])
    if val is not None:
        changes["planned_quantity"] = val
    val = _quantity_near(text, [r"\bactual(?:\s+(?:production\s+)?(?:quantity|qty))?\b"])
    if val is not None:
        changes["actual_quantity"] = val
    val = _quantity_near(text, [r"\bpending(?:\s+(?:production\s+)?(?:quantity|qty))?\b"])
    if val is not None:
        changes["pending_quantity"] = val
    due = _date_near(text, [r"\bdue\s+date\b", r"\bdue\b", r"\bdelivery\s+date\b", r"\bdelivery\b"])
    if due:
        changes["due_date"] = due
    start = _date_near(text, [r"\bstart\s+date\b", r"\bstart\b"])
    if start:
        changes["start_date"] = start
    if re.search(r"\b(operation\s+)?status\b", text, re.IGNORECASE):
        status = None
        for word, canonical in (("completed", "Completed"), ("complete", "Completed"), ("in progress", "In Progress"),
                                ("in-progress", "In Progress"), ("pending", "Pending"), ("on hold", "On Hold"),
                                ("on-hold", "On Hold"), ("hold", "On Hold")):
            if re.search(r"\b" + re.escape(word) + r"\b", text):
                status = canonical
                if word in {"completed", "complete"}:
                    break
        if status:
            changes["operation_status"] = status
    rem = _text_near(text, [r"\bremarks?\b"], r"\s+and\s+(?:due|actual|planned|status|line|remarks)\b")
    if rem:
        changes["remarks"] = rem
    line = _value_after(text, [r"\bproduction\s+line\s*(?:to|as|is|=|:)\s*([^,;]+?)(?:\s+and\s+|$)"])
    if line:
        changes["production_line"] = line.strip()
    return changes


def _add_row_parse(text: str) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    order = extract_order_number(text)
    if order:
        values["order_number"] = order
    material = _value_after(text, [r"\bmaterial(?:\s+(?:number|no\.?|code))?\s*(?:to|as|is|=|:)?\s*([A-Za-z0-9][A-Za-z0-9._/-]*)"])
    if material and material.upper() not in {"TO", "IS", "AND"}:
        values["material_number"] = material
    for field, word in (("planned_quantity", "planned"), ("actual_quantity", "actual"), ("pending_quantity", "pending")):
        val = _quantity_near(text, [r"\b" + word + r"(?:\s+(?:production\s+)?(?:quantity|qty))?\b"])
        if val is not None:
            values[field] = val
    due = _date_near(text, [r"\bdue\s+date\b", r"\bdue\b", r"\bdelivery\s+date\b", r"\bdelivery\b"])
    if due:
        values["due_date"] = due
    start = _date_near(text, [r"\bstart\s+date\b", r"\bstart\b"])
    if start:
        values["start_date"] = start
    line = _value_after(text, [r"\b(?:production\s+)?line\s*(?:to|as|is|=|:)?\s*([A-Za-z0-9 ]+?)(?:\s+(?:and|due|planned|actual|material|remarks)\b|[,;]|$)"])
    if line:
        line = line.strip()
        if re.fullmatch(r"[A-Za-z]", line):
            line = f"Line {line.upper()}"
        values["production_line"] = line
    desc = _value_after(text, [r"\bdescription\s*(?:to|as|is|=|:)\s*([^,;]+?)(?:\s+and\s+(?:due|planned|actual|material|line)\b|$)"])
    if desc:
        values["description"] = desc
    remarks = _value_after(text, [r"\bremarks?\s*(?:to|as|is|=|:)\s*(.+)$"])
    if remarks:
        values["remarks"] = remarks.strip()
    return values


def _status_from_text(text: str) -> str:
    if re.search(r"\bnot[\s-]?started\b", text):
        return "not_started"
    if re.search(r"\bon[\s-]?hold\b|\bblocked\b", text):
        return "on_hold"
    if re.search(r"\bin[\s-]?progress\b|\brunning\b", text):
        return "in_progress"
    if re.search(r"\b(at[\s-]?risk|risk of missing)\b", text):
        return "at_risk"
    if re.search(r"\b(delayed|overdue|late)\b", text):
        return "delayed"
    if re.search(r"\b(completed|complete|finished|closed)\b", text):
        return "completed"
    if re.search(r"\b(open|pending|outstanding|unfinished|not complete)\b", text):
        return "pending"
    return "all"


def route_local(message: str, ctx: ToolContext) -> List[Tuple[str, Dict[str, Any]]]:
    """Map a natural-language command to one or more tool calls. Deterministic and offline."""
    raw = (message or "").strip()
    text = raw.lower()
    t = " " + re.sub(r"\s+", " ", text) + " "
    if not text:
        return [("help", {})]
    excel_ctx = _is_excel_context(text, ctx)
    order_no = extract_order_number(text) or None
    op_no = extract_operation_number(text) or None

    # Greetings and help
    if re.fullmatch(r"(hi|hello|hey|good (morning|afternoon|evening))[!. ]*", text):
        return [("help", {})]
    if re.search(r"\b(help|what can you do|how do you work|show commands|examples?)\b", text):
        return [("help", {})]
    if re.search(r"\b(thank you|thanks)\b", text) and len(text.split()) <= 4:
        return [("clarify", {"message": "You are welcome. Tell me the next planning task whenever you are ready."})]
    if re.search(r"\bapprovals?\b", text) and re.search(r"\b(show|list|pending|awaiting|requests?|center)\b", text) and not re.search(r"\b(update|change|create|prepare)\b", text):
        return [("list_approvals", {"status": "pending"})]
    if re.search(r"\bduplicates?\b", text) and not re.search(r"\b(update|delete|remove)\b", text):
        return [("excel_duplicates", {})]
    if re.search(r"\b(highlight|conditional formatting|conditional format)\b", text) and not re.search(r"\b(update|change|add|delete)\b", text):
        return [("propose_excel_format", {"mode": "overdue" if "overdue" in text else ("all" if "conditional" in text else "conditional")})]
    if re.search(r"\b(update|refresh)\b.*\btoday'?s?\s+production\s+status\b", text) and not _excel_write_parse(text):
        calls: List[Tuple[str, Dict[str, Any]]] = []
        if not xls.list_files(ctx.db):
            calls.append(("create_tracking_workbook", {"title": "Daily Production Tracker"}))
        else:
            calls.append(("excel_read", {}))
        calls.append(("clarify", {"message": "Tell me which row or order to update and the new value. Example: 'Update row 5 actual quantity to 40 in my tracker'."}))
        return calls
    if re.search(r"\b(update|change|set|modify)\b.*\bproduction\s+status\b", text) and not order_no and not op_no and not excel_ctx:
        return [("clarify", {"message": "Which production order or operation should I update, and what is the new status? Example: 'Update operation 0020 on order 10000401 status to Completed'."})]
    if re.search(r"\b(add|append|insert)\b.*\b(production\s+)?records?\b", text) and not excel_ctx:
        values = _add_row_parse(raw)
        if values:
            return [("propose_excel_add_row", {"values": values})]
        return [("clarify", {"message": "Give me the new record values. Example: 'Add a new record: order 10000500, material FG-PUMP-900, planned 100, actual 0, due 2026-12-30, line A'."})]

    # Reports / team updates / KPIs
    report_type = "weekly" if re.search(r"\b(weekly|week|7[\s-]?day)\b", text) else ("monthly" if re.search(r"\b(monthly|month)\b", text) else "daily")
    if re.search(r"\b(report|reports)\b", text) or re.search(r"\b(daily|weekly|monthly)\s+(production\s+)?(summary|summaries)\b", text) \
            or re.search(r"\b(team|management)[\s-]+(status\s+)?(update|updates|report|reports|summary)\b", text) \
            or re.search(r"\bmanagement[\s-]+ready\b", text) or re.search(r"\bproduction\s+summar(y|ies)\b", text):
        if re.search(r"\b(list|show|view)\b.*\breports?\b", text) and not re.search(r"\b(generate|create|prepare|make|produce|build|download|give|today|week|month)\b", text):
            return [("clarify", {"message": "Open the Daily Reports page to see saved reports. Ask me to 'generate today's production report' to create a new one."})]
        return [("generate_report", {"report_type": report_type, "team_update": bool(re.search(r"\b(team|management)\b", text))})]
    if re.search(r"\b(kpis?|key performance)\b", text) and re.search(r"\b(exceptions?|issues?|problems?)\b", text):
        return [("kpis_exceptions", {})]

    # ---------- Excel write proposals (must come before SAP writes) ----------
    if excel_ctx or re.search(r"\b(row|rows|tracker|workbook|sheet)\b", text):
        if re.search(r"\b(add|append|insert|create)\b.*\b(row|record)\b", text) or re.search(r"\b(add|append)\b.*\b(production|order)\b", text):
            values = _add_row_parse(raw)
            if not values:
                return [("clarify", {"message": "Give me the new record values. Example: 'Add a new record to my tracker: order 10000500, material FG-PUMP-900, planned 100, actual 0, due 2026-12-30, line A'."})]
            return [("propose_excel_add_row", {"values": values})]
        if re.search(r"\b(delete|remove)\b.*\brow\b", text):
            m = re.search(r"\brow\s+(\d+)\b", text)
            if not m:
                return [("clarify", {"message": "Which Excel row number should be deleted? Example: 'Delete row 5 from my tracker'."})]
            return [("propose_excel_delete_row", {"row_number": int(m.group(1))})]
        if re.search(r"\b(sort|order)\b", text) and re.search(r"\bby\b", text) and (excel_ctx or re.search(r"\b(sort)\b", text)):
            field_txt = _value_after(text, [r"\bsort(?:\s+(?:my|the|this|current))?(?:\s+(?:tracker|workbook|excel|sheet|spreadsheet|rows?|orders?))*\s+by\s+([a-z ]+?)(?:\s+(?:ascending|descending|in\s+(?:ascending|descending))|$)"]) or ""
            field_txt = re.sub(r"\b(ascending|descending|in|order|please)\b", " ", field_txt).strip()
            key = canonical_field_from_text(field_txt) or canonical_field_from_text(field_txt + " date") or "due_date"
            asc = not bool(re.search(r"\b(desc|descending|latest first|newest first|reverse)\b", text))
            return [("propose_excel_sort", {"field": key, "ascending": asc})]
        if re.search(r"\b(highlight|conditional formatting|conditional format|apply formatting|format)\b", text):
            mode = "conditional"
            if re.search(r"\b(highlight|overdue|late|red)\b", text):
                mode = "all" if "conditional" in text else "overdue"
            return [("propose_excel_format", {"mode": mode})]
        if re.search(r"\b(fill|populate)\b.*\bdates?\b", text):
            start_date = _first_date(text) or _date_near(text, [r"\bstarting\s+(?:from|at)\b", r"\bfrom\b"])
            if not start_date:
                return [("clarify", {"message": "Which date should the fill start from? Example: 'Fill dates starting from 18/11/2026 in my tracker'."})]
            field = "start_date" if re.search(r"\bstart\s+date\b", text) else "due_date"
            return [("propose_excel_fill_dates", {"field": field, "start_date": start_date})]
        bulk_match = re.search(r"\b(update|change|set|mark)\b.*?\b(completed?|closed?|pending|in[\s-]?progress|on[\s-]?hold|not[\s-]?started)\b.*?\b(?:to|as)\s+(closed?|completed?|pending|in[\s-]?progress|on[\s-]?hold|not[\s-]?started)\b", text)
        if bulk_match:
            def _bulk_status(word: str) -> str:
                w = word.lower().replace("-", " ").strip()
                return {"complete": "Completed", "completed": "Completed", "close": "Closed", "closed": "Closed",
                        "pending": "Pending", "in progress": "In Progress", "on hold": "On Hold", "not started": "Not Started"}.get(w, w.title())
            old_status = _bulk_status(bulk_match.group(2))
            new_status = _bulk_status(bulk_match.group(3))
            if old_status != new_status:
                return [("propose_excel_bulk_update", {"field": "operation_status", "match_value": old_status, "new_value": new_status})]
        if re.search(r"\b(revenue|sales\s+value|sales)\b", text) and re.search(r"\b(calculate|calc|show|total|what is|sum)\b", text):
            return [("excel_revenue", {})]
        if re.search(r"\b(total|calculate|calc|sum|summary)\b.*\b(production|quantity|qty|total)\b", text) and not re.search(r"\b(revenue|achievement|pending)\b", text):
            return [("excel_analyze", {})]
        if re.search(r"\b(update|change|modify|set|edit)\b", text) and not re.search(r"\b(operation|op)\s+\d+\b.*\b(sap|status)\b", text):
            changes = _excel_write_parse(raw)
            m = re.search(r"\brow\s+(\d+)\b", text)
            row_number = int(m.group(1)) if m else None
            if changes:
                args: Dict[str, Any] = {"changes": changes}
                if row_number is not None:
                    args["row_number"] = row_number
                if order_no:
                    args["order_number"] = order_no
                return [("propose_excel_update", args)]
            if re.search(r"\b(tracker|workbook|excel|sheet|record|records|status|daily)\b", text):
                calls: List[Tuple[str, Dict[str, Any]]] = []
                if not xls.list_files(ctx.db):
                    calls.append(("create_tracking_workbook", {"title": "Daily Production Tracker"}))
                else:
                    calls.append(("excel_read", {}))
                calls.append(("clarify", {"message": "Tell me which row or order to update and the new value. Example: 'Update row 5 actual quantity to 40 in my tracker' or 'Update order 10000401 actual quantity to 150 in my tracker'."}))
                return calls
        if re.search(r"\b(read|open|show|preview|view|inspect|analy[sz]e)\b", text) and re.search(r"\b(tracker|workbook|excel|file|sheet|spreadsheet)\b", text) and not re.search(r"\b(pending|overdue|duplicate|pivot|achievement|summary|sort|filter)\b", text):
            return [("excel_read", {})]
        if re.search(r"\b(pivot|pivot[\s-]?table|cross[\s-]?tab)\b", text):
            return [("excel_pivot", {})]
        if re.search(r"\b(duplicate|duplicates|duplicated)\b", text):
            return [("excel_duplicates", {})]
        if re.search(r"\b(filter|show|list|find|get)\b.*\bpending\b", text):
            return [("excel_pending_orders", {})]
        if re.search(r"\b(update|modify|existing records?)\b", text) and not _excel_write_parse(text):
            return [("excel_read", {}), ("clarify", {"message": "Tell me which row or order to update and the new value. Example: 'Update row 5 actual quantity to 40 in my tracker'."})]
        if re.search(r"\b(download|save|export|give)\b.*\b(workbook|excel|tracker|file|sheet)\b", text) and not re.search(r"\b(new|create|generate)\b", text):
            return [("excel_download", {})]
        if re.search(r"\b(calculate|calc|what is|show)\b.*\bachievement\b", text):
            return [("excel_achievement", {})]
        if re.search(r"\b(calculate|calc|show|what is|pending quantities)\b.*\bpending\b", text) and not re.search(r"\b(filter|show|list|find|get)\b", text):
            return [("excel_analyze", {})]
        if re.search(r"\b(sort|order)\b.*\bby\b", text):
            field_txt = _value_after(text, [r"\bby\s+([a-z ]+?)(?:\s+(?:ascending|descending)|$)"]) or ""
            key = canonical_field_from_text(field_txt) or "due_date"
            return [("propose_excel_sort", {"field": key, "ascending": not bool(re.search(r"\bdesc", text))})]

    # Create new workbook (new file, additive)
    if re.search(r"\b(create|make|generate|build|new)\b.*\b(tracking\s+)?(workbook|excel\s+template|tracker|excel\s+file|spreadsheet)\b", text) \
            and not re.search(r"\b(update|modify|sort|add|delete|format|highlight)\b", text):
        title = _value_after(text, [r"\b(?:called|named|titled)\s+[\"']?([A-Za-z0-9 _-]+)[\"']?"])
        return [("create_tracking_workbook", {"title": title} if title else {})]
    if re.search(r"\b(generate|create|make)\b.*\bdownloadable\b.*\b(excel|workbook)\b", text) or re.search(r"\bexport\b.*\b(excel|workbook)\b", text):
        return [("create_tracking_workbook", {})]

    # ---------- SAP write proposals ----------
    if re.search(r"\b(update|change|set|modify|mark|put|place|release)\b", text) and re.search(r"\b(operation|op)\b", text) and op_no and not excel_ctx:
        target_order = order_no or ctx.order_hint
        if not target_order:
            return [("clarify", {"message": "Which production order owns this operation? Example: 'Update operation 0020 on order 10000401 status to Completed'."})]
        changes: Dict[str, Any] = {}
        st = _value_after(text, [r"\b(?:status\s+)?(?:to|as)\s+(completed?|in[\s-]?progress|pending|on[\s-]?hold|hold|blocked|open)\b"])
        if st is None and re.search(r"\bstatus\b", text):
            for word, canon in (("completed", "Completed"), ("complete", "Completed"), ("in progress", "In Progress"), ("pending", "Pending"), ("on hold", "On Hold")):
                if re.search(r"\b" + re.escape(word) + r"\b", text):
                    st = canon
                    break
        else:
            st = {"complete": "Completed", "completed": "Completed", "in-progress": "In Progress", "in progress": "In Progress",
                  "pending": "Pending", "open": "Pending", "on-hold": "On Hold", "on hold": "On Hold", "hold": "On Hold",
                  "blocked": "On Hold"}.get((st or "").lower())
        if st:
            changes["status"] = st
        val = _quantity_near(text, [r"\b(?:actual|produced)(?:\s+(?:quantity|qty))?\b"])
        if val is not None:
            changes["actual_qty"] = val
        wc = _value_after(raw, [r"\bwork\s*cent(?:er|re)\s*(?:to|as|is|=|:)\s*([A-Za-z0-9_-]+)"])
        if wc:
            changes["work_center"] = wc
        desc = _text_near(raw, [r"\bdescription\b"], r"\s+and\s+(?:status|actual|work)\b")
        if desc:
            changes["description"] = desc
        if changes:
            return [("propose_sap_operation_update", {"order_number": target_order, "operation_number": op_no, "changes": changes})]
        return [("clarify", {"message": "What should change on the operation? Example: 'Update operation 0020 on order 10000401 status to Completed' or 'Set operation 0020 actual quantity to 50 on order 10000401'."})]
    if re.search(r"\b(update|change|set|modify|put|place|release)\b", text) and re.search(r"\border", text) and not excel_ctx:
        if not order_no:
            return [("clarify", {"message": "Which production order should I change, and what is the new value? Example: 'Update actual quantity of order 10000401 to 150'."})]
        changes = {}
        for field, kw in (
            ("actual_quantity", r"\bactual(?:\s+(?:production\s+)?(?:quantity|qty))?\b"),
            ("planned_quantity", r"\bplanned(?:\s+(?:production\s+)?(?:quantity|qty))?\b"),
        ):
            val = _quantity_near(text, [kw])
            if val is not None:
                changes[field] = val
        due = _date_near(text, [r"\bdue\s+date\b", r"\bdue\b", r"\bdelivery\s+date\b", r"\bdelivery\b"])
        if due:
            changes["due_date"] = due
        start = _date_near(text, [r"\bstart\s+date\b"])
        if start:
            changes["start_date"] = start
        rem = _text_near(raw, [r"\bremarks?\b"], r"\s+and\s+(?:due|actual|planned|start|status)\b")
        if rem:
            changes["remarks"] = rem
        if re.search(r"\b(put|place|set)\b.*\bon[\s-]?hold\b|\bblock\b", text):
            changes["raw_status"] = "HOLD"
        elif re.search(r"\brelease\b", text):
            changes["raw_status"] = "REL"
        if changes:
            return [("propose_sap_order_update", {"order_number": order_no, "changes": changes})]
        return [("clarify", {"message": "What should change on the order? Example: 'Update actual quantity of order 10000401 to 150' or 'Change due date of order 10000401 to 2026-12-30'."})]

    # ---------- SAP sync ----------
    if re.search(r"\b(fetch|sync|synchroni[sz]e|pull|refresh|load|retrieve|get)\b", text) and (
            "sap" in text or re.search(r"\btoday'?s?\s+production\s+orders?\b", text) or re.search(r"\bproduction\s+orders?\s+from\s+sap\b", text)):
        return [("sync_sap_orders", {})]
    if re.fullmatch(r"\s*(fetch|sync|refresh)\s+(today'?s?\s+)?(orders?|production)\s*\.?\s*", text):
        return [("sync_sap_orders", {})]

    # ---------- Excel read / analyze ----------
    if excel_ctx and re.search(r"\b(list|show|what)\b.*\b(files?|workbooks?|trackers?)\b", text):
        return [("excel_list_files", {})]
    if excel_ctx or re.search(r"\b(excel|workbook|tracker|spreadsheet)\b", text):
        if re.search(r"\b(pivot|pivot[\s-]?table|cross[\s-]?tab)\b", text):
            return [("excel_pivot", {})]
        if re.search(r"\b(duplicate|duplicates)\b", text):
            return [("excel_duplicates", {})]
        if re.search(r"\b(filter|show|list|find|get)\b.*\bpending\b", text):
            return [("excel_pending_orders", {})]
        if re.search(r"\b(highlight|conditional formatting|overdue)\b", text) and re.search(r"\b(highlight|conditional|formatting|tracker|excel|workbook|sheet)\b", text):
            return [("propose_excel_format", {"mode": "overdue" if "overdue" in text else "conditional"})]
        if re.search(r"\bsort\b.*\bby\b", text):
            field_txt = _value_after(text, [r"\bby\s+([a-z ]+?)(?:\s+(?:ascending|descending)|$)"]) or "due date"
            key = canonical_field_from_text(field_txt) or canonical_field_from_text(field_txt + " date") or "due_date"
            return [("propose_excel_sort", {"field": key, "ascending": not bool(re.search(r"\bdesc", text))})]
        if re.search(r"\b(calculate|calc|show|what is)\b.*\bachievement\b", text):
            return [("excel_achievement", {})]
        if re.search(r"\b(read|open|show|preview|view|analy[sz]e|uploaded)\b", text) or re.search(r"\b(tracker|workbook|excel|file)\b", text):
            if not re.search(r"\b(update|add|delete|sort|format|highlight|filter|pending|duplicate|pivot|achievement)\b", text):
                return [("excel_read", {})]

    # ---------- Planning ----------
    if re.search(r"\b(fill|populate)\b.*\bdates?\b", text):
        start_date = _first_date(text) or _date_near(text, [r"\bstarting\s+(?:from|at)\b", r"\bfrom\b"])
        if not start_date:
            return [("clarify", {"message": "Which date should the fill start from? Example: 'Fill dates starting from 18/11/2026 in my tracker'."})]
        field = "start_date" if re.search(r"\bstart\s+date\b", text) else "due_date"
        return [("propose_excel_fill_dates", {"field": field, "start_date": start_date})]
    bulk_match = re.search(r"\b(update|change|set|mark)\b.*?\b(completed?|closed?|pending|in[\s-]?progress|on[\s-]?hold|not[\s-]?started)\b.*?\b(?:to|as)\s+(closed?|completed?|pending|in[\s-]?progress|on[\s-]?hold|not[\s-]?started)\b", text)
    if bulk_match and not order_no:
        def _bulk_status_plan(word: str) -> str:
            w = word.lower().replace("-", " ").strip()
            return {"complete": "Completed", "completed": "Completed", "close": "Closed", "closed": "Closed",
                    "pending": "Pending", "in progress": "In Progress", "on hold": "On Hold", "not started": "Not Started"}.get(w, w.title())
        old_status = _bulk_status_plan(bulk_match.group(2))
        new_status = _bulk_status_plan(bulk_match.group(3))
        if old_status != new_status:
            return [("propose_excel_bulk_update", {"field": "operation_status", "match_value": old_status, "new_value": new_status})]
    if re.search(r"\b(revenue|sales\s+value|sales)\b", text):
        return [("excel_revenue", {})]
    if re.search(r"\btoday'?s?\s+production\s+orders?\b", text) and not re.search(r"\b(fetch|sync|synchroni[sz]e|pull|refresh|load|retrieve|get)\b", text):
        return [("list_orders", {"status": "open"})]
    if re.search(r"\b(daily|shift[\s-]?wise|shift)\b.*\b(target|targets|plan)\b", text) or re.search(r"\bproduction\s+targets?\b", text):
        return [("daily_production_targets", {})]
    if re.search(r"\b(tomorrow'?s?|next[\s-]?day)\b.*\b(plan|production|schedule|targets?)\b", text) or re.search(r"\bplan\s+for\s+tomorrow\b", text):
        return [("tomorrow_plan", {})]
    if re.search(r"\brouting\b", text) or (re.search(r"\bwork\s*cent(?:er|re)\b", text) and re.search(r"\b(load|loading|capacity|info|information|show|list|status|utilisation|utilization)\b", text)):
        calls: List[Tuple[str, Dict[str, Any]]] = []
        if re.search(r"\brouting\b", text):
            calls.append(("routing_info", {"order_number": order_no} if order_no else {}))
        if re.search(r"\bwork\s*cent(?:er|re)\b", text):
            calls.append(("work_center_loading", {}))
        return calls
    if re.search(r"\btotal\s+production\s+(quantity|qty|total)\b", text) or re.search(r"\b(calculate|calc|sum)\b.*\bproduction\s+(quantity|qty|total)\b", text):
        return [("excel_analyze", {})] if xls.list_files(ctx.db) else [("compare_plan_actual", {})]
    if re.search(r"\bmaterial\b", text) and re.search(r"\b(availab|stock|shortage|short|ready|retrieve|get|show|check)\b", text):
        return [("material_availability", {"order_number": order_no} if order_no else {})]
    if re.search(r"\b(revised|revise|suggest|new|updated|recommend\w*)\b.*\b(priority|priorities|sequence|schedule)\b", text):
        return [("revised_priority", {})]
    if re.search(r"\b(prioriti[sz]e|priority list|priorities|which orders? first|what should we (produce|run|make) first)\b", text):
        return [("prioritize_orders", {})]
    if re.search(r"\b(today'?s?\s+production\s+plan|today'?s?\s+plan|production\s+plan\s+for\s+today|plan\s+for\s+today)\b", text):
        return [("today_plan", {})]
    if re.search(r"\b(bottleneck|bottlenecks|constraint|constraints)\b", text):
        return [("bottleneck_analysis", {})]
    if re.search(r"\b(compare|comparison|versus|vs\.?|against)\b.*\b(yesterday|yday)\b", text) or (re.search(r"\byesterday\b", text) and re.search(r"\btoday\b", text) and "report" not in text):
        return [("compare_days", {})]
    if re.search(r"\bcapacity\b", text):
        return [("capacity_analysis", {})]
    if re.search(r"\b(missing|inconsistent|inconsistency|data quality|incomplete data|data issues?|master data|bad data)\b", text):
        return [("data_quality", {})]
    if re.search(r"\b(remaining|balance|left)\b.*\b(quantity|qty|production|to produce)\b", text) or re.search(r"\bremaining\s+(production\s+)?quantity\b", text):
        return [("remaining_quantity", {})]
    if re.search(r"\b(at[\s-]?risk|risk of missing|miss(?:ing)? (?:the |their )?delivery|delivery risk)\b", text):
        return [("risk_orders", {})]
    if re.search(r"\b(overdue|past due|late orders?|delayed orders?)\b", text) and not re.search(r"\b(highlight|format|excel|tracker|workbook)\b", text):
        return [("overdue_orders", {})]

    # ---------- SAP read queries ----------
    if re.search(r"\blast\s+completed\s+operation", text) or (re.search(r"\blast\b.*\boperation\b.*\bcomplet", text)):
        return [("last_completed_operations", {"order_number": order_no} if order_no else {})]
    if re.search(r"\bnext\s+pending\s+operation", text) or re.search(r"\bnext\b.*\boperation\b.*\bpending", text):
        return [("next_pending_operations", {"order_number": order_no} if order_no else {})]
    if re.search(r"\b(compare|comparison|vs\.?|versus)\b.*\b(planned|plan)\b.*\b(actual|produced)\b", text) or re.search(r"\bplanned\s+(?:vs\.?|versus|and|against|to)\s+actual\b", text):
        return [("compare_plan_actual", {"order_number": order_no} if order_no else {})]
    ref_order = order_no or (ctx.order_hint if re.search(r"\b(its|this order|that order|the same order)\b", text) else None)
    if (re.search(r"\b(details?|detail)\b", text) and ("order" in text or ref_order)) or (ref_order and re.search(r"\b(show|get|tell me about|view|open|status of)\b", text) and not re.search(r"\b(update|change|set|delete|add|sort|highlight|pending|completed|open|delayed|last|next|operations?)\b", text)):
        if ref_order:
            return [("get_order_details", {"order_number": ref_order})]
        return [("clarify", {"message": "Which production order do you want to see? Example: 'Show details of order 10000401'."})]
    if re.search(r"\boperations?\b", text) and re.search(r"\b(status|tracking|progress|operation[\s-]?wise|show|list|pending|all|report)\b", text):
        return [("get_operation_status", {"order_number": ref_order} if ref_order else {})]
    if ("order" in text or "orders" in text) and re.search(r"\b(show|list|find|get|retrieve|see|all|open|pending|completed|delayed|which)\b", text):
        status = _status_from_text(text)
        search = order_no if order_no else None
        sort = "due_date" if re.search(r"\b(sort|sorted|order(?:ed)? by|by delivery|by due)\b", text) else "priority"
        if re.search(r"\b(sort|sorted|order(?:ed)? by)\b.*\b(delivery|due)\b", text):
            return [("list_orders", {"status": status if status != "all" else "open", "sort": "due_date", "search": search})]
        if re.search(r"\b(by delivery date|by due date|delivery date order)\b", text) and re.search(r"\bsort\b", text):
            return [("list_orders", {"status": status if status != "all" else "open", "sort": "due_date", "search": search})]
        if status != "all" or "all" in text or "production orders" in text or "orders" in text:
            return [("list_orders", {"status": status, "sort": sort, "search": search})]
    if re.search(r"\b(open|pending|completed|delayed)\s+(production\s+)?orders?\b", text):
        return [("list_orders", {"status": _status_from_text(text)})]

    # KPIs and achievement
    if re.search(r"\b(kpis?|key performance|production achievement|achievement)\b", text):
        return [("production_kpi", {})]
    if re.search(r"\bduplicate\b", text):
        return [("excel_duplicates", {})]
    if re.search(r"\bpending\s+(orders?|quantity|quantities)\b", text):
        if re.search(r"\b(calculate|calc|quantit)\b", text):
            return [("compare_plan_actual", {})]
        return [("list_orders", {"status": "pending"})]

    return [("clarify", {"message": "I did not fully understand that command. " + HELP_TEXT})]
