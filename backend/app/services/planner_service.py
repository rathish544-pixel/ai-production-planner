"""Database-facing planning queries and order helpers."""
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import models
from . import planning_engine as pe
from .demo_data import demo_orders, demo_production_records

RULES_KEY = "planning_rules"


def get_rules(db: Session) -> Dict[str, Any]:
    row = db.get(models.AppSetting, RULES_KEY)
    return pe.merge_rules(row.value_json if row else None)


def set_rules(db: Session, rules: Dict[str, Any], user_email: str) -> Dict[str, Any]:
    merged = pe.merge_rules(rules)
    row = db.get(models.AppSetting, RULES_KEY)
    if row is None:
        row = models.AppSetting(key=RULES_KEY, value_json=merged, updated_by=user_email)
        db.add(row)
    else:
        row.value_json = merged
        row.updated_by = user_email
        row.updated_at = models.utcnow()
    db.commit()
    recompute_all_orders(db)
    return merged


def recompute_order_fields(order: models.ProductionOrder, rules: Dict[str, Any], today: Optional[date] = None) -> None:
    today = today or date.today()
    planned = max(pe.safe_float(order.planned_quantity), 0.0)
    actual = max(pe.safe_float(order.actual_quantity), 0.0)
    calc = pe.classify_status(planned, actual, order.raw_status, order.due_date, today, rules)
    order.planned_quantity = planned
    order.actual_quantity = actual
    order.pending_quantity = calc["pending_quantity"]
    order.achievement_pct = calc["achievement_pct"] or 0.0
    order.variance = calc["variance"]
    order.status = calc["status"]
    order.delayed_days = calc["delayed_days"]
    order.at_risk = calc["at_risk"]
    order.priority_score = calc["priority_score"]


def recompute_all_orders(db: Session) -> None:
    rules = get_rules(db)
    today = date.today()
    orders = db.scalars(select(models.ProductionOrder)).all()
    for order in orders:
        recompute_order_fields(order, rules, today)
    db.commit()


def order_to_dict(order: models.ProductionOrder, rules: Optional[Dict[str, Any]] = None,
                  today: Optional[date] = None, include_operations: bool = False) -> Dict[str, Any]:
    today = today or date.today()
    rules = pe.merge_rules(rules)
    planned = max(pe.safe_float(order.planned_quantity), 0.0)
    actual = max(pe.safe_float(order.actual_quantity), 0.0)
    calc = pe.classify_status(planned, actual, order.raw_status, order.due_date, today, rules)
    data = {
        "id": order.id,
        "order_number": order.order_number,
        "material_number": order.material_number,
        "description": order.description,
        "planned_quantity": planned,
        "actual_quantity": actual,
        "pending_quantity": calc["pending_quantity"],
        "achievement_pct": calc["achievement_pct"],
        "variance": calc["variance"],
        "start_date": order.start_date.isoformat() if order.start_date else None,
        "due_date": order.due_date.isoformat() if order.due_date else None,
        "status": calc["status"],
        "base_status": calc["base_status"],
        "raw_status": order.raw_status,
        "delayed_days": calc["delayed_days"],
        "at_risk": calc["at_risk"],
        "priority_score": calc["priority_score"],
        "production_line": order.production_line,
        "work_center": order.work_center,
        "plant": order.plant,
        "remarks": order.remarks,
        "material": order.material_json or {},
        "source": order.source,
        "source_ref": order.source_ref,
        "data_version": order.data_version,
        "updated_at": order.updated_at.isoformat() + "Z" if order.updated_at else None,
        "data_issues": pe.order_data_quality(planned, actual, order.due_date, order.raw_status),
    }
    if include_operations:
        data["operations"] = [operation_to_dict(op) for op in sorted(order.operations, key=lambda o: o.sequence)]
    return data


def operation_to_dict(op: models.ProductionOperation) -> Dict[str, Any]:
    planned = max(pe.safe_float(op.planned_qty), 0.0)
    actual = max(pe.safe_float(op.actual_qty), 0.0)
    return {
        "id": op.id,
        "order_id": op.order_id,
        "order_number": op.order_number,
        "operation_number": op.operation_number,
        "sequence": op.sequence,
        "description": op.description,
        "work_center": op.work_center,
        "production_line": op.production_line,
        "planned_qty": planned,
        "actual_qty": actual,
        "pending_qty": round(max(planned - actual, 0.0), 2),
        "progress_pct": round(min(actual / planned * 100.0, 100.0), 1) if planned > 0 else 0.0,
        "status": op.status,
        "raw_status": op.raw_status,
        "start_date": op.start_date.isoformat() if op.start_date else None,
        "end_date": op.end_date.isoformat() if op.end_date else None,
        "source": op.source,
        "data_version": op.data_version,
    }


