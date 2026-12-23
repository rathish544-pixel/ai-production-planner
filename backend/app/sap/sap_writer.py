"""SAP write preparation and execution.

Every function here is called only by the approval executor after explicit user approval.
Live writes go through the adapter and are verified by reading the record back.
Demo writes change the local, clearly labelled demo mirror and are never reported as live SAP.
"""
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from .. import models
from ..services import planning_engine as pe
from ..services.planner_service import get_rules, recompute_order_fields
from .sap_connection import BaseSAPAdapter, SAPWriteError

ORDER_FIELDS = {"planned_quantity", "actual_quantity", "due_date", "start_date", "remarks", "description", "raw_status"}
OPERATION_FIELDS = {"status", "actual_qty", "description", "work_center"}
VALID_OPERATION_STATUSES = ["Pending", "In Progress", "Completed", "On Hold"]


def normalize_operation_status_input(value: Any) -> str:
    s = str(value or "").strip().lower().replace("_", " ").replace("-", " ")
    mapping = {
        "pending": "Pending", "open": "Pending", "not started": "Pending",
        "in progress": "In Progress", "inprocess": "In Progress", "started": "In Progress", "running": "In Progress",
        "completed": "Completed", "complete": "Completed", "done": "Completed", "finished": "Completed", "teco": "Completed",
        "on hold": "On Hold", "hold": "On Hold", "blocked": "On Hold",
    }
    if s not in mapping:
        raise SAPWriteError("Operation status must be one of: Pending, In Progress, Completed, On Hold.")
    return mapping[s]


def validate_order_changes(changes: Dict[str, Any]) -> Dict[str, Any]:
    clean: Dict[str, Any] = {}
    for field, value in changes.items():
        if field not in ORDER_FIELDS:
            raise SAPWriteError(f"Field '{field}' cannot be updated on a production order.")
        if field in {"planned_quantity", "actual_quantity"}:
            num = pe.safe_float(value)
            if str(value).strip() == "" or num < 0:
                raise SAPWriteError(f"{field.replace('_', ' ').title()} must be a number that is zero or higher.")
            clean[field] = round(num, 4)
        elif field in {"due_date", "start_date"}:
            d = pe.safe_date(value)
            if not d:
                raise SAPWriteError(f"{field.replace('_', ' ').title()} must be a valid date (YYYY-MM-DD).")
            clean[field] = d.isoformat()
        elif field == "raw_status":
            clean[field] = str(value).strip().upper()
        else:
            clean[field] = str(value).strip()
    if not clean:
        raise SAPWriteError("No changes were provided.")
    return clean


def validate_operation_changes(changes: Dict[str, Any]) -> Dict[str, Any]:
    clean: Dict[str, Any] = {}
    for field, value in changes.items():
        if field not in OPERATION_FIELDS:
            raise SAPWriteError(f"Field '{field}' cannot be updated on an operation.")
        if field == "status":
            clean[field] = normalize_operation_status_input(value)
        elif field == "actual_qty":
            num = pe.safe_float(value)
            if str(value).strip() == "" or num < 0:
                raise SAPWriteError("Actual quantity must be a number that is zero or higher.")
            clean[field] = round(num, 4)
        else:
            clean[field] = str(value).strip()
    if not clean:
        raise SAPWriteError("No changes were provided.")
    return clean


def check_live_write_support(adapter: BaseSAPAdapter, kind: str, changes: Dict[str, Any]) -> None:
    """Block live destructive status changes and reject unwritable OData fields before anything is sent."""
    if adapter.mode != "live":
        return
    if kind == "order" and "raw_status" in changes:
        raise SAPWriteError(
            "Live SAP order status changes (release, hold, cancel, close or delete) are blocked in this app. "
            "Use the approved SAP GUI process instead. No change was sent to SAP."
        )
    if adapter.name != "odata":
        return
    write_map = adapter.order_write_map if kind == "order" else adapter.op_write_map
    unsupported = [f for f in changes if f not in write_map and not (kind == "operation" and f == "status" and "status" in write_map)]
    if unsupported:
        hint = ("Confirm the writable field with your SAP team and set SAP_ORDER_WRITE_MAP." if kind == "order"
                else "API_PRODUCTION_ORDER_2_SRV does not normally allow direct operation status or yield changes. "
                     "Configure an approved confirmation/middleware endpoint or the GUI runner, or set SAP_OP_WRITE_MAP.")
        raise SAPWriteError("Live SAP OData is not configured to write: " + ", ".join(unsupported) + ". " + hint)


