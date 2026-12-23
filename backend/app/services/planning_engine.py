"""Core planning calculations. Pure functions, no database access.

All formulas follow the specification:
  Pending Quantity      = Planned Quantity - Actual Quantity (floored at 0)
  Achievement %         = Actual Quantity / Planned Quantity * 100
  Production Variance   = Actual Quantity - Planned Quantity
  Delay Days            = today - due date while the order is incomplete
"""
import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

DEFAULT_RULES: Dict[str, Any] = {
    "completion_threshold_pct": 100.0,
    "risk_window_days": 3,
    "on_hold_markers": ["HOLD", "BLOCK", "LOCK", "STOP"],
    "completed_markers": ["COMPLETE", "COMPLETED", "CLOSED", "DONE", "TECO", "DLV", "FINISHED"],
    "in_progress_markers": ["IN PROGRESS", "IN-PROCESS", "STARTED", "PARTIAL", "ACTIVE", "PCNF"],
    "default_daily_capacity": 160.0,
    "line_capacity": {"Line A": 180.0, "Line B": 140.0, "Line C": 150.0, "Line D": 120.0},
    "working_days": [0, 1, 2, 3, 4],
    "shifts": [{"name": "Shift A", "share_pct": 50.0}, {"name": "Shift B", "share_pct": 50.0}],
}


def merge_rules(rules: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    merged = dict(DEFAULT_RULES)
    if rules:
        for k, v in rules.items():
            merged[k] = v
    return merged


def safe_float(value: Any) -> float:
    """Convert a cell or text value to a finite float. Invalid values become 0.0."""
    if value is None or isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        num = float(value)
    else:
        text = str(value).strip().replace(",", "")
        if not text:
            return 0.0
        try:
            num = float(text)
        except ValueError:
            return 0.0
    if math.isnan(num) or math.isinf(num):
        return 0.0
    return num


DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%Y%m%d",
)


def safe_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    # Excel serial date (rough range 2000-2100)
    if re.fullmatch(r"\d{5}(\.\d+)?", text):
        try:
            serial = float(text)
            if 36526 <= serial <= 73050:
                return date(1899, 12, 30) + timedelta(days=int(serial))
        except ValueError:
            pass
    # Drop a trailing time part.
    text = text.split("T")[0].split(" ")[0] if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", text) else text
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def classify_status(planned: float, actual: float, raw_status: str, due_date: Optional[date], today: date,
                    rules: Dict[str, Any]) -> Dict[str, Any]:
    rules = merge_rules(rules)
    pending = max(planned - actual, 0.0)
    achievement = (actual / planned * 100.0) if planned > 0 else None
    variance = actual - planned
    raw_upper = (raw_status or "").upper()
    on_hold = any(marker in raw_upper for marker in rules["on_hold_markers"])
    explicit_complete = any(marker in raw_upper for marker in rules["completed_markers"]) and "NOT" not in raw_upper
    threshold = safe_float(rules.get("completion_threshold_pct", 100.0)) or 100.0

    if on_hold:
        base_status = "On Hold"
        completed = False
    elif explicit_complete or (planned > 0 and actual >= planned * threshold / 100.0):
        base_status = "Completed"
        completed = True
    elif actual <= 0:
        base_status = "Not Started"
        completed = False
    else:
        base_status = "In Progress"
        completed = False

    delayed_days = 0
    if not completed and due_date and due_date < today:
        delayed_days = (today - due_date).days

    # On Hold stays visible as its own status; overdue lists still use delayed_days.
    status = "Delayed" if (not completed and base_status != "On Hold" and delayed_days > 0) else base_status

    window = int(safe_float(rules.get("risk_window_days", 3)))
    at_risk = bool(not completed and due_date and today <= due_date <= today + timedelta(days=window))

    progress = min(max(actual / planned, 0.0) if planned > 0 else 0.0, 1.0)
    if completed:
        priority = 0.0
    elif delayed_days > 0:
        priority = 1000.0 + delayed_days * 20.0 + (1.0 - progress) * 100.0
    elif due_date == today:
        priority = 800.0 + (1.0 - progress) * 100.0
    elif at_risk and due_date:
        days_left = (due_date - today).days
        priority = 600.0 - days_left * 40.0 + (1.0 - progress) * 100.0
    elif due_date:
        days_left = (due_date - today).days
        priority = max(100.0, 400.0 - days_left * 8.0) + (1.0 - progress) * 50.0
    else:
        priority = 50.0 + pending / max(planned, 1.0) * 30.0
    if base_status == "On Hold" and not completed:
        priority += 25.0

    return {
        "pending_quantity": round(pending, 4),
        "achievement_pct": round(achievement, 2) if achievement is not None else None,
        "variance": round(variance, 4),
        "status": status,
        "base_status": base_status,
        "completed": completed,
        "delayed_days": delayed_days,
        "at_risk": at_risk,
        "priority_score": round(priority, 2),
        "overproduced": variance > 0 and completed,
    }


