"""Human approval workflow: propose, edit, approve, reject, execute, verify, audit.

Key guarantees:
- Every company-data write (SAP or Excel) creates a pending proposal. Nothing is written before approval.
- A proposal stores a fingerprint of the exact source state it was built from.
- At approval time the fingerprint is checked again. Changed source data invalidates the proposal.
- Execution is verified by reading the result back. Failures are recorded, never reported as success.
"""
import hashlib
import json
import logging
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from .. import models
from ..config import settings
from ..sap.sap_connection import SAPError, SAPNotConfigured, get_adapter, get_sap_status
from ..sap.sap_writer import (apply_demo_operation_update, apply_demo_order_update, check_live_write_support,
                              execute_live_operation_update, execute_live_order_update, normalize_operation_status_input,
                              validate_operation_changes, validate_order_changes)
from . import excel_engine as xe
from . import planning_engine as pe
from .audit_service import iso_utc, log_action
from .planner_service import get_order_row, get_rules, order_snapshot, recompute_order_fields

SAP_ORDER_LABELS = {
    "planned_quantity": "Planned Quantity", "actual_quantity": "Actual Quantity", "due_date": "Due Date",
    "start_date": "Start Date", "remarks": "Remarks", "description": "Description", "raw_status": "Source Status",
}
SAP_OPERATION_LABELS = {
    "status": "Operation Status", "actual_qty": "Actual Quantity", "description": "Operation Description",
    "work_center": "Work Center",
}


logger = logging.getLogger(__name__)