def list_orders(db: Session, status: Optional[str] = None, search: Optional[str] = None,
                sort: str = "priority", limit: Optional[int] = None,
                include_operations: bool = False) -> List[Dict[str, Any]]:
    rules = get_rules(db)
    today = date.today()
    stmt = select(models.ProductionOrder)
    if include_operations:
        stmt = stmt.options(selectinload(models.ProductionOrder.operations))
    orders = db.scalars(stmt).all()
    rows = [order_to_dict(o, rules, today, include_operations) for o in orders]
    if status:
        s = status.lower().strip()
        if s in {"pending", "open"}:
            rows = [r for r in rows if r["status"] != "Completed"]
        elif s == "delayed":
            rows = [r for r in rows if r["delayed_days"] > 0]
        elif s == "at_risk":
            rows = [r for r in rows if r["at_risk"]]
        elif s in {"in_progress", "in progress"}:
            rows = [r for r in rows if r["status"] == "In Progress"]
        elif s in {"not_started", "not started"}:
            rows = [r for r in rows if r["status"] == "Not Started"]
        elif s in {"on_hold", "on hold"}:
            rows = [r for r in rows if r["status"] == "On Hold"]
        elif s != "all":
            rows = [r for r in rows if r["status"].lower() == s]
    if search:
        q = search.lower().strip()
        rows = [r for r in rows if q in " ".join(str(r.get(k, "")) for k in (
            "order_number", "material_number", "description", "production_line", "work_center")).lower()]
    if sort == "priority":
        rows.sort(key=lambda r: (-(r["priority_score"] or 0), r["order_number"]))
    elif sort == "due_date":
        rows.sort(key=lambda r: (r["due_date"] is None, r["due_date"] or "9999-12-31", r["order_number"]))
    elif sort == "order_number":
        rows.sort(key=lambda r: r["order_number"])
    elif sort in {"planned_quantity", "actual_quantity", "pending_quantity", "achievement_pct", "delayed_days"}:
        rows.sort(key=lambda r: r.get(sort) or 0, reverse=True)
    if limit:
        rows = rows[:limit]
    return rows


def get_order_row(db: Session, order_number: str) -> Optional[models.ProductionOrder]:
    return db.scalars(select(models.ProductionOrder).where(models.ProductionOrder.order_number == str(order_number))).first()


def get_order_detail(db: Session, order_number: str) -> Optional[Dict[str, Any]]:
    order = db.scalars(
        select(models.ProductionOrder).options(selectinload(models.ProductionOrder.operations))
        .where(models.ProductionOrder.order_number == str(order_number))
    ).first()
    if not order:
        return None
    return order_to_dict(order, get_rules(db), date.today(), include_operations=True)


def all_operations(db: Session, order_number: Optional[str] = None, status: Optional[str] = None,
                   search: Optional[str] = None) -> List[Dict[str, Any]]:
    stmt = select(models.ProductionOperation)
    if order_number:
        stmt = stmt.where(models.ProductionOperation.order_number == str(order_number))
    ops = db.scalars(stmt).all()
    rows = [operation_to_dict(op) for op in ops]
    if status and status.lower() != "all":
        rows = [r for r in rows if r["status"].lower() == status.lower()]
    if search:
        q = search.lower()
        rows = [r for r in rows if q in f"{r['order_number']} {r['description']} {r['work_center']} {r['operation_number']}".lower()]
    rows.sort(key=lambda r: (r["order_number"], r["sequence"]))
    return rows


def all_records(db: Session) -> List[Dict[str, Any]]:
    recs = db.scalars(select(models.ProductionRecord).order_by(models.ProductionRecord.record_date)).all()
    return [{"order_number": r.order_number, "record_date": r.record_date.isoformat(), "quantity": r.quantity,
             "planned_quantity": r.planned_quantity, "production_line": r.production_line, "source": r.source} for r in recs]


def seed_demo_orders(db: Session, today: Optional[date] = None) -> Dict[str, int]:
    """Insert the synthetic SAP demo dataset. Existing order numbers are not replaced."""
    today = today or date.today()
    rules = get_rules(db)
    existing = {o.order_number for o in db.scalars(select(models.ProductionOrder)).all()}
    inserted_orders = 0
    inserted_ops = 0
    for item in demo_orders(today):
        if item["order_number"] in existing:
            continue
        order = models.ProductionOrder(
            order_number=item["order_number"],
            material_number=item["material_number"],
            description=item["description"],
            planned_quantity=item["planned_quantity"],
            actual_quantity=item["actual_quantity"],
            start_date=item["start_date"],
            due_date=item["due_date"],
            raw_status=item["raw_status"],
            production_line=item["production_line"],
            work_center=item["work_center"],
            plant=item["plant"],
            remarks=item["remarks"],
            material_json=item["material"],
            source=item["source"],
            source_ref=item["source_ref"],
            updated_by="demo-seed",
        )
        recompute_order_fields(order, rules, today)
        db.add(order)
        db.flush()
        inserted_orders += 1
        for op in item["operations"]:
            db.add(models.ProductionOperation(
                order_id=order.id,
                order_number=item["order_number"],
                operation_number=op["operation_number"],
                sequence=op["sequence"],
                description=op["description"],
                work_center=op["work_center"],
                production_line=op["production_line"],
                planned_qty=op["planned_qty"],
                actual_qty=op["actual_qty"],
                status=op["status"],
                raw_status=op["raw_status"],
                start_date=op["start_date"],
                end_date=op["end_date"],
                source=op["source"],
            ))
            inserted_ops += 1
    db.commit()
    return {"orders": inserted_orders, "operations": inserted_ops}


def seed_demo_records(db: Session, today: Optional[date] = None) -> int:
    existing = db.scalars(select(models.ProductionRecord)).first()
    if existing:
        return 0
    today = today or date.today()
    count = 0
    for rec in demo_production_records(today):
        db.add(models.ProductionRecord(
            order_number=rec["order_number"],
            record_date=rec["record_date"],
            quantity=rec["quantity"],
            planned_quantity=rec["planned_quantity"],
            production_line=rec["production_line"],
            source=rec["source"],
            remarks=rec["remarks"],
        ))
        count += 1
    db.commit()
    return count


def order_snapshot(order: models.ProductionOrder) -> Dict[str, Any]:
    return {
        "order_number": order.order_number,
        "material_number": order.material_number,
        "description": order.description,
        "planned_quantity": order.planned_quantity,
        "actual_quantity": order.actual_quantity,
        "due_date": order.due_date.isoformat() if order.due_date else "",
        "start_date": order.start_date.isoformat() if order.start_date else "",
        "production_line": order.production_line,
        "remarks": order.remarks,
        "raw_status": order.raw_status,
        "data_version": order.data_version,
    }