def normalize_operation_status(actual: float, planned: float, raw_status: str, rules: Optional[Dict[str, Any]] = None) -> str:
    rules = merge_rules(rules)
    raw = (raw_status or "").upper()
    if any(m in raw for m in rules["on_hold_markers"]):
        return "On Hold"
    if any(m in raw for m in rules["completed_markers"]) and "NOT" not in raw:
        return "Completed"
    if any(m in raw for m in rules["in_progress_markers"]):
        return "In Progress"
    if raw in {"PENDING", "OPEN", "NOT STARTED", "CREATED", "REL", ""}:
        if raw:
            return "Pending"
        if planned > 0 and actual >= planned:
            return "Completed"
        if actual > 0:
            return "In Progress"
        return "Pending"
    if planned > 0 and actual >= planned:
        return "Completed"
    if actual > 0:
        return "In Progress"
    return "Pending"


def order_data_quality(planned: float, actual: float, due_date: Optional[date], raw_status: str) -> List[str]:
    issues: List[str] = []
    if planned == 0:
        issues.append("Planned quantity is zero or missing")
    if planned < 0 or actual < 0:
        issues.append("Negative quantity was corrected")
    if actual > planned and planned > 0:
        issues.append("Actual quantity is higher than planned quantity")
    if due_date is None:
        issues.append("Due date is missing")
    if not (raw_status or "").strip():
        issues.append("Source status is missing")
    return issues


