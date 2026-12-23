"""Dashboard, planning and analytics responses built from real planner records."""
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models
from ..sap.sap_connection import get_sap_status
from . import planning_engine as pe
from .planner_service import all_operations, all_records, get_rules, list_orders

STATUS_ORDER = ["Not Started", "In Progress", "Completed", "On Hold", "Delayed"]


def _line_summary(orders: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[str, Dict[str, Any]] = {}
    for o in orders:
        line = o.get("production_line") or "Unassigned"
        g = groups.setdefault(line, {"line": line, "orders": 0, "planned": 0.0, "actual": 0.0, "pending": 0.0,
                                     "delayed": 0, "completed": 0})
        g["orders"] += 1
        g["planned"] += o["planned_quantity"]
        g["actual"] += o["actual_quantity"]
        g["pending"] += max(o["pending_quantity"], 0.0)
        g["delayed"] += 1 if o["delayed_days"] > 0 else 0
        g["completed"] += 1 if o["status"] == "Completed" else 0
    out = []
    for g in groups.values():
        g["planned"] = round(g["planned"], 2)
        g["actual"] = round(g["actual"], 2)
        g["pending"] = round(g["pending"], 2)
        g["achievement_pct"] = round(g["actual"] / g["planned"] * 100.0, 1) if g["planned"] > 0 else 0.0
        out.append(g)
    out.sort(key=lambda x: x["line"])
    return out


def _status_distribution(orders: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    counts = {s: 0 for s in STATUS_ORDER}
    for o in orders:
        counts[o["status"]] = counts.get(o["status"], 0) + 1
    return [{"status": s, "count": c} for s, c in counts.items()]


def _pending_analysis(orders: List[Dict[str, Any]], today: date) -> List[Dict[str, Any]]:
    buckets = [
        {"bucket": "Overdue", "orders": 0, "pending_qty": 0.0},
        {"bucket": "Due today", "orders": 0, "pending_qty": 0.0},
        {"bucket": "Next 3 days", "orders": 0, "pending_qty": 0.0},
        {"bucket": "Later", "orders": 0, "pending_qty": 0.0},
        {"bucket": "No due date", "orders": 0, "pending_qty": 0.0},
    ]
    for o in orders:
        if o["status"] == "Completed" or not o.get("pending_quantity"):
            continue
        due = pe.safe_date(o.get("due_date"))
        if not due:
            idx = 4
        elif due < today:
            idx = 0
        elif due == today:
            idx = 1
        elif (due - today).days <= 3:
            idx = 2
        else:
            idx = 3
        buckets[idx]["orders"] += 1
        buckets[idx]["pending_qty"] = round(buckets[idx]["pending_qty"] + max(o["pending_quantity"], 0.0), 2)
    return buckets


def _material_shortages(orders: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for o in orders:
        mat = o.get("material") or {}
        if o["status"] == "Completed":
            continue
        if mat.get("confirmed") and str(mat.get("status", "")).lower() == "shortage":
            out.append({"order_number": o["order_number"], "description": o["description"],
                        "material_number": o["material_number"],
                        "shortage_qty": mat.get("shortage_qty", 0), "available_qty": mat.get("available_qty", 0),
                        "required_qty": mat.get("required_qty", 0), "source": mat.get("source", "SAP"),
                        "confirmed": True})
    return out


def build_dashboard(db: Session) -> Dict[str, Any]:
    today = date.today()
    rules = get_rules(db)
    orders = list_orders(db, sort="priority")
    operations = all_operations(db)
    records = all_records(db)
    summary = pe.summarize_orders(orders)
    pending_approvals = db.scalar(select(func.count()).select_from(models.ApprovalRequest).where(models.ApprovalRequest.status == "pending")) or 0
    sap = get_sap_status(db)
    priority = [o for o in orders if o["status"] != "Completed"][:6]
    priority_view = [{k: o[k] for k in ("order_number", "description", "production_line", "due_date", "status",
                                         "pending_quantity", "achievement_pct", "delayed_days", "at_risk", "priority_score")}
                     for o in priority]
    compare = pe.compare_days(records, today)
    last_sync = sap.get("last_sync_at")
    if not last_sync:
        latest = db.scalar(select(func.max(models.ProductionOrder.updated_at)))
        last_sync = latest.isoformat() + "Z" if latest else None
    return {
        "generated_at": models.utcnow().isoformat() + "Z",
        "report_date": today.isoformat(),
        "kpis": summary,
        "priority_orders": priority_view,
        "awaiting_approval": int(pending_approvals),
        "material_shortages_confirmed": len(_material_shortages(orders)),
        "sap": sap,
        "last_data_sync": last_sync,
        "data_mode": "demo" if sap["mode"] == "demo" else "live",
        "charts": {
            "planned_vs_actual": [{"line": x["line"], "planned": x["planned"], "actual": x["actual"], "pending": x["pending"]}
                                  for x in _line_summary(orders)],
            "daily_trend": compare["trend"],
            "status_distribution": _status_distribution(orders),
            "operation_performance": pe.operation_performance(operations),
            "pending_analysis": _pending_analysis(orders, today),
        },
        "data_quality_issues": len(pe.data_quality_report(orders, operations)),
    }


def _suggest_action(order: Dict[str, Any]) -> str:
    if order["delayed_days"] > 0:
        return f"Overdue by {order['delayed_days']} day(s). Decide to expedite or agree a new due date."
    if order["status"] == "On Hold":
        return "Order is on hold. Confirm the hold owner and release condition."
    mat = order.get("material") or {}
    if mat.get("confirmed") and str(mat.get("status", "")).lower() == "shortage":
        return f"Confirmed material shortage of {mat.get('shortage_qty', 0):g}. Confirm supply date before release."
    if not order.get("due_date"):
        return "Due date is missing. Add a confirmed due date before prioritising."
    if order["status"] == "Not Started":
        return "Not started. Confirm material, tooling and capacity before the start date."
    if order["at_risk"]:
        return "Due within the risk window. Protect capacity and check the next operation."
    if order["delayed_days"] == 0 and order["status"] == "In Progress":
        return "Track the next pending operation and confirm the due date is still achievable."
    return "Monitor."


def build_planning_overview(db: Session) -> Dict[str, Any]:
    today = date.today()
    rules = get_rules(db)
    orders = list_orders(db, sort="priority")
    operations = all_operations(db)
    records = all_records(db)
    summary = pe.summarize_orders(orders)
    open_orders = [o for o in orders if o["status"] != "Completed"]
    overdue = [o for o in open_orders if o["delayed_days"] > 0]
    overdue.sort(key=lambda o: (-o["delayed_days"], -o["pending_quantity"]))
    at_risk = [o for o in open_orders if o["at_risk"]]
    at_risk.sort(key=lambda o: (o["due_date"] or "9999", -o["priority_score"]))
    focus_today = [o for o in open_orders if (o["due_date"] and o["due_date"] <= today.isoformat()) or o["delayed_days"] > 0 or o["at_risk"]]
    focus_today.sort(key=lambda o: -o["priority_score"])
    priority = sorted(open_orders, key=lambda o: -o["priority_score"])
    revised = []
    for idx, o in enumerate(priority[:15], start=1):
        revised.append({
            "rank": idx, "order_number": o["order_number"], "description": o["description"],
            "production_line": o["production_line"], "due_date": o["due_date"], "status": o["status"],
            "pending_quantity": o["pending_quantity"], "delayed_days": o["delayed_days"],
            "at_risk": o["at_risk"], "priority_score": o["priority_score"],
            "suggested_action": _suggest_action(o),
        })
    shortages = _material_shortages(orders)
    exceptions = pe.data_quality_report(orders, operations)
    for s in shortages:
        exceptions.append({"severity": "warning", "entity": "Material", "reference": s["order_number"],
                           "issue": f"Confirmed material shortage: {s['shortage_qty']:g} short "
                                    f"(available {s['available_qty']:g} of {s['required_qty']:g}). Source: {s['source']}."})
    bottlenecks = pe.bottleneck_analysis(operations)
    compare = pe.compare_days(records, today)
    return {
        "report_date": today.isoformat(),
        "kpis": summary,
        "today_plan": focus_today[:12],
        "overdue": overdue,
        "at_risk": at_risk,
        "bottlenecks": bottlenecks,
        "capacity": pe.capacity_analysis(orders, rules, today),
        "revised_priority": revised,
        "compare": compare,
        "exceptions": exceptions,
        "material_shortages": shortages,
        "rules": rules,
        "operations_summary": pe.operation_performance(operations),
        "shift_targets": pe.shift_targets(orders, rules, today),
        "work_center_loading": pe.work_center_loading(operations),
        "tomorrow_plan": pe.tomorrow_plan(orders, rules, today),
    }


def build_analytics(db: Session) -> Dict[str, Any]:
    today = date.today()
    rules = get_rules(db)
    orders = list_orders(db, sort="priority")
    operations = all_operations(db)
    records = all_records(db)
    summary = pe.summarize_orders(orders)
    compare = pe.compare_days(records, today)
    by_week: Dict[str, Dict[str, float]] = {}
    for rec in records:
        d = pe.safe_date(rec["record_date"])
        if not d:
            continue
        year, week, _ = d.isocalendar()
        key = f"{year}-W{week:02d}"
        g = by_week.setdefault(key, {"week": key, "start": (d - timedelta(days=d.weekday())).isoformat(),
                                     "actual": 0.0, "planned": 0.0})
        g["actual"] += pe.safe_float(rec["quantity"])
        g["planned"] += pe.safe_float(rec["planned_quantity"])
    weeks = []
    for g in sorted(by_week.values(), key=lambda x: x["start"])[-8:]:
        g["actual"] = round(g["actual"], 2)
        g["planned"] = round(g["planned"], 2)
        g["achievement_pct"] = round(g["actual"] / g["planned"] * 100.0, 1) if g["planned"] > 0 else 0.0
        weeks.append(g)
    exceptions = pe.data_quality_report(orders, operations)
    for s in _material_shortages(orders):
        exceptions.append({"severity": "warning", "entity": "Material", "reference": s["order_number"],
                           "issue": f"Confirmed material shortage: {s['shortage_qty']:g} short. Source: {s['source']}."})
    return {
        "report_date": today.isoformat(),
        "data_mode": "demo" if get_sap_status(db)["mode"] == "demo" else "live",
        "kpis": summary,
        "lines": _line_summary(orders),
        "daily_trend": compare["trend"],
        "compare": compare,
        "status_distribution": _status_distribution(orders),
        "operation_performance": pe.operation_performance(operations),
        "pending_analysis": _pending_analysis(orders, today),
        "output_by_week": weeks,
        "capacity": pe.capacity_analysis(orders, rules, today),
        "shift_targets": pe.shift_targets(orders, rules, today),
        "work_center_loading": pe.work_center_loading(operations),
        "tomorrow_plan": pe.tomorrow_plan(orders, rules, today),
        "exceptions": exceptions,
    }