class ApprovalError(Exception):
    pass


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _show(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _parse_date_text(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    d = pe.safe_date(value)
    if d:
        return d.isoformat()
    text = str(value).strip()
    return text or None


def _num_text(value: Any) -> str:
    return _show(pe.safe_float(value))


# ---------------------------------------------------------------------------
# Fingerprints and source state
# ---------------------------------------------------------------------------

def _order_state(order: models.ProductionOrder, fields: List[str]) -> Dict[str, Any]:
    snap = order_snapshot(order)
    state = {"data_version": order.data_version}
    for f in fields + ["data_version"]:
        state[f] = snap.get(f, getattr(order, f, ""))
    state["updated_at"] = order.updated_at.isoformat() if order.updated_at else ""
    return state


def _operation_state(order: models.ProductionOrder, op: models.ProductionOperation, fields: List[str]) -> Dict[str, Any]:
    state = {
        "order_data_version": order.data_version,
        "operation_data_version": op.data_version,
        "order_number": order.order_number,
        "operation_number": op.operation_number,
        "operation_status": op.status,
        "updated_at": op.updated_at.isoformat() if op.updated_at else "",
    }
    for f in fields:
        key = f if hasattr(op, f) else ("actual_qty" if f == "actual_qty" else f)
        if f in {"description"}:
            key = "description"
        state[f] = getattr(op, key, None)
    return state


def _excel_state(file: models.UploadedFile, sheet_name: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    path = settings.upload_dir / file.stored_name
    try:
        content_hash = xe.file_sha256(path) if path.exists() else "missing"
    except OSError:
        content_hash = "unreadable"
    state = {"file_id": file.id, "version": file.current_version, "stored_name": file.stored_name,
             "file_sha256": content_hash, "sheet_name": sheet_name, "header_row": file.header_row,
             "mapping": file.mapping_json}
    if extra:
        state.update(extra)
    return state


def _excel_fingerprint(file: models.UploadedFile, sheet_name: str, extra: Optional[Dict[str, Any]] = None) -> str:
    return _hash(_excel_state(file, sheet_name, extra))


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def approval_to_dict(a: models.ApprovalRequest) -> Dict[str, Any]:
    return {
        "id": a.id,
        "title": a.title,
        "action_type": a.action_type,
        "target_type": a.target_type,
        "target_id": a.target_id,
        "target_name": a.target_name,
        "summary": a.summary,
        "payload": a.changes_json or {},
        "before": a.before_json or {},
        "after": a.after_json or {},
        "source_version": a.source_version,
        "status": a.status,
        "revision": a.revision,
        "execution_result": a.execution_result or {},
        "error_message": a.error_message or "",
        "decision_note": a.decision_note or "",
        "created_by": a.user_id,
        "created_at": iso_utc(a.created_at),
        "decided_at": iso_utc(a.decided_at),
        "decided_by": a.decided_by,
        "executed_at": iso_utc(a.executed_at),
        "diff": [{"id": c.id, "entity_type": c.entity_type, "entity_key": c.entity_key, "field": c.field,
                  "before": c.before_value, "after": c.after_value} for c in a.changes],
        "can_edit": a.status == "pending" and a.action_type in {
            "sap_order_update", "sap_operation_update", "excel_update_cells", "excel_add_row"},
    }


def _get_approval(db: Session, approval_id: str) -> Optional[models.ApprovalRequest]:
    return db.scalars(select(models.ApprovalRequest).options(selectinload(models.ApprovalRequest.changes))
                      .where(models.ApprovalRequest.id == approval_id)).first()


def list_approvals(db: Session, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    stmt = select(models.ApprovalRequest).options(selectinload(models.ApprovalRequest.changes)).order_by(models.ApprovalRequest.created_at.desc())
    if status and status != "all":
        stmt = stmt.where(models.ApprovalRequest.status == status)
    rows = db.scalars(stmt.limit(limit)).all()
    return [approval_to_dict(a) for a in rows]


# ---------------------------------------------------------------------------
# Create proposal helpers
# ---------------------------------------------------------------------------

def _create_approval(db: Session, user: models.User, *, title: str, action_type: str, target_type: str,
                     target_id: str, target_name: str, summary: str, payload: Dict[str, Any], before: Dict[str, Any],
                     after: Dict[str, Any], fingerprint: str, source_version: str,
                     diff_rows: List[Dict[str, str]]) -> models.ApprovalRequest:
    approval = models.ApprovalRequest(
        user_id=user.id, title=title, action_type=action_type, target_type=target_type, target_id=target_id,
        target_name=target_name, summary=summary, changes_json=payload, before_json=before, after_json=after,
        source_version=source_version, source_fingerprint=fingerprint, status="pending",
    )
    db.add(approval)
    db.flush()
    for row in diff_rows:
        db.add(models.ApprovalChange(
            approval_id=approval.id, entity_type=row.get("entity_type", target_type),
            entity_key=row.get("entity_key", target_name), field=row["field"],
            before_value=row.get("before", ""), after_value=row.get("after", ""),
        ))
    log_action(db, "approval_requested", user_id=user.id, user_email=user.email, entity_type=target_type,
               entity_id=target_id, details={"approval_id": approval.id, "action_type": action_type,
                                             "title": title, "changes": payload.get("changes") or payload.get("values") or {}})
    db.commit()
    return _get_approval(db, approval.id)


def _live_adapter_for_write(db: Session, kind: str, changes: Dict[str, Any]):
    try:
        adapter = get_adapter(db)
    except SAPNotConfigured as exc:
        raise ApprovalError(str(exc)) from exc
    if adapter.mode == "live":
        missing = adapter.missing_config()
        if missing:
            raise ApprovalError("SAP Live Mode is not configured. Missing: " + ", ".join(missing) +
                                ". No proposal was created and nothing was sent to SAP.")
        try:
            check_live_write_support(adapter, kind, changes)
        except SAPError as exc:
            raise ApprovalError(str(exc)) from exc
    return adapter


def _live_source_hash(adapter, kind: str, order_number: str, operation_number: Optional[str] = None) -> str:
    """Hash the current live SAP record so a proposal is bound to the real SAP state, not only the local cache."""
    if adapter.mode != "live":
        return ""
    try:
        raw = (adapter.read_order_raw(order_number) if kind == "order"
               else adapter.read_operation_raw(order_number, operation_number))
    except SAPError as exc:
        raise ApprovalError(f"Could not read the current SAP record: {exc}") from exc
    return _hash(raw or {})


def propose_sap_order_update(db: Session, user: models.User, order_number: str, changes: Dict[str, Any]) -> models.ApprovalRequest:
    order = get_order_row(db, order_number)
    if not order:
        raise ApprovalError(f"Production order {order_number} was not found.")
    clean = validate_order_changes(changes)
    adapter = _live_adapter_for_write(db, "order", clean)
    live_hash = _live_source_hash(adapter, "order", order.order_number)
    before = {f: _show(order_snapshot(order).get(f, "")) for f in clean}
    effective = {f: v for f, v in clean.items() if _show(v) != before[f]}
    if not effective:
        raise ApprovalError("No effective changes: the proposed values equal the current values.")
    after = {f: _show(v) for f, v in effective.items()}
    diff = [{"entity_type": "Production Order", "entity_key": order.order_number,
             "field": SAP_ORDER_LABELS.get(f, f), "before": before[f], "after": after[f]} for f in effective]
    fingerprint = _hash(_order_state(order, list(effective.keys())))
    title = f"Update SAP production order {order.order_number}"
    summary = (f"Proposed change to order {order.order_number} ({order.description}). "
               f"Review the affected fields. Nothing is sent to SAP until you approve.")
    payload = {"order_number": order.order_number, "changes": effective}
    if live_hash:
        payload["_live_hash"] = live_hash
    return _create_approval(db, user, title=title, action_type="sap_order_update", target_type="production_order",
                            target_id=order.order_number, target_name=order.order_number, summary=summary,
                            payload=payload, before={"values": before}, after={"values": after},
                            fingerprint=fingerprint, source_version=str(order.data_version), diff_rows=diff)


def propose_sap_operation_update(db: Session, user: models.User, order_number: str, operation_number: str,
                                 changes: Dict[str, Any]) -> models.ApprovalRequest:
    order = db.scalars(select(models.ProductionOrder).options(selectinload(models.ProductionOrder.operations))
                       .where(models.ProductionOrder.order_number == str(order_number))).first()
    if not order:
        raise ApprovalError(f"Production order {order_number} was not found.")
    op = next((o for o in order.operations if o.operation_number == str(operation_number)), None)
    if not op:
        raise ApprovalError(f"Operation {operation_number} was not found on order {order_number}.")
    if order.status == "Completed" or any(m in (order.raw_status or "").upper() for m in ("TECO", "CLSD", "CLOSED")):
        raise ApprovalError("This order is technically complete. Its operations cannot be changed in the planner.")
    clean = validate_operation_changes(changes)
    adapter = _live_adapter_for_write(db, "operation", clean)
    live_hash = _live_source_hash(adapter, "operation", order.order_number, op.operation_number)
    current = {"status": op.status, "actual_qty": _num_text(op.actual_qty), "description": op.description,
               "work_center": op.work_center}
    before = {f: current[f] for f in clean}
    effective = {f: v for f, v in clean.items() if _show(v) != before[f]}
    if not effective:
        raise ApprovalError("No effective changes: the proposed values equal the current values.")
    after = {f: _show(v) for f, v in effective.items()}
    key = f"{order.order_number} / {op.operation_number}"
    diff = [{"entity_type": "Production Operation", "entity_key": f"Operation {op.operation_number}",
             "field": SAP_OPERATION_LABELS.get(f, f), "before": before[f], "after": after[f]} for f in effective]
    fingerprint = _hash(_operation_state(order, op, list(effective.keys())))
    payload = {"order_number": order.order_number, "operation_number": op.operation_number, "changes": effective}
    if live_hash:
        payload["_live_hash"] = live_hash
    title = f"Update operation {op.operation_number} on order {order.order_number}"
    summary = (f"Proposed change to operation {op.operation_number} - {op.description} on order {order.order_number}. "
               f"Nothing is sent to SAP until you approve.")
    return _create_approval(db, user, title=title, action_type="sap_operation_update", target_type="operation",
                            target_id=key, target_name=key, summary=summary, payload=payload,
                            before={"values": before}, after={"values": after}, fingerprint=fingerprint,
                            source_version=f"{order.data_version}:{op.data_version}", diff_rows=diff)


def _excel_row_preview(file: models.UploadedFile, sheet_name: str) -> Dict[str, Any]:
    path = settings.upload_dir / file.stored_name
    if not path.exists():
        raise ApprovalError("The workbook file is missing on disk.")
    try:
        return xe.read_preview(path, sheet_name, file.header_row, file.mapping_json, limit=xe.MAX_ROWS)
    except xe.ExcelEngineError as exc:
        raise ApprovalError(str(exc)) from exc


def _find_row(preview: Dict[str, Any], row_number: int) -> Dict[str, Any]:
    for row in preview["rows"]:
        if row["row_number"] == int(row_number):
            return row
    raise ApprovalError(f"Row {row_number} was not found in the workbook.")


def _clean_excel_changes(changes: Dict[str, Any], mapping: Dict[str, Optional[str]]) -> Dict[str, Any]:
    mapped = set(k for k in mapping.values() if k)
    if not changes:
        raise ApprovalError("No cell changes were provided.")
    clean: Dict[str, Any] = {}
    for field, value in changes.items():
        if field not in xe.FIELDS:
            raise ApprovalError(f"Unknown field '{field}'.")
        if field not in mapped:
            raise ApprovalError(f"Column for '{xe.CANONICAL_LABELS.get(field, field)}' is not mapped. Update the mapping first.")
        try:
            coerced = xe.coerce_value(field, value)
        except xe.ExcelEngineError as exc:
            raise ApprovalError(str(exc)) from exc
        clean[field] = coerced
    return clean


def propose_excel_update(db: Session, user: models.User, file: models.UploadedFile, sheet_name: str,
                         row_number: int, changes: Dict[str, Any]) -> models.ApprovalRequest:
    clean = _clean_excel_changes(changes, file.mapping_json or {})
    preview = _excel_row_preview(file, sheet_name)
    row = _find_row(preview, row_number)
    before: Dict[str, str] = {}
    after: Dict[str, str] = {}
    effective: Dict[str, Any] = {}
    diff = []
    for field, value in clean.items():
        old = row["cells"].get(str(_column_of(file.mapping_json, field)), None)
        old_text = _show(old)
        new_text = _show(_cell_text(value))
        if old_text != new_text:
            effective[field] = _payload_value(value)
            before[field] = old_text
            after[field] = new_text
            diff.append({"entity_type": "Excel Row", "entity_key": f"{sheet_name}!{row_number}",
                         "field": xe.CANONICAL_LABELS.get(field, field), "before": old_text, "after": new_text})
    if not effective:
        raise ApprovalError("No effective changes: the proposed values equal the current cell values.")
    order_no = str(row["values"].get("order_number") or f"row {row_number}")
    payload = {"file_id": file.id, "sheet_name": sheet_name, "row_number": int(row_number), "changes": effective}
    title = f"Update Excel row {row_number} in {file.filename}"
    summary = (f"Proposed cell update in '{sheet_name}', row {row_number} ({(row['values'] or {}).get('order_number') or 'no order number'}). "
               f"A new workbook version will be created. Version {file.current_version} stays unchanged.")
    extra = {"row_number": int(row_number), "before": {f: before[f] for f in effective}}
    fingerprint = _excel_fingerprint(file, sheet_name, extra)
    return _create_approval(db, user, title=title, action_type="excel_update_cells", target_type="excel_file",
                            target_id=file.id, target_name=file.filename, summary=summary, payload=payload,
                            before={"row_number": int(row_number), "values": before}, after={"values": after},
                            fingerprint=fingerprint, source_version=str(file.current_version), diff_rows=diff)


def propose_excel_add_row(db: Session, user: models.User, file: models.UploadedFile, sheet_name: str,
                          values: Dict[str, Any]) -> models.ApprovalRequest:
    if not file.mapping_json or "order_number" not in set(file.mapping_json.values()):
        # An order number is strongly recommended, but any mapped field can be used for a tracker row.
        if not any(file.mapping_json.values() if file.mapping_json else []):
            raise ApprovalError("No columns are mapped. Set the column mapping before adding a record.")
    clean = _clean_excel_changes(values, file.mapping_json or {})
    if not clean:
        raise ApprovalError("No values were provided for the new row.")
    all_mapped = [f for f in (file.mapping_json or {}).values() if f]
    missing_required = [xe.CANONICAL_LABELS[f] for f in all_mapped if f not in clean and f in {"order_number"}]
    if missing_required:
        raise ApprovalError("Missing required field(s): " + ", ".join(missing_required))
    safe = {f: _payload_value(v) for f, v in clean.items()}
    payload = {"file_id": file.id, "sheet_name": sheet_name, "values": safe}
    diff = [{"entity_type": "Excel New Row", "entity_key": f"{sheet_name}!new",
             "field": xe.CANONICAL_LABELS.get(f, f), "before": "(new row)", "after": _show(_cell_text(v))}
            for f, v in safe.items()]
    title = f"Add a production record to {file.filename}"
    summary = (f"Proposed new row in '{sheet_name}' with {len(clean)} value(s). "
               f"A new workbook version will be created. Version {file.current_version} stays unchanged.")
    fingerprint = _excel_fingerprint(file, sheet_name)
    return _create_approval(db, user, title=title, action_type="excel_add_row", target_type="excel_file",
                            target_id=file.id, target_name=file.filename, summary=summary, payload=payload,
                            before={"values": {}}, after={"values": {f: _show(_cell_text(v)) for f, v in safe.items()}},
                            fingerprint=fingerprint, source_version=str(file.current_version), diff_rows=diff)


def propose_excel_delete_row(db: Session, user: models.User, file: models.UploadedFile, sheet_name: str,
                             row_number: int) -> models.ApprovalRequest:
    preview = _excel_row_preview(file, sheet_name)
    row = _find_row(preview, row_number)
    if not row["values"]:
        # Row may exist with unmapped data; still allow showing raw cells.
        pass
    display = {xe.CANONICAL_LABELS.get(k, k): _show(v) for k, v in row["values"].items()}
    if not display:
        display = {preview["columns"][int(k) - 1]["header"]: _show(v) for k, v in row["cells"].items() if v is not None}
    diff = [{"entity_type": "Excel Row", "entity_key": f"{sheet_name}!{row_number}", "field": header,
             "before": val, "after": "(row will be removed)"} for header, val in display.items()]
    payload = {"file_id": file.id, "sheet_name": sheet_name, "row_number": int(row_number), "row_values": row["values"]}
    title = f"Delete Excel row {row_number} from {file.filename}"
    summary = (f"Proposed deletion of row {row_number} in '{sheet_name}'. "
               f"A new workbook version will be created. The original file and older versions are kept.")
    extra = {"row_number": int(row_number), "row_values": row["values"]}
    fingerprint = _excel_fingerprint(file, sheet_name, extra)
    return _create_approval(db, user, title=title, action_type="excel_delete_row", target_type="excel_file",
                            target_id=file.id, target_name=file.filename, summary=summary, payload=payload,
                            before={"row_number": int(row_number), "values": display}, after={"deleted": True},
                            fingerprint=fingerprint, source_version=str(file.current_version), diff_rows=diff)


def propose_excel_sort(db: Session, user: models.User, file: models.UploadedFile, sheet_name: str,
                       field: str, ascending: bool = True) -> models.ApprovalRequest:
    if field not in set((file.mapping_json or {}).values()):
        raise ApprovalError(f"Column for '{field}' is not mapped. Map it before sorting.")
    payload = {"file_id": file.id, "sheet_name": sheet_name, "field": field, "ascending": bool(ascending)}
    label = xe.CANONICAL_LABELS.get(field, field)
    diff = [{"entity_type": "Excel Sheet", "entity_key": sheet_name, "field": "Row order",
             "before": "Current order", "after": f"Sorted by {label} ({'ascending' if ascending else 'descending'})"}]
    title = f"Sort {file.filename} by {label}"
    summary = (f"Proposed sort of '{sheet_name}' data rows by {label} ({'ascending' if ascending else 'descending'}). "
               f"A new workbook version will be created and the existing formatting is kept.")
    return _create_approval(db, user, title=title, action_type="excel_sort", target_type="excel_file",
                            target_id=file.id, target_name=file.filename, summary=summary, payload=payload,
                            before={"sheet_name": sheet_name, "order": "current"}, after={"sorted_by": label, "ascending": bool(ascending)},
                            fingerprint=_excel_fingerprint(file, sheet_name), source_version=str(file.current_version),
                            diff_rows=diff)


def propose_excel_format(db: Session, user: models.User, file: models.UploadedFile, sheet_name: str,
                         mode: str = "conditional") -> models.ApprovalRequest:
    if mode not in {"conditional", "overdue", "all"}:
        raise ApprovalError("Formatting mode must be conditional, overdue or all.")
    mapped = set((file.mapping_json or {}).values())
    if mode in {"overdue", "all"} and "due_date" not in mapped:
        raise ApprovalError("Map a Due Date column before highlighting overdue orders.")
    if mode in {"conditional", "all"} and not ({"pending_quantity", "actual_quantity"} & mapped):
        raise ApprovalError("Map a Pending Quantity or Actual Quantity column before applying conditional formatting.")
    description = {"conditional": "Conditional formatting (amber for pending, green for produced)",
                   "overdue": "Highlight overdue incomplete rows in red", "all": "Conditional formatting plus overdue highlights"}[mode]
    payload = {"file_id": file.id, "sheet_name": sheet_name, "mode": mode}
    diff = [{"entity_type": "Excel Sheet", "entity_key": sheet_name, "field": "Formatting",
             "before": "Existing formatting", "after": description}]
    title = f"Format {file.filename}: {description}"
    summary = (f"Proposed formatting on '{sheet_name}': {description}. "
               f"A new workbook version will be created. Existing cell styles are preserved where possible.")
    return _create_approval(db, user, title=title, action_type="excel_format", target_type="excel_file",
                            target_id=file.id, target_name=file.filename, summary=summary, payload=payload,
                            before={"sheet_name": sheet_name, "formatting": "current"}, after={"mode": mode, "description": description},
                            fingerprint=_excel_fingerprint(file, sheet_name), source_version=str(file.current_version),
                            diff_rows=diff)


def propose_excel_bulk_update(db: Session, user: models.User, file: models.UploadedFile, sheet_name: str,
                              field: str, match_value: Any, new_value: Any) -> models.ApprovalRequest:
    if field not in xe.FIELDS:
        raise ApprovalError(f"Unknown field '{field}'.")
    if field not in set((file.mapping_json or {}).values()):
        raise ApprovalError(f"Column for '{xe.CANONICAL_LABELS.get(field, field)}' is not mapped. Update the mapping first.")
    try:
        match_clean = xe.coerce_value(field, match_value)
        new_clean = xe.coerce_value(field, new_value)
    except xe.ExcelEngineError as exc:
        raise ApprovalError(str(exc)) from exc
    preview = _excel_row_preview(file, sheet_name)
    match_text = _show(_cell_text(match_clean)).strip().lower()
    new_text = _show(_cell_text(new_clean))
    matched = []
    before_values: Dict[str, str] = {}
    updates = []
    for row in preview["rows"]:
        current = _show(row["values"].get(field)).strip()
        if current.lower() != match_text:
            continue
        matched.append(row)
        before_values[str(row["row_number"])] = current
        if current != new_text:
            updates.append({"row_number": int(row["row_number"]), "field": field, "value": _payload_value(new_clean)})
    if not matched:
        raise ApprovalError(f"No rows with {xe.CANONICAL_LABELS.get(field, field)} = '{_show(_cell_text(match_clean))}' were found in '{sheet_name}'.")
    if not updates:
        raise ApprovalError("No effective changes: the matching rows already have the new value.")
    label = xe.CANONICAL_LABELS.get(field, field)
    row_numbers = [int(r["row_number"]) for r in matched]
    payload = {"file_id": file.id, "sheet_name": sheet_name, "field": field,
               "match_value": _show(_cell_text(match_clean)), "new_value": _payload_value(new_clean),
               "row_numbers": row_numbers, "before_values": before_values, "updates": updates}
    diff = [{"entity_type": "Excel Row", "entity_key": f"{sheet_name}!{r['row_number']}", "field": label,
             "before": before_values[str(r["row_number"])], "after": new_text} for r in matched[:50]]
    if len(matched) > 50:
        diff.append({"entity_type": "Excel Sheet", "entity_key": sheet_name, "field": "Rows",
                     "before": f"{len(matched)} matching rows", "after": f"{len(matched)} rows updated (first 50 shown)"})
    title = f"Update {len(updates)} Excel row(s) in {file.filename}: {label} {_show(_cell_text(match_clean))} -> {new_text}"
    summary = (f"Proposed bulk update in '{sheet_name}': change {label} from '{_show(_cell_text(match_clean))}' to '{new_text}' "
               f"on {len(updates)} row(s). A new workbook version will be created. Version {file.current_version} stays unchanged.")
    extra = {"row_numbers": row_numbers, "before": before_values}
    return _create_approval(db, user, title=title, action_type="excel_bulk_update", target_type="excel_file",
                            target_id=file.id, target_name=file.filename, summary=summary, payload=payload,
                            before={"row_numbers": row_numbers, "values": before_values},
                            after={"field": label, "new_value": new_text, "rows_updated": len(updates)},
                            fingerprint=_excel_fingerprint(file, sheet_name, extra), source_version=str(file.current_version),
                            diff_rows=diff)


def propose_excel_fill_dates(db: Session, user: models.User, file: models.UploadedFile, sheet_name: str,
                             field: str, start_date: Any, step_days: int = 1) -> models.ApprovalRequest:
    if field not in xe.DATE_FIELDS:
        raise ApprovalError("Only a mapped date column can be filled with dates.")
    if field not in set((file.mapping_json or {}).values()):
        raise ApprovalError(f"Column for '{xe.CANONICAL_LABELS.get(field, field)}' is not mapped. Update the mapping first.")
    start = pe.safe_date(start_date)
    if not start:
        raise ApprovalError("Start date must be a valid date (YYYY-MM-DD or DD/MM/YYYY).")
    try:
        step = int(step_days)
    except (TypeError, ValueError):
        raise ApprovalError("Step days must be a whole number.")
    if step < 1 or step > 366:
        raise ApprovalError("Step days must be between 1 and 366.")
    preview = _excel_row_preview(file, sheet_name)
    if not preview["rows"]:
        raise ApprovalError("The selected sheet has no data rows to fill.")
    label = xe.CANONICAL_LABELS.get(field, field)
    before_values: Dict[str, str] = {}
    updates = []
    diff = []
    row_numbers = []
    for idx, row in enumerate(sorted(preview["rows"], key=lambda r: r["row_number"])):
        new_date = start + timedelta(days=idx * step)
        new_text = new_date.isoformat()
        current = _show(row["values"].get(field))
        row_numbers.append(int(row["row_number"]))
        before_values[str(row["row_number"])] = current
        if current != new_text:
            updates.append({"row_number": int(row["row_number"]), "field": field, "value": new_text})
            if len(diff) < 20:
                diff.append({"entity_type": "Excel Row", "entity_key": f"{sheet_name}!{row['row_number']}",
                             "field": label, "before": current, "after": new_text})
    if not updates:
        raise ApprovalError("No effective changes: the date column already has these dates.")
    if len(updates) > len(diff):
        diff.append({"entity_type": "Excel Sheet", "entity_key": sheet_name, "field": "Rows",
                     "before": f"{len(updates)} rows to change", "after": f"Dates filled on {len(updates)} rows (first 20 shown)"})
    payload = {"file_id": file.id, "sheet_name": sheet_name, "field": field, "start_date": start.isoformat(),
               "step_days": step, "row_numbers": row_numbers, "before_values": before_values, "updates": updates}
    title = f"Fill {label} in {file.filename} from {start.isoformat()}"
    summary = (f"Proposed date fill in '{sheet_name}': {label} starts at {start.isoformat()} and increases by {step} day(s) "
               f"for {len(updates)} row(s). A new workbook version will be created. Version {file.current_version} stays unchanged.")
    extra = {"row_numbers": row_numbers, "before": before_values}
    return _create_approval(db, user, title=title, action_type="excel_fill_dates", target_type="excel_file",
                            target_id=file.id, target_name=file.filename, summary=summary, payload=payload,
                            before={"row_numbers": row_numbers, "values": before_values},
                            after={"field": label, "start_date": start.isoformat(), "step_days": step, "rows_updated": len(updates)},
                            fingerprint=_excel_fingerprint(file, sheet_name, extra), source_version=str(file.current_version),
                            diff_rows=diff)


def _column_of(mapping: Optional[Dict[str, Optional[str]]], field: str) -> int:
    for idx, key in (mapping or {}).items():
        if key == field:
            return int(idx)
    raise ApprovalError(f"Field '{field}' is not mapped.")


def _cell_text(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _payload_value(value: Any) -> Any:
    """Make coerced values safe for the JSON payload column (dates become ISO strings)."""
    if isinstance(value, date):
        return value.isoformat()
    return value


# ---------------------------------------------------------------------------
# Edit, reject
# ---------------------------------------------------------------------------

def edit_approval(db: Session, approval_id: str, user: models.User, new_values: Dict[str, Any]) -> models.ApprovalRequest:
    approval = _get_approval(db, approval_id)
    if not approval:
        raise ApprovalError("Approval request was not found.")
    if approval.status != "pending":
        raise ApprovalError("Only pending proposals can be edited.")
    if user.role != "admin" and approval.user_id != user.id:
        raise ApprovalError("Only the requester or an administrator can edit this proposal.")
    payload = dict(approval.changes_json or {})
    action = approval.action_type
    if action == "sap_order_update":
        order = get_order_row(db, payload["order_number"])
        if not order:
            raise ApprovalError("The production order no longer exists.")
        clean_old = validate_order_changes(payload.get("changes", {}))
        merged = {**clean_old, **validate_order_changes(new_values.get("changes") or new_values)}
        adapter = _live_adapter_for_write(db, "order", merged)
        live_hash = _live_source_hash(adapter, "order", order.order_number)
        if payload.get("_live_hash") and live_hash != payload.get("_live_hash"):
            raise ApprovalError("The SAP record changed after this proposal was created. Reject it and create a new proposal.")
        snap = order_snapshot(order)
        before = {f: _show(snap.get(f, "")) for f in merged}
        effective = {f: v for f, v in merged.items() if _show(v) != before[f]}
        if not effective:
            raise ApprovalError("No effective changes remain. Reject this proposal instead.")
        new_payload = {"order_number": order.order_number, "changes": effective}
        if live_hash:
            new_payload["_live_hash"] = live_hash
        approval.changes_json = new_payload
        approval.before_json = {"values": {f: before[f] for f in effective}}
        approval.after_json = {"values": {f: _show(v) for f, v in effective.items()}}
        approval.source_fingerprint = _hash(_order_state(order, list(effective.keys())))
        approval.source_version = str(order.data_version)
        diff_rows = [{"entity_type": "Production Order", "entity_key": order.order_number, "field": SAP_ORDER_LABELS.get(f, f),
                      "before": before[f], "after": _show(v)} for f, v in effective.items()]
    elif action == "sap_operation_update":
        order = db.scalars(select(models.ProductionOrder).options(selectinload(models.ProductionOrder.operations))
                           .where(models.ProductionOrder.order_number == str(payload["order_number"]))).first()
        op = next((o for o in (order.operations if order else []) if o.operation_number == str(payload["operation_number"])), None)
        if not order or not op:
            raise ApprovalError("The production order or operation no longer exists.")
        clean_old = validate_operation_changes(payload.get("changes", {}))
        merged = {**clean_old, **validate_operation_changes(new_values.get("changes") or new_values)}
        adapter = _live_adapter_for_write(db, "operation", merged)
        live_hash = _live_source_hash(adapter, "operation", order.order_number, op.operation_number)
        if payload.get("_live_hash") and live_hash != payload.get("_live_hash"):
            raise ApprovalError("The SAP record changed after this proposal was created. Reject it and create a new proposal.")
        current = {"status": op.status, "actual_qty": _num_text(op.actual_qty), "description": op.description, "work_center": op.work_center}
        effective = {f: v for f, v in merged.items() if _show(v) != current[f]}
        if not effective:
            raise ApprovalError("No effective changes remain. Reject this proposal instead.")
        new_payload = {"order_number": order.order_number, "operation_number": op.operation_number, "changes": effective}
        if live_hash:
            new_payload["_live_hash"] = live_hash
        approval.changes_json = new_payload
        approval.before_json = {"values": {f: current[f] for f in effective}}
        approval.after_json = {"values": {f: _show(v) for f, v in effective.items()}}
        approval.source_fingerprint = _hash(_operation_state(order, op, list(effective.keys())))
        approval.source_version = f"{order.data_version}:{op.data_version}"
        diff_rows = [{"entity_type": "Production Operation", "entity_key": f"Operation {op.operation_number}",
                      "field": SAP_OPERATION_LABELS.get(f, f), "before": current[f], "after": _show(v)} for f, v in effective.items()]
    elif action == "excel_update_cells":
        file = db.get(models.UploadedFile, payload["file_id"])
        if not file:
            raise ApprovalError("The workbook no longer exists.")
        merged = {**(payload.get("changes") or {}), **((new_values.get("changes") or new_values))}
        clean = _clean_excel_changes(merged, file.mapping_json or {})
        preview = _excel_row_preview(file, payload["sheet_name"])
        row = _find_row(preview, payload["row_number"])
        before, after, effective = {}, {}, {}
        for f, v in clean.items():
            old_text = _show(row["cells"].get(str(_column_of(file.mapping_json, f))))
            new_text = _show(_cell_text(v))
            if old_text != new_text:
                effective[f] = _payload_value(v)
                before[f] = old_text
                after[f] = new_text
        if not effective:
            raise ApprovalError("No effective changes remain. Reject this proposal instead.")
        approval.changes_json = {"file_id": file.id, "sheet_name": payload["sheet_name"], "row_number": payload["row_number"], "changes": effective}
        approval.before_json = {"row_number": payload["row_number"], "values": before}
        approval.after_json = {"values": after}
        approval.source_fingerprint = _excel_fingerprint(file, payload["sheet_name"], {"row_number": payload["row_number"], "before": before})
        approval.source_version = str(file.current_version)
        diff_rows = [{"entity_type": "Excel Row", "entity_key": f"{payload['sheet_name']}!{payload['row_number']}",
                      "field": xe.CANONICAL_LABELS.get(f, f), "before": before[f], "after": after[f]} for f in effective]
    elif action == "excel_add_row":
        file = db.get(models.UploadedFile, payload["file_id"])
        if not file:
            raise ApprovalError("The workbook no longer exists.")
        merged = {**(payload.get("values") or {}), **((new_values.get("values") or new_values))}
        clean = _clean_excel_changes(merged, file.mapping_json or {})
        if "order_number" in [v for v in (file.mapping_json or {}).values() if v] and not clean.get("order_number"):
            raise ApprovalError("Order Number is required.")
        safe = {f: _payload_value(v) for f, v in clean.items()}
        approval.changes_json = {"file_id": file.id, "sheet_name": payload["sheet_name"], "values": safe}
        approval.before_json = {"values": {}}
        approval.after_json = {"values": {f: _show(_cell_text(v)) for f, v in safe.items()}}
        approval.source_fingerprint = _excel_fingerprint(file, payload["sheet_name"])
        approval.source_version = str(file.current_version)
        diff_rows = [{"entity_type": "Excel New Row", "entity_key": f"{payload['sheet_name']}!new",
                      "field": xe.CANONICAL_LABELS.get(f, f), "before": "(new row)", "after": _show(_cell_text(v))} for f, v in safe.items()]
    else:
        raise ApprovalError("This proposal type has no editable fields. Reject it and create a new request.")
    approval.revision += 1
    approval.status = "pending"
    approval.decided_at = None
    approval.decided_by = ""
    for c in list(approval.changes):
        db.delete(c)
    db.flush()
    for row in diff_rows:
        db.add(models.ApprovalChange(approval_id=approval.id, entity_type=row["entity_type"], entity_key=row["entity_key"],
                                     field=row["field"], before_value=row["before"], after_value=row["after"]))
    db.commit()
    log_action(db, "approval_edited", user_id=user.id, user_email=user.email, entity_type=approval.target_type,
               entity_id=approval.id, details={"approval_id": approval.id, "revision": approval.revision,
                                               "changes": approval.changes_json.get("changes") or approval.changes_json.get("values")})
    db.expire_all()
    return _get_approval(db, approval.id)


def reject_approval(db: Session, approval_id: str, user: models.User, note: str = "") -> models.ApprovalRequest:
    approval = _get_approval(db, approval_id)
    if not approval:
        raise ApprovalError("Approval request was not found.")
    if approval.status != "pending":
        raise ApprovalError("Only pending proposals can be rejected.")
    approval.status = "rejected"
    approval.decided_at = models.utcnow()
    approval.decided_by = user.email
    approval.decision_note = note or ""
    db.commit()
    log_action(db, "approval_rejected", user_id=user.id, user_email=user.email, entity_type=approval.target_type,
               entity_id=approval.id, details={"approval_id": approval.id, "title": approval.title, "note": note})
    db.expire_all()
    return _get_approval(db, approval.id)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _invalidate(db: Session, approval: models.ApprovalRequest, user: models.User, message: str) -> models.ApprovalRequest:
    approval.status = "invalidated"
    approval.error_message = message
    approval.decided_at = models.utcnow()
    approval.decided_by = user.email
    db.commit()
    log_action(db, "approval_invalidated", user_id=user.id, user_email=user.email, entity_type=approval.target_type,
               entity_id=approval.id, status="invalidated", details={"approval_id": approval.id, "reason": message})
    db.expire_all()
    return _get_approval(db, approval.id)


def _execute_sap_order(db: Session, approval: models.ApprovalRequest, user: models.User, payload: Dict[str, Any]) -> Dict[str, Any]:
    order = get_order_row(db, payload["order_number"])
    if not order:
        raise ApprovalError("The production order no longer exists.")
    changes = validate_order_changes(payload.get("changes") or {})
    expected = _hash(_order_state(order, list(changes.keys())))
    if expected != approval.source_fingerprint:
        return {"__invalidated__": "Source data changed after this proposal was created. The proposal is invalid. Create a new request."}
    adapter = _live_adapter_for_write(db, "order", changes)
    if adapter.mode == "demo":
        if not (order.source or "").startswith("sap_demo"):
            raise ApprovalError("Demo mode can only update orders that came from the SAP demo dataset.")
        result = apply_demo_order_update(db, order, changes, user.email)
    else:
        stored_live = payload.get("_live_hash") or ""
        if stored_live and _live_source_hash(adapter, "order", order.order_number) != stored_live:
            return {"__invalidated__": "The SAP record changed after this proposal was created. The proposal is invalid. Create a new request."}
        result = execute_live_order_update(adapter, order.order_number, changes)
        for field, value in changes.items():
            if field in {"due_date", "start_date"}:
                setattr(order, field, pe.safe_date(value))
            elif field in {"planned_quantity", "actual_quantity"}:
                setattr(order, field, pe.safe_float(value))
            else:
                setattr(order, field, value)
        order.data_version += 1
        order.updated_by = user.email
        recompute_order_fields(order, get_rules(db), date.today())
    db.flush()
    after = order_snapshot(order)
    verify_fields = {}
    for f in changes:
        if f in after:
            verify_fields[f] = _show(after[f])
    return {"result": result, "after": verify_fields}


def _execute_sap_operation(db: Session, approval: models.ApprovalRequest, user: models.User, payload: Dict[str, Any]) -> Dict[str, Any]:
    order = db.scalars(select(models.ProductionOrder).options(selectinload(models.ProductionOrder.operations))
                       .where(models.ProductionOrder.order_number == str(payload["order_number"]))).first()
    if not order:
        raise ApprovalError("The production order no longer exists.")
    op = next((o for o in order.operations if o.operation_number == str(payload["operation_number"])), None)
    if not op:
        raise ApprovalError("The operation no longer exists.")
    changes = validate_operation_changes(payload.get("changes") or {})
    key_version = _hash(_operation_state(order, op, list(changes.keys())))
    if key_version != approval.source_fingerprint:
        return {"__invalidated__": "Source data changed after this proposal was created. The proposal is invalid. Create a new request."}
    adapter = _live_adapter_for_write(db, "operation", changes)
    if adapter.mode == "demo":
        if not (order.source or "").startswith("sap_demo"):
            raise ApprovalError("Demo mode can only update operations that came from the SAP demo dataset.")
        result = apply_demo_operation_update(db, order, op, changes, user.email)
    else:
        stored_live = payload.get("_live_hash") or ""
        if stored_live and _live_source_hash(adapter, "operation", order.order_number, op.operation_number) != stored_live:
            return {"__invalidated__": "The SAP record changed after this proposal was created. The proposal is invalid. Create a new request."}
        result = execute_live_operation_update(adapter, order.order_number, op.operation_number, changes)
        if "status" in changes:
            op.status = normalize_operation_status_input(changes["status"])
        if "actual_qty" in changes:
            op.actual_qty = pe.safe_float(changes["actual_qty"])
        if "description" in changes:
            op.description = changes["description"]
        if "work_center" in changes:
            op.work_center = changes["work_center"]
        op.data_version += 1
        op.updated_at = models.utcnow()
        order.data_version += 1
        order.updated_by = user.email
        recompute_order_fields(order, get_rules(db), date.today())
    db.flush()
    verify_fields = {"operation_status": op.status, "actual_qty": _show(op.actual_qty), "order_status": order.status}
    return {"result": result, "after": verify_fields}


def _execute_excel(db: Session, approval: models.ApprovalRequest, user: models.User, payload: Dict[str, Any]) -> Dict[str, Any]:
    file = db.get(models.UploadedFile, payload["file_id"])
    if not file:
        raise ApprovalError("The workbook no longer exists.")
    if str(file.current_version) != str(approval.source_version):
        return {"__invalidated__": "The workbook has a newer version. Source data changed after this proposal was created. The proposal is invalid."}
    src = settings.upload_dir / file.stored_name
    if not src.exists():
        raise ApprovalError("The workbook file is missing on disk.")
    sheet = payload["sheet_name"]
    mapping = file.mapping_json or {}
    header_row = file.header_row
    # Bind execution to the exact sheet, header row, column mapping and target row state.
    fp_extra: Dict[str, Any] = {}
    if approval.action_type == "excel_update_cells":
        fp_extra = {"row_number": payload["row_number"], "before": (approval.before_json or {}).get("values", {})}
    elif approval.action_type == "excel_delete_row":
        fp_extra = {"row_number": payload["row_number"], "row_values": payload.get("row_values") or {}}
    elif approval.action_type in {"excel_bulk_update", "excel_fill_dates"}:
        fp_extra = {"row_numbers": payload.get("row_numbers") or [], "before": payload.get("before_values") or {}}
    if _excel_fingerprint(file, sheet, fp_extra) != approval.source_fingerprint:
        return {"__invalidated__": "The workbook mapping, sheet or target row changed after this proposal was created. Create a new proposal."}
    new_version = file.current_version + 1
    stored_name = f"{file.id}_v{new_version}.xlsx"
    while (settings.upload_dir / stored_name).exists():
        new_version += 1
        stored_name = f"{file.id}_v{new_version}.xlsx"
    dst = settings.upload_dir / stored_name
    action = approval.action_type

    if action == "excel_update_cells":
        preview = xe.read_preview(src, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        try:
            row = _find_row(preview, payload["row_number"])
        except ApprovalError as exc:
            return {"__invalidated__": "The target row no longer exists. The proposal is invalid."}
        for field, before_value in (approval.before_json or {}).get("values", {}).items():
            current = _show(row["cells"].get(str(_column_of(mapping, field))))
            if current != str(before_value):
                return {"__invalidated__": f"Cell values changed (was '{before_value}', now '{current}'). Create a new proposal."}
        updates = [{"row_number": payload["row_number"], "field": f, "value": v} for f, v in (payload.get("changes") or {}).items()]
        engine_result = xe.update_cells(src, dst, sheet, header_row, mapping, updates)
        after_preview = xe.read_preview(dst, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        after_row = _find_row(after_preview, payload["row_number"])
        verified = {}
        for f, v in (payload.get("changes") or {}).items():
            actual = _show(after_row["cells"].get(str(_column_of(mapping, f))))
            expected = _show(xe.coerce_value(f, v))
            verified[f] = {"expected": expected, "actual": actual, "ok": actual == expected or _values_close(f, v, actual)}
            if not verified[f]["ok"]:
                raise ApprovalError(f"Verification failed for {xe.CANONICAL_LABELS.get(f, f)}: expected {expected}, found {actual}.")
        description = f"Approved update: row {payload['row_number']} ({', '.join(xe.CANONICAL_LABELS.get(f, f) for f in (payload.get('changes') or {}))})"
        execution = {"new_version": new_version, "verified": verified, "applied": engine_result["applied"]}
        row_delta = 0
    elif action == "excel_add_row":
        engine_result = xe.add_row(src, dst, sheet, header_row, mapping, payload.get("values") or {})
        after_preview = xe.read_preview(dst, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        row_no = engine_result["row_number"]
        after_row = _find_row(after_preview, row_no)
        verified = {}
        for f, v in (payload.get("values") or {}).items():
            actual = _show(after_row["cells"].get(str(_column_of(mapping, f))))
            expected = _show(xe.coerce_value(f, v))
            verified[f] = {"expected": expected, "actual": actual, "ok": actual == expected or _values_close(f, v, actual)}
            if not verified[f]["ok"]:
                raise ApprovalError(f"Verification failed for added row field {xe.CANONICAL_LABELS.get(f, f)}.")
        description = f"Approved new record in row {row_no}"
        execution = {"new_version": new_version, "row_number": row_no, "verified": verified}
        row_delta = 1
    elif action == "excel_delete_row":
        preview = xe.read_preview(src, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        row = _find_row(preview, payload["row_number"])
        if row["values"] != (payload.get("row_values") or {}):
            return {"__invalidated__": "The target row changed after this proposal was created. Create a new proposal."}
        before_count = preview["row_count"]
        engine_result = xe.delete_row(src, dst, sheet, header_row, payload["row_number"])
        after_preview = xe.read_preview(dst, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        if after_preview["row_count"] != before_count - 1:
            raise ApprovalError("Verification failed: the row count did not decrease by one.")
        description = f"Approved deletion of row {payload['row_number']}"
        execution = {"new_version": new_version, "row_count_before": before_count, "row_count_after": after_preview["row_count"]}
        row_delta = -1
    elif action == "excel_sort":
        engine_result = xe.sort_rows(src, dst, sheet, header_row, mapping, payload["field"], bool(payload.get("ascending", True)))
        after_preview = xe.read_preview(dst, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        if after_preview["row_count"] != xe.read_preview(src, sheet, header_row, mapping, limit=1)["row_count"]:
            raise ApprovalError("Verification failed: the row count changed during sorting.")
        description = f"Approved sort by {xe.CANONICAL_LABELS.get(payload['field'], payload['field'])}"
        execution = {"new_version": new_version, "sorted_by": engine_result["sorted_by"], "rows_sorted": engine_result["rows_sorted"]}
        row_delta = 0
    elif action == "excel_format":
        engine_result = xe.apply_formatting(src, dst, sheet, header_row, mapping, payload.get("mode", "conditional"))
        after_preview = xe.read_preview(dst, sheet, header_row, mapping, limit=1)
        if after_preview["sheet_name"] != sheet:
            raise ApprovalError("Verification failed: formatting target sheet is missing.")
        description = f"Approved formatting: {engine_result['mode']}"
        execution = {"new_version": new_version, **engine_result}
        row_delta = 0
    elif action in {"excel_bulk_update", "excel_fill_dates"}:
        preview = xe.read_preview(src, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        field = payload["field"]
        before_values = payload.get("before_values") or {}
        for row_number in payload.get("row_numbers") or []:
            try:
                row = _find_row(preview, int(row_number))
            except ApprovalError:
                return {"__invalidated__": f"Row {row_number} no longer exists. Create a new proposal."}
            current = _show(row["values"].get(field))
            if current != str(before_values.get(str(row_number), "")):
                return {"__invalidated__": f"Row {row_number} changed after this proposal was created. Create a new proposal."}
        updates = payload.get("updates") or []
        if not updates:
            raise ApprovalError("No updates were stored in this proposal.")
        engine_result = xe.update_cells(src, dst, sheet, header_row, mapping, updates)
        after_preview = xe.read_preview(dst, sheet, header_row, mapping, limit=xe.MAX_ROWS)
        verified = {}
        for upd in updates:
            row_no = int(upd["row_number"])
            after_row = _find_row(after_preview, row_no)
            actual = _show(after_row["values"].get(field))
            expected = _show(xe.coerce_value(field, upd["value"]))
            ok = actual == expected or _values_close(field, upd["value"], actual)
            verified[str(row_no)] = {"expected": expected, "actual": actual, "ok": ok}
            if not ok:
                raise ApprovalError(f"Verification failed for row {row_no} {xe.CANONICAL_LABELS.get(field, field)}: expected {expected}, found {actual}.")
        if action == "excel_bulk_update":
            description = f"Approved bulk update: {len(updates)} row(s) {xe.CANONICAL_LABELS.get(field, field)} -> {payload.get('new_value')}"
        else:
            description = f"Approved date fill: {len(updates)} row(s) {xe.CANONICAL_LABELS.get(field, field)} from {payload.get('start_date')}"
        execution = {"new_version": new_version, "verified": verified, "applied": engine_result["applied"],
                     "rows_updated": len(updates)}
        row_delta = 0
    else:
        raise ApprovalError("Unsupported Excel proposal type.")

    # Register the new immutable version.
    old_count = file.row_count
    preview_meta = xe.read_preview(dst, sheet, header_row, mapping, limit=1)
    file.current_version = new_version
    file.stored_name = stored_name
    file.row_count = max(preview_meta["row_count"], 0)
    file.columns_json = [{"index": c["index"], "header": c["header"]} for c in preview_meta["columns"]]
    file.updated_at = models.utcnow()
    db.add(models.ExcelVersion(file_id=file.id, version=new_version, stored_name=stored_name,
                               row_count=file.row_count, description=description, created_by=user.email))
    db.flush()
    execution.update({"download_url": f"/api/excel/files/{file.id}/download", "file_id": file.id,
                      "new_version": new_version, "row_count": file.row_count, "old_row_count": old_count})
    return {"result": {"status": "success", "mode": "excel", "verified": True, **execution}, "after": execution}


def _values_close(field: str, proposed: Any, actual_text: str) -> bool:
    try:
        if field in xe.DATE_FIELDS:
            return pe.safe_date(proposed) == pe.safe_date(actual_text)
        if field in xe.NUMBER_FIELDS:
            return abs(pe.safe_float(proposed) - pe.safe_float(actual_text)) < 1e-6
    except Exception:
        return False
    return False


def _cleanup_unregistered_versions(db: Session, approval: models.ApprovalRequest) -> None:
    """Remove a version file written by a failed Excel execution so it never becomes an orphan."""
    if not (approval.action_type or "").startswith("excel_"):
        return
    file_id = (approval.changes_json or {}).get("file_id")
    if not file_id:
        return
    try:
        file = db.get(models.UploadedFile, file_id)
        if not file:
            return
        known = {v.stored_name for v in file.versions} | {file.stored_name}
        for path in settings.upload_dir.glob(f"{file_id}_v*.xlsx"):
            if path.name not in known:
                path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not clean up an unregistered workbook version for approval %s", approval.id, exc_info=True)


def approve_approval(db: Session, approval_id: str, user: models.User) -> models.ApprovalRequest:
    approval = _get_approval(db, approval_id)
    if not approval:
        raise ApprovalError("Approval request was not found.")
    if approval.status != "pending":
        raise ApprovalError(f"This proposal is already {approval.status}. Only pending proposals can be approved.")
    # Atomic claim: only one request can move the proposal from pending to approved. This blocks
    # double execution from a quick double click or from two backend workers at the same time.
    claimed = db.execute(
        update(models.ApprovalRequest)
        .where(models.ApprovalRequest.id == approval_id, models.ApprovalRequest.status == "pending")
        .values(status="approved", decided_at=models.utcnow(), decided_by=user.email)
    )
    if claimed.rowcount != 1:
        db.rollback()
        fresh = _get_approval(db, approval_id)
        raise ApprovalError(f"This proposal is already {fresh.status if fresh else 'unavailable'}. Only pending proposals can be approved.")
    db.commit()
    db.expire_all()
    approval = _get_approval(db, approval_id)
    log_action(db, "approval_approved", user_id=user.id, user_email=user.email, entity_type=approval.target_type,
               entity_id=approval.id, details={"approval_id": approval.id, "title": approval.title, "revision": approval.revision})
    payload = approval.changes_json or {}
    try:
        if approval.action_type == "sap_order_update":
            outcome = _execute_sap_order(db, approval, user, payload)
        elif approval.action_type == "sap_operation_update":
            outcome = _execute_sap_operation(db, approval, user, payload)
        elif approval.action_type.startswith("excel_"):
            outcome = _execute_excel(db, approval, user, payload)
        else:
            raise ApprovalError(f"Unsupported approval action type: {approval.action_type}")
    except (ApprovalError, SAPError, xe.ExcelEngineError) as exc:
        db.rollback()
        approval = _get_approval(db, approval_id)
        approval.status = "failed"
        approval.error_message = str(exc)
        approval.executed_at = models.utcnow()
        approval.execution_result = {"status": "failed", "error": str(exc)}
        db.commit()
        log_action(db, "approval_execution_failed", user_id=user.id, user_email=user.email, entity_type=approval.target_type,
                   entity_id=approval.id, status="failed", details={"approval_id": approval.id, "error": str(exc)})
        db.expire_all()
        _cleanup_unregistered_versions(db, approval)
        return _get_approval(db, approval.id)
    except Exception as exc:  # Defensive: never report an unknown failure as success.
        db.rollback()
        approval = _get_approval(db, approval_id)
        approval.status = "failed"
        approval.error_message = f"Unexpected execution error: {type(exc).__name__}: {exc}"
        approval.executed_at = models.utcnow()
        approval.execution_result = {"status": "failed", "error": approval.error_message}
        db.commit()
        log_action(db, "approval_execution_failed", user_id=user.id, user_email=user.email, entity_type=approval.target_type,
                   entity_id=approval.id, status="failed", details={"approval_id": approval.id, "error": approval.error_message})
        db.expire_all()
        _cleanup_unregistered_versions(db, approval)
        return _get_approval(db, approval.id)

    if "__invalidated__" in outcome:
        db.rollback()
        approval = _get_approval(db, approval_id)
        return _invalidate(db, approval, user, outcome["__invalidated__"])

    approval = _get_approval(db, approval_id)
    approval.status = "executed"
    approval.executed_at = models.utcnow()
    approval.execution_result = outcome["result"]
    approval.error_message = ""
    db.commit()
    log_action(db, "approval_executed", user_id=user.id, user_email=user.email, entity_type=approval.target_type,
               entity_id=approval.target_id, details={"approval_id": approval.id, "title": approval.title,
                                                       "action_type": approval.action_type, "result": outcome["result"]})
    db.expire_all()
    return _get_approval(db, approval.id)