def _apply_changes_to_order(order: models.ProductionOrder, changes: Dict[str, Any]) -> None:
    for field, value in changes.items():
        if field in {"due_date", "start_date"}:
            setattr(order, field, pe.safe_date(value))
        elif field in {"planned_quantity", "actual_quantity"}:
            setattr(order, field, max(pe.safe_float(value), 0.0))
        else:
            setattr(order, field, value)


def apply_demo_order_update(db: Session, order: models.ProductionOrder, changes: Dict[str, Any], user_email: str) -> Dict[str, Any]:
    clean = validate_order_changes(changes)
    _apply_changes_to_order(order, clean)
    order.data_version += 1
    order.updated_by = user_email
    recompute_order_fields(order, get_rules(db), date.today())
    db.flush()
    return {"status": "success", "mode": "demo", "demo": True, "order_number": order.order_number,
            "verified": True, "written": clean, "new_data_version": order.data_version,
            "note": "SAP Demo Mode: the local synthetic demo record was updated. No live SAP system was changed."}


def apply_demo_operation_update(db: Session, order: models.ProductionOrder, op: models.ProductionOperation,
                                changes: Dict[str, Any], user_email: str) -> Dict[str, Any]:
    clean = validate_operation_changes(changes)
    rules = get_rules(db)
    if order.status == "Completed" or any(m in (order.raw_status or "").upper() for m in ("TECO", "CLSD", "CLOSED")):
        raise SAPWriteError("This production order is technically complete. Its operations cannot be changed.")
    ops = sorted(order.operations, key=lambda o: o.sequence)
    is_last = bool(ops) and ops[-1].id == op.id
    old_status = op.status
    if "description" in clean:
        op.description = clean["description"]
    if "work_center" in clean:
        op.work_center = clean["work_center"]
    if "actual_qty" in clean:
        op.actual_qty = clean["actual_qty"]
    if "status" in clean:
        new_status = clean["status"]
        if new_status == "Completed":
            earlier_unfinished = [o.operation_number for o in ops if o.sequence < op.sequence and o.status != "Completed"]
            if earlier_unfinished:
                raise SAPWriteError("Earlier operations are not complete: " + ", ".join(earlier_unfinished) +
                                    ". Complete them first, then complete this operation.")
            op.status = "Completed"
            op.actual_qty = op.planned_qty if "actual_qty" not in clean else max(clean["actual_qty"], op.planned_qty)
        elif new_status == "Pending":
            op.status = "Pending"
            op.actual_qty = 0.0
        else:
            op.status = new_status
            if "actual_qty" not in clean and op.actual_qty > op.planned_qty:
                op.actual_qty = op.planned_qty
    if "actual_qty" in clean and op.actual_qty > op.planned_qty and op.planned_qty > 0 and "status" not in clean:
        raise SAPWriteError("Actual quantity cannot be higher than the planned operation quantity.")
    op.data_version += 1
    op.updated_at = models.utcnow()

    # Header follow-up rules for the demo mirror.
    if all(o.status == "Completed" for o in ops):
        order.actual_quantity = order.planned_quantity
        order.raw_status = "TECO"
    else:
        if is_last and "actual_qty" in clean and op.status != "Completed":
            order.actual_quantity = min(clean["actual_qty"], order.planned_quantity)
        if any(m in (order.raw_status or "").upper() for m in ("HOLD", "BLOCK", "LOCK")) and not any(o.status == "On Hold" for o in ops):
            order.raw_status = "REL"
    order.data_version += 1
    order.updated_by = user_email
    recompute_order_fields(order, rules, date.today())
    db.flush()
    return {"status": "success", "mode": "demo", "demo": True, "order_number": order.order_number,
            "operation_number": op.operation_number, "verified": True, "written": clean,
            "previous_operation_status": old_status, "new_operation_status": op.status,
            "order_status": order.status, "order_actual_quantity": order.actual_quantity,
            "note": "SAP Demo Mode: the local synthetic demo operation was updated. No live SAP system was changed."}


def execute_live_order_update(adapter: BaseSAPAdapter, order_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    check_live_write_support(adapter, "order", changes)
    return adapter.update_order(order_number, changes)


def execute_live_operation_update(adapter: BaseSAPAdapter, order_number: str, operation_number: str,
                                  changes: Dict[str, Any]) -> Dict[str, Any]:
    check_live_write_support(adapter, "operation", changes)
    return adapter.update_operation(order_number, operation_number, changes)
