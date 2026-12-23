"""Synchronise SAP data into the planner cache.

Demo mode inserts labelled synthetic data. Live mode reads the configured adapter only.
Demo records are removed after the first successful live sync so synthetic values never mix with real data.
"""
from datetime import date
from typing import Any, Dict, List

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import models
from ..sap.sap_connection import SAPError, SAPNotConfigured, get_adapter, get_sap_status, mark_synced
from ..sap.sap_reader import read_operations, read_production_orders
from .audit_service import log_action
from .planner_service import (get_rules, recompute_order_fields, seed_demo_orders, seed_demo_records)


def _upsert_orders_and_operations(db: Session, orders: List[Dict[str, Any]], operations: List[Dict[str, Any]],
                                  rules: Dict[str, Any], today: date) -> Dict[str, int]:
    existing = {o.order_number: o for o in db.scalars(select(models.ProductionOrder)).all()}
    existing_ops = {(o.order_number, o.operation_number): o for o in db.scalars(select(models.ProductionOperation)).all()}
    added_orders = updated_orders = added_ops = updated_ops = 0
    source_tag = orders[0]["source"] if orders else "sap_live"
    for item in orders:
        order = existing.get(item["order_number"])
        if order is None:
            order = models.ProductionOrder(order_number=item["order_number"], source=item.get("source", source_tag),
                                           source_ref=item.get("source_ref", ""), data_version=1)
            db.add(order)
            added_orders += 1
        else:
            changed = False
            for key in ("material_number", "description", "planned_quantity", "actual_quantity", "raw_status",
                        "production_line", "work_center", "plant"):
                if getattr(order, key) != item.get(key):
                    changed = True
                    break
            if changed or order.source != item.get("source"):
                order.data_version += 1
                updated_orders += 1
            order.source = item.get("source", order.source)
            order.source_ref = item.get("source_ref", order.source_ref)
        order.material_number = item.get("material_number") or ""
        order.description = item.get("description") or ""
        order.planned_quantity = item.get("planned_quantity") or 0.0
        order.actual_quantity = item.get("actual_quantity") or 0.0
        order.start_date = item.get("start_date")
        order.due_date = item.get("due_date")
        order.raw_status = item.get("raw_status") or ""
        order.production_line = item.get("production_line") or ""
        order.work_center = item.get("work_center") or ""
        order.plant = item.get("plant") or ""
        order.remarks = item.get("remarks") or order.remarks or ""
        if item.get("material"):
            order.material_json = item["material"]
        order.updated_by = "sap-sync"
        recompute_order_fields(order, rules, today)
        db.flush()
        existing[order.order_number] = order

    order_by_number = existing
    for op in operations:
        order = order_by_number.get(op["order_number"])
        if order is None:
            continue
        key = (op["order_number"], op["operation_number"])
        existing_op = existing_ops.get(key)
        if existing_op is None:
            existing_op = models.ProductionOperation(order_id=order.id, order_number=op["order_number"],
                                                     operation_number=op["operation_number"])
            db.add(existing_op)
            added_ops += 1
        else:
            if (existing_op.status != op.get("status") or existing_op.planned_qty != (op.get("planned_qty") or 0)
                    or existing_op.actual_qty != (op.get("actual_qty") or 0)):
                existing_op.data_version += 1
                updated_ops += 1
        existing_op.sequence = op.get("sequence") or existing_op.sequence or 1
        existing_op.description = op.get("description") or ""
        existing_op.work_center = op.get("work_center") or ""
        existing_op.production_line = op.get("production_line") or order.production_line or ""
        existing_op.planned_qty = op.get("planned_qty") or 0.0
        existing_op.actual_qty = op.get("actual_qty") or 0.0
        existing_op.status = op.get("status") or "Pending"
        existing_op.raw_status = op.get("raw_status") or ""
        existing_op.start_date = op.get("start_date")
        existing_op.end_date = op.get("end_date")
        existing_op.source = op.get("source") or order.source
        existing_ops[key] = existing_op
    db.commit()
    return {"orders_added": added_orders, "orders_updated": updated_orders,
            "operations_added": added_ops, "operations_updated": updated_ops,
            "total_orders": len(orders), "total_operations": len(operations)}


def sync_sap(db: Session, user_id: str, user_email: str) -> Dict[str, Any]:
    adapter = get_adapter(db)
    status = get_sap_status(db)
    rules = get_rules(db)
    today = date.today()
    if adapter.mode == "demo":
        inserted = seed_demo_orders(db, today)
        seed_demo_records(db, today)
        count_orders = len(db.scalars(select(models.ProductionOrder)).all())
        count_ops = len(db.scalars(select(models.ProductionOperation)).all())
        mark_synced(db)
        result = {
            "mode": "demo", "demo": True, "orders_added": inserted["orders"], "orders_updated": 0,
            "operations_added": inserted["operations"], "operations_updated": 0,
            "total_orders": count_orders, "total_operations": count_ops,
            "message": "SAP Demo Mode: loaded the labelled synthetic sample data. No live SAP system was contacted.",
        }
        log_action(db, "sap_sync", user_id=user_id, user_email=user_email, entity_type="sap_connection",
                   entity_id="sap-default", details=result)
        result["status"] = get_sap_status(db)
        return result
    try:
        orders = read_production_orders(adapter)
        operations = read_operations(adapter)
    except SAPNotConfigured as exc:
        log_action(db, "sap_sync", user_id=user_id, user_email=user_email, entity_type="sap_connection",
                   entity_id="sap-default", status="failed", details={"error": str(exc), "missing_config": exc.missing})
        raise
    except SAPError as exc:
        log_action(db, "sap_sync", user_id=user_id, user_email=user_email, entity_type="sap_connection",
                   entity_id="sap-default", status="failed", details={"error": str(exc)})
        raise
    # First successful live sync: remove synthetic demo data from the working tables.
    had_demo = db.scalars(select(models.ProductionOrder).where(models.ProductionOrder.source == "sap_demo")).first() is not None
    if had_demo:
        # Delete demo rows in the same transaction as the live upsert so a failed sync never leaves an empty database.
        db.execute(delete(models.ProductionOrder).where(models.ProductionOrder.source == "sap_demo"))
        db.execute(delete(models.ProductionRecord).where(models.ProductionRecord.source == "sap_demo"))
        db.flush()
    counts = _upsert_orders_and_operations(db, orders, operations, rules, today)
    mark_synced(db)
    row = db.get(models.SAPConnection, "sap-default")
    if row:
        row.status = "connected"
        row.is_configured = True
        row.message = "SAP Live Mode: data was read from the configured SAP adapter."
        row.last_checked_at = models.utcnow()
        db.commit()
    result = {"mode": "live", "demo": False, **counts, "demo_records_removed": had_demo,
              "message": f"SAP Live Mode: synchronised {counts['total_orders']} orders and {counts['total_operations']} operations."}
    log_action(db, "sap_sync", user_id=user_id, user_email=user_email, entity_type="sap_connection",
               entity_id="sap-default", details=result)
    result["status"] = get_sap_status(db)
    return result