def summarize_orders(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    rows = list(rows)
    planned = sum(safe_float(r.get("planned_quantity")) for r in rows)
    actual = sum(safe_float(r.get("actual_quantity")) for r in rows)
    pending = sum(max(safe_float(r.get("pending_quantity")), 0.0) for r in rows)
    completed = sum(1 for r in rows if r.get("status") == "Completed")
    in_progress = sum(1 for r in rows if r.get("status") == "In Progress")
    not_started = sum(1 for r in rows if r.get("status") == "Not Started")
    on_hold = sum(1 for r in rows if r.get("status") == "On Hold")
    delayed = sum(1 for r in rows if (r.get("delayed_days") or 0) > 0)
    at_risk = sum(1 for r in rows if r.get("at_risk"))
    open_orders = len(rows) - completed
    achievement = (actual / planned * 100.0) if planned > 0 else 0.0
    return {
        "total_orders": len(rows),
        "completed_orders": completed,
        "pending_orders": open_orders,
        "in_progress_orders": in_progress,
        "not_started_orders": not_started,
        "on_hold_orders": on_hold,
        "delayed_orders": delayed,
        "at_risk_orders": at_risk,
        "planned_quantity": round(planned, 2),
        "actual_quantity": round(actual, 2),
        "pending_quantity": round(pending, 2),
        "achievement_pct": round(achievement, 1),
        "variance": round(actual - planned, 2),
    }


def duplicate_orders(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        key = str(r.get("order_number") or "").strip()
        if not key:
            continue
        seen.setdefault(key, []).append(r)
    return [{"order_number": k, "count": len(v), "rows": v} for k, v in seen.items() if len(v) > 1]


def operation_performance(operations: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[str, Dict[str, Any]] = {}
    for op in operations:
        label = f"{op.get('operation_number', '')} - {op.get('description', '')}".strip(" -") or "Unnamed operation"
        work_center = str(op.get("work_center") or "")
        # The same operation text can run in more than one work center. Keep those groups apart.
        key = (label, work_center)
        g = groups.setdefault(key, {
            "operation": label,
            "operation_number": op.get("operation_number", ""),
            "description": op.get("description", ""),
            "work_center": work_center,
            "total_ops": 0, "completed_ops": 0, "in_progress_ops": 0, "pending_ops": 0, "on_hold_ops": 0,
            "pending_qty": 0.0, "planned_qty": 0.0, "actual_qty": 0.0, "orders": set(),
        })
        g["total_ops"] += 1
        g["orders"].add(op.get("order_number"))
        planned = max(safe_float(op.get("planned_qty")), 0.0)
        actual = max(safe_float(op.get("actual_qty")), 0.0)
        g["planned_qty"] += planned
        g["actual_qty"] += actual
        status = op.get("status", "Pending")
        if status == "Completed":
            g["completed_ops"] += 1
        elif status == "In Progress":
            g["in_progress_ops"] += 1
            g["pending_qty"] += max(planned - actual, 0.0)
        elif status == "On Hold":
            g["on_hold_ops"] += 1
            g["pending_qty"] += max(planned - actual, 0.0)
        else:
            g["pending_ops"] += 1
            g["pending_qty"] += max(planned - actual, 0.0)
    result = []
    for g in groups.values():
        open_ops = g["total_ops"] - g["completed_ops"]
        g["order_count"] = len(g.pop("orders"))
        g["open_ops"] = open_ops
        g["completion_rate_pct"] = round(g["completed_ops"] / g["total_ops"] * 100.0, 1) if g["total_ops"] else 0.0
        g["achievement_pct"] = round(g["actual_qty"] / g["planned_qty"] * 100.0, 1) if g["planned_qty"] > 0 else 0.0
        g["pending_qty"] = round(g["pending_qty"], 2)
        g["planned_qty"] = round(g["planned_qty"], 2)
        g["actual_qty"] = round(g["actual_qty"], 2)
        result.append(g)
    result.sort(key=lambda x: (-x["open_ops"], -x["pending_qty"], x["operation_number"]))
    return result


def bottleneck_analysis(operations: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Rank operations with the most open work.

    Counts are confirmed from the data. Possible causes are labelled as hypotheses.
    """
    perf = operation_performance(operations)
    result = []
    total_open = sum(p["open_ops"] for p in perf) or 1
    for p in perf:
        if p["open_ops"] == 0:
            continue
        share = p["open_ops"] / total_open * 100.0
        if p["pending_ops"] >= p["in_progress_ops"] and p["pending_ops"] > 0:
            issue = f"{p['pending_ops']} operation(s) have not started"
            possible = "Possible queue or material readiness constraint. Confirm with the work center before acting."
        elif p["on_hold_ops"] > 0:
            issue = f"{p['on_hold_ops']} operation(s) are on hold"
            possible = "A hold or block is recorded. Confirm the owner and reason in SAP."
        else:
            issue = f"{p['in_progress_ops']} operation(s) are in progress and not complete"
            possible = "Possible capacity or cycle-time constraint. Compare with work-center capacity and shift output."
        result.append({
            "operation": p["operation"],
            "operation_number": p["operation_number"],
            "description": p["description"],
            "work_center": p["work_center"],
            "open_ops": p["open_ops"],
            "total_ops": p["total_ops"],
            "pending_ops": p["pending_ops"],
            "in_progress_ops": p["in_progress_ops"],
            "on_hold_ops": p["on_hold_ops"],
            "pending_qty": p["pending_qty"],
            "share_of_open_ops_pct": round(share, 1),
            "completion_rate_pct": p["completion_rate_pct"],
            "confirmed_issue": issue,
            "possible_cause": possible,
            "confidence": "Confirmed counts" if p["open_ops"] >= 2 else "Single record",
        })
    result.sort(key=lambda x: (-x["open_ops"], -x["pending_qty"]))
    return result


def working_days_between(start: date, end: date, working_days: Optional[List[int]] = None) -> int:
    """Count working days after start up to and including end. Returns 0 when end <= start."""
    if end <= start:
        return 0
    allowed = set(working_days if working_days is not None else DEFAULT_RULES["working_days"])
    count = 0
    cur = start + timedelta(days=1)
    while cur <= end:
        if cur.weekday() in allowed:
            count += 1
        cur += timedelta(days=1)
    return count


def capacity_analysis(rows: Iterable[Dict[str, Any]], rules: Optional[Dict[str, Any]], today: date) -> Dict[str, Any]:
    rules = merge_rules(rules)
    line_caps = rules.get("line_capacity") or {}
    default_cap = safe_float(rules.get("default_daily_capacity", 0))
    working_days = rules.get("working_days") or [0, 1, 2, 3, 4]
    if default_cap <= 0 and not any(safe_float(v) > 0 for v in line_caps.values()):
        return {
            "available": False,
            "message": "No capacity data is configured. Add line capacities in Settings to run this analysis.",
            "lines": [],
            "unassigned_pending_qty": 0.0,
        }
    lines: Dict[str, Dict[str, Any]] = {}
    unassigned_pending = 0.0
    for r in rows:
        if r.get("status") == "Completed":
            continue
        pending = max(safe_float(r.get("pending_quantity")), 0.0)
        if pending <= 0:
            continue
        line = (r.get("production_line") or "").strip() or "Unassigned"
        cap = safe_float(line_caps.get(line, default_cap))
        if cap <= 0:
            unassigned_pending += pending
            continue
        g = lines.setdefault(line, {"line": line, "capacity_per_day": cap, "orders": 0, "pending_qty": 0.0,
                                    "required_per_day": 0.0, "overdue_orders": 0})
        g["orders"] += 1
        g["pending_qty"] += pending
        due = safe_date(r.get("due_date"))
        if due:
            left = working_days_between(today, due, working_days)
            if due <= today:
                g["overdue_orders"] += 1
                g["required_per_day"] += pending  # must be cleared immediately
            else:
                g["required_per_day"] += pending / max(left, 1)
        else:
            # No due date: spread over the risk window as a neutral assumption.
            g["required_per_day"] += pending / max(int(safe_float(rules.get("risk_window_days", 3))), 1)
        g["orders"] = g["orders"]
    out = []
    for g in lines.values():
        load = g["required_per_day"] / g["capacity_per_day"] * 100.0 if g["capacity_per_day"] > 0 else 0.0
        if load > 100:
            status = "Overloaded"
        elif load > 85:
            status = "Tight"
        else:
            status = "Within capacity"
        g["pending_qty"] = round(g["pending_qty"], 2)
        g["required_per_day"] = round(g["required_per_day"], 2)
        g["load_pct"] = round(load, 1)
        g["status"] = status
        out.append(g)
    out.sort(key=lambda x: -x["load_pct"])
    return {
        "available": True,
        "message": "Load uses configured line capacities and remaining working days to each due date.",
        "assumption": "Overdue orders are treated as required immediately. Missing due dates are spread over the risk window.",
        "lines": out,
        "unassigned_pending_qty": round(unassigned_pending, 2),
    }


def _clean_shifts(rules: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = rules.get("shifts") or DEFAULT_RULES["shifts"]
    shifts: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip() or f"Shift {idx + 1}"
        share = safe_float(item.get("share_pct"))
        if share <= 0:
            continue
        shifts.append({"name": name[:40], "share_pct": share})
    if not shifts:
        shifts = [dict(s) for s in DEFAULT_RULES["shifts"]]
    total = sum(s["share_pct"] for s in shifts)
    if total <= 0:
        shifts = [dict(s) for s in DEFAULT_RULES["shifts"]]
        total = sum(s["share_pct"] for s in shifts)
    # Normalise to exactly 100% so targets always add up to the daily requirement.
    for s in shifts:
        s["share_pct"] = round(s["share_pct"] / total * 100.0, 4)
    return shifts


def shift_targets(rows: Iterable[Dict[str, Any]], rules: Optional[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """Split each line's required daily quantity and capacity by configured shift share."""
    rules = merge_rules(rules)
    cap = capacity_analysis(rows, rules, today)
    shifts = _clean_shifts(rules)
    if not cap.get("available"):
        return {"available": False, "message": cap.get("message", "Capacity data is not configured."),
                "shifts": shifts, "lines": [], "totals": []}
    lines = []
    totals = {s["name"]: {"shift": s["name"], "share_pct": s["share_pct"], "target_qty": 0.0, "capacity_qty": 0.0} for s in shifts}
    for line in cap["lines"]:
        line_shifts = []
        for s in shifts:
            share = s["share_pct"] / 100.0
            target = line["required_per_day"] * share
            capacity = line["capacity_per_day"] * share
            load = target / capacity * 100.0 if capacity > 0 else 0.0
            line_shifts.append({"shift": s["name"], "share_pct": s["share_pct"], "target_qty": round(target, 2),
                                "capacity_qty": round(capacity, 2), "load_pct": round(load, 1)})
            totals[s["name"]]["target_qty"] += target
            totals[s["name"]]["capacity_qty"] += capacity
        lines.append({"line": line["line"], "required_per_day": line["required_per_day"],
                      "capacity_per_day": line["capacity_per_day"], "load_pct": line["load_pct"],
                      "status": line["status"], "shifts": line_shifts})
    total_rows = []
    for s in shifts:
        t = totals[s["name"]]
        t["target_qty"] = round(t["target_qty"], 2)
        t["capacity_qty"] = round(t["capacity_qty"], 2)
        t["load_pct"] = round(t["target_qty"] / t["capacity_qty"] * 100.0, 1) if t["capacity_qty"] > 0 else 0.0
        total_rows.append(t)
    return {"available": True,
            "message": "Shift targets split each line's required daily quantity and configured daily capacity by the shift share.",
            "shifts": shifts, "lines": lines, "totals": total_rows}


def work_center_loading(operations: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group operations by work center to show open work and quantity loading."""
    groups: Dict[str, Dict[str, Any]] = {}
    for op in operations:
        wc = str(op.get("work_center") or "").strip() or "Unassigned"
        g = groups.setdefault(wc, {"work_center": wc, "total_ops": 0, "completed_ops": 0, "in_progress_ops": 0,
                                   "pending_ops": 0, "on_hold_ops": 0, "planned_qty": 0.0, "actual_qty": 0.0,
                                   "pending_qty": 0.0, "orders": set()})
        g["total_ops"] += 1
        if op.get("order_number"):
            g["orders"].add(op.get("order_number"))
        planned = max(safe_float(op.get("planned_qty")), 0.0)
        actual = max(safe_float(op.get("actual_qty")), 0.0)
        g["planned_qty"] += planned
        g["actual_qty"] += actual
        status = op.get("status") or "Pending"
        if status == "Completed":
            g["completed_ops"] += 1
        else:
            g["pending_qty"] += max(planned - actual, 0.0)
            if status == "In Progress":
                g["in_progress_ops"] += 1
            elif status == "On Hold":
                g["on_hold_ops"] += 1
            else:
                g["pending_ops"] += 1
    out = []
    for g in groups.values():
        g["order_count"] = len(g.pop("orders"))
        g["open_ops"] = g["total_ops"] - g["completed_ops"]
        g["completion_rate_pct"] = round(g["completed_ops"] / g["total_ops"] * 100.0, 1) if g["total_ops"] else 0.0
        g["achievement_pct"] = round(g["actual_qty"] / g["planned_qty"] * 100.0, 1) if g["planned_qty"] > 0 else 0.0
        g["planned_qty"] = round(g["planned_qty"], 2)
        g["actual_qty"] = round(g["actual_qty"], 2)
        g["pending_qty"] = round(g["pending_qty"], 2)
        out.append(g)
    out.sort(key=lambda x: (-x["open_ops"], -x["pending_qty"], x["work_center"]))
    return out


def tomorrow_plan(rows: Iterable[Dict[str, Any]], rules: Optional[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """Build a finite-capacity plan for tomorrow from open orders in priority order.

    Each line's configured daily capacity is allocated to open orders by priority score.
    Unallocated quantity stays in the backlog. No quantity is invented.
    """
    rules = merge_rules(rules)
    shifts = _clean_shifts(rules)
    line_caps = rules.get("line_capacity") or {}
    default_cap = safe_float(rules.get("default_daily_capacity", 0))
    tomorrow = today + timedelta(days=1)
    open_orders = [r for r in rows if r.get("status") != "Completed" and max(safe_float(r.get("pending_quantity")), 0.0) > 0]
    open_orders.sort(key=lambda r: (-safe_float(r.get("priority_score")), str(r.get("due_date") or "9999"), str(r.get("order_number") or "")))
    remaining: Dict[str, float] = {}
    for r in open_orders:
        line = (r.get("production_line") or "").strip() or "Unassigned"
        if line not in remaining:
            remaining[line] = max(safe_float(line_caps.get(line, default_cap)), 0.0)
    allocated_by_line: Dict[str, float] = {}
    orders_out = []
    total_pending = 0.0
    total_planned = 0.0
    for idx, r in enumerate(open_orders, start=1):
        line = (r.get("production_line") or "").strip() or "Unassigned"
        pending = max(safe_float(r.get("pending_quantity")), 0.0)
        total_pending += pending
        cap_left = remaining.get(line, 0.0)
        alloc = min(pending, cap_left)
        remaining[line] = cap_left - alloc
        allocated_by_line[line] = allocated_by_line.get(line, 0.0) + alloc
        total_planned += alloc
        if cap_left <= 0:
            note = "No daily capacity configured for this line." if max(safe_float(line_caps.get(line, default_cap)), 0.0) <= 0 else "Line capacity is fully allocated to higher-priority orders."
        elif alloc < pending:
            note = "Partial allocation. Remaining quantity stays in the backlog."
        else:
            note = "Full pending quantity allocated."
        orders_out.append({
            "rank": idx, "order_number": r.get("order_number"), "description": r.get("description"),
            "production_line": line, "due_date": r.get("due_date"), "status": r.get("status"),
            "pending_quantity": round(pending, 2), "planned_qty_tomorrow": round(alloc, 2),
            "backlog_after_tomorrow": round(pending - alloc, 2), "priority_score": r.get("priority_score"),
            "note": note,
        })
    lines_out = []
    for line in sorted(remaining.keys()):
        cap = max(safe_float(line_caps.get(line, default_cap)), 0.0)
        alloc = allocated_by_line.get(line, 0.0)
        lines_out.append({
            "line": line, "capacity_per_day": round(cap, 2), "allocated_qty": round(alloc, 2),
            "unused_capacity": round(max(cap - alloc, 0.0), 2),
            "shifts": [{"shift": s["name"], "share_pct": s["share_pct"],
                        "target_qty": round(alloc * s["share_pct"] / 100.0, 2)} for s in shifts],
        })
    available = any(l["capacity_per_day"] > 0 for l in lines_out)
    message = ("Tomorrow's plan allocates each line's configured daily capacity to open orders in priority order. "
               "Remaining quantity stays in the backlog." if available else
               "No daily capacity is configured. Add line capacities in Settings to allocate tomorrow's plan.")
    return {"date": tomorrow.isoformat(), "available": available, "message": message,
            "orders": orders_out, "lines": lines_out, "shifts": shifts,
            "total_planned_qty": round(total_planned, 2), "total_pending_qty": round(total_pending, 2)}


def compare_days(records: Iterable[Dict[str, Any]], today: date) -> Dict[str, Any]:
    by_date: Dict[date, float] = {}
    by_date_planned: Dict[date, float] = {}
    for rec in records:
        d = safe_date(rec.get("record_date"))
        if not d:
            continue
        by_date[d] = by_date.get(d, 0.0) + safe_float(rec.get("quantity"))
        by_date_planned[d] = by_date_planned.get(d, 0.0) + safe_float(rec.get("planned_quantity"))
    yesterday = today - timedelta(days=1)
    today_qty = round(by_date.get(today, 0.0), 2)
    yday_qty = round(by_date.get(yesterday, 0.0), 2)
    change = round(today_qty - yday_qty, 2)
    change_pct = round(change / yday_qty * 100.0, 1) if yday_qty > 0 else None
    trend = []
    for i in range(13, -1, -1):
        d = today - timedelta(days=i)
        trend.append({
            "date": d.isoformat(),
            "actual": round(by_date.get(d, 0.0), 2),
            "planned": round(by_date_planned.get(d, 0.0), 2),
        })
    return {
        "today_date": today.isoformat(),
        "yesterday_date": yesterday.isoformat(),
        "today_quantity": today_qty,
        "yesterday_quantity": yday_qty,
        "change": change,
        "change_pct": change_pct,
        "direction": "up" if change > 0 else ("down" if change < 0 else "flat"),
        "trend": trend,
    }


def data_quality_report(rows: Iterable[Dict[str, Any]], operations: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    rows = list(rows)
    for r in rows:
        flags = r.get("data_issues") or []
        for f in flags:
            issues.append({
                "severity": "warning",
                "entity": "Production order",
                "reference": r.get("order_number"),
                "issue": f,
            })
    count = {}
    for r in rows:
        key = str(r.get("order_number") or "").strip()
        count[key] = count.get(key, 0) + 1
    for key, n in count.items():
        if n > 1:
            issues.append({"severity": "error", "entity": "Production order", "reference": key,
                           "issue": f"Duplicate order number appears {n} times"})
    orphan_ops = 0
    for op in operations:
        if not op.get("order_number"):
            orphan_ops += 1
        elif not (op.get("status") or "").strip():
            issues.append({"severity": "warning", "entity": "Operation", "reference": op.get("order_number"),
                           "issue": f"Operation {op.get('operation_number', '?')} has no status"})
    if orphan_ops:
        issues.append({"severity": "error", "entity": "Operation", "reference": "-",
                       "issue": f"{orphan_ops} operation(s) have no order number"})
    return issues
