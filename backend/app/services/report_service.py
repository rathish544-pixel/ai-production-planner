"""Daily, weekly and monthly production reports with Excel and PDF output."""
import html
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..sap.sap_connection import get_sap_status
from . import planning_engine as pe
from .audit_service import iso_utc, log_action
from .insights_service import _material_shortages, build_analytics, build_planning_overview
from .planner_service import all_operations, all_records, get_rules, list_orders

NAVY = "0B1F3A"
GREEN = "0E7C66"
RED = "B91C1C"
AMBER = "B45309"
LIGHT = "F1F5F9"
BORDER_COLOR = "E2E8F0"


def _fmt(value: Any, decimals: int = 0) -> str:
    if value is None:
        return "-"
    try:
        num = float(value)
        return f"{num:,.{decimals}f}"
    except (TypeError, ValueError):
        return str(value)


def period_for(report_type: str, end_date: date) -> Tuple[date, date, str]:
    if report_type == "daily":
        return end_date, end_date, end_date.strftime("%d %b %Y")
    if report_type == "weekly":
        start = end_date - timedelta(days=6)
        return start, end_date, f"{start.strftime('%d %b')} - {end_date.strftime('%d %b %Y')} (7 days)"
    if report_type == "monthly":
        start = end_date.replace(day=1)
        return start, end_date, end_date.strftime("%B %Y")
    raise ValueError("report_type must be daily, weekly or monthly")


def _period_output(records: List[Dict[str, Any]], start: date, end: date) -> Dict[str, Any]:
    actual = planned = 0.0
    by_day: Dict[str, Dict[str, float]] = {}
    by_line: Dict[str, Dict[str, float]] = {}
    for rec in records:
        d = pe.safe_date(rec.get("record_date"))
        if not d or d < start or d > end:
            continue
        q = pe.safe_float(rec.get("quantity"))
        p = pe.safe_float(rec.get("planned_quantity"))
        actual += q
        planned += p
        day = by_day.setdefault(d.isoformat(), {"date": d.isoformat(), "actual": 0.0, "planned": 0.0})
        day["actual"] += q
        day["planned"] += p
        line_name = rec.get("production_line") or "Unassigned"
        line = by_line.setdefault(line_name, {"line": line_name, "actual": 0.0, "planned": 0.0})
        line["actual"] += q
        line["planned"] += p
    achievement = round(actual / planned * 100.0, 1) if planned > 0 else 0.0
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "planned_quantity": round(planned, 2), "actual_quantity": round(actual, 2),
        "achievement_pct": achievement,
        "by_day": [{**v, "actual": round(v["actual"], 2), "planned": round(v["planned"], 2)} for v in sorted(by_day.values(), key=lambda x: x["date"])],
        "by_line": [{**v, "actual": round(v["actual"], 2), "planned": round(v["planned"], 2),
                     "achievement_pct": round(v["actual"] / v["planned"] * 100.0, 1) if v["planned"] > 0 else 0.0}
                    for v in sorted(by_line.values(), key=lambda x: x["line"])],
    }


def _team_update(summary: Dict[str, Any], data: Dict[str, Any]) -> str:
    k = summary["kpis"]
    lines = [
        f"*{data['label']} Production Update*",
        f"Planned: {_fmt(k['planned_quantity'])} | Actual: {_fmt(k['actual_quantity'])} | Achievement: {k['achievement_pct']:.1f}%",
        f"Pending quantity: {_fmt(k['pending_quantity'])}",
        f"Orders: {k['total_orders']} total | {k['completed_orders']} completed | {k['in_progress_orders']} in progress | {k['delayed_orders']} delayed | {k['at_risk_orders']} at risk",
    ]
    lines.append(f"Planned vs actual: planned {_fmt(k['planned_quantity'])}, actual {_fmt(k['actual_quantity'])}, variance {_fmt(k.get('variance', 0))}.")
    lines.append(f"Pending orders: {k['total_orders'] - k['completed_orders']} | Completed: {k['completed_orders']} | Delayed: {k['delayed_orders']}.")
    if data.get("period_output"):
        po = data["period_output"]
        lines.append(f"Period output ({po['start']} to {po['end']}): {_fmt(po['actual_quantity'])} produced against {_fmt(po['planned_quantity'])} planned ({po['achievement_pct']:.1f}%).")
    teams = data.get("team_summary") or []
    if teams:
        lines.append("Team-wise summary:")
        for t in teams[:12]:
            lines.append(f"- {t['team']}: {_fmt(t['actual_quantity'])} actual / {_fmt(t['planned_quantity'])} planned ({t['achievement_pct']:.1f}%), "
                         f"pending {_fmt(t['pending_quantity'])}, {t['delayed_orders']} delayed of {t['orders']} order(s).")
    plan = data.get("next_day_plan") or {}
    if plan.get("orders"):
        lines.append(f"Next-day plan ({plan.get('date')}): {_fmt(plan.get('total_planned_qty', 0))} of {_fmt(plan.get('total_pending_qty', 0))} pending qty allocated.")
        for o in plan.get("orders", [])[:6]:
            lines.append(f"- {o['order_number']} ({o.get('production_line') or 'no line'}): plan {_fmt(o.get('planned_qty_tomorrow', 0))}, backlog after {_fmt(o.get('backlog_after_tomorrow', 0))}.")
    else:
        lines.append("Next-day plan: no open pending quantity to allocate.")
    if data.get("material_issues"):
        lines.append("Confirmed material issues: " + "; ".join(
            f"{m['order_number']} short by {_fmt(m['shortage_qty'])}" for m in data["material_issues"]))
    else:
        lines.append("Material issues: none confirmed in the available data.")
    lines.append("Priority actions:")
    actions = data.get("priority_actions") or []
    if actions:
        for a in actions[:6]:
            lines.append(f"{a['rank']}. {a['order_number']} - {a['description']} ({a['production_line'] or 'no line'}). {a['suggested_action']}")
    else:
        lines.append("No open priority actions.")
    for remark in data.get("remarks", []):
        lines.append(f"Note: {remark}")
    return "\n".join(lines)


def build_report_data(db: Session, report_type: str, end_date: date) -> Dict[str, Any]:
    report_type = report_type.lower()
    start, end, label = period_for(report_type, end_date)
    overview = build_planning_overview(db)
    analytics = build_analytics(db)
    records = all_records(db)
    orders = list_orders(db, sort="priority")
    summary = overview["kpis"]

    def _order_row(o: Dict[str, Any]) -> Dict[str, Any]:
        return {"order_number": o["order_number"], "description": o["description"],
                "production_line": o.get("production_line") or "", "due_date": o.get("due_date"),
                "status": o.get("status") or "", "planned_quantity": o.get("planned_quantity", 0),
                "actual_quantity": o.get("actual_quantity", 0), "pending_quantity": o.get("pending_quantity", 0),
                "achievement_pct": o.get("achievement_pct") or 0, "delayed_days": o.get("delayed_days") or 0}

    pending_orders = [_order_row(o) for o in orders if o.get("status") != "Completed"]
    pending_orders.sort(key=lambda o: (-o["delayed_days"], str(o.get("due_date") or "9999"), -o["pending_quantity"]))
    completed_orders = [_order_row(o) for o in orders if o.get("status") == "Completed"]
    delayed_orders = [_order_row(o) for o in orders if (o.get("delayed_days") or 0) > 0]
    delayed_orders.sort(key=lambda o: (-o["delayed_days"], -o["pending_quantity"]))

    team_groups: Dict[str, Dict[str, Any]] = {}
    for o in orders:
        team = (o.get("production_line") or "").strip() or "Unassigned"
        g = team_groups.setdefault(team, {"team": team, "orders": 0, "completed_orders": 0, "in_progress_orders": 0,
                                          "delayed_orders": 0, "planned_quantity": 0.0, "actual_quantity": 0.0,
                                          "pending_quantity": 0.0})
        g["orders"] += 1
        if o.get("status") == "Completed":
            g["completed_orders"] += 1
        elif o.get("status") == "In Progress":
            g["in_progress_orders"] += 1
        if (o.get("delayed_days") or 0) > 0:
            g["delayed_orders"] += 1
        g["planned_quantity"] += pe.safe_float(o.get("planned_quantity"))
        g["actual_quantity"] += pe.safe_float(o.get("actual_quantity"))
        g["pending_quantity"] += max(pe.safe_float(o.get("pending_quantity")), 0.0)
    team_summary = []
    for g in sorted(team_groups.values(), key=lambda x: x["team"]):
        for key in ("planned_quantity", "actual_quantity", "pending_quantity"):
            g[key] = round(g[key], 2)
        g["achievement_pct"] = round(g["actual_quantity"] / g["planned_quantity"] * 100.0, 1) if g["planned_quantity"] > 0 else 0.0
        g["variance"] = round(g["actual_quantity"] - g["planned_quantity"], 2)
        team_summary.append(g)

    planned_vs_actual = {
        "planned_quantity": summary.get("planned_quantity", 0), "actual_quantity": summary.get("actual_quantity", 0),
        "pending_quantity": summary.get("pending_quantity", 0), "achievement_pct": summary.get("achievement_pct", 0),
        "variance": summary.get("variance", 0),
        "by_team": [{"team": t["team"], "planned_quantity": t["planned_quantity"], "actual_quantity": t["actual_quantity"],
                    "pending_quantity": t["pending_quantity"], "variance": t["variance"],
                    "achievement_pct": t["achievement_pct"]} for t in team_summary],
    }
    material_issues = overview.get("material_shortages", [])
    operation_pending = [
        {"operation": p["operation"], "work_center": p["work_center"], "pending_ops": p["pending_ops"],
         "in_progress_ops": p["in_progress_ops"], "on_hold_ops": p["on_hold_ops"], "open_ops": p["open_ops"],
         "pending_qty": p["pending_qty"]}
        for p in overview.get("operations_summary", []) if p["open_ops"] > 0
    ]
    period_output = _period_output(records, start, end) if report_type != "daily" else None
    status = get_sap_status(db)
    data_quality = [e for e in overview.get("exceptions", []) if e.get("entity") != "Material"]
    remarks: List[str] = []
    remarks.append("Data source: " + ("SAP Demo Mode (synthetic sample data - not live SAP)." if status.get("mode") == "demo" else f"SAP Live Mode via {status.get('adapter')}."))
    remarks.append(f"Order figures are a snapshot at generation time. Report period: {label}.")
    if data_quality:
        remarks.append(f"{len(data_quality)} data quality item(s) need review. See the exceptions section.")
    if not material_issues:
        remarks.append("No material-related issue is confirmed by the available data. Unconfirmed shortages are not listed.")
    if report_type == "daily":
        compare = overview.get("compare", {})
        remarks.append(f"Today's recorded output is {_fmt(compare.get('today_quantity'))} against {_fmt(compare.get('yesterday_quantity'))} yesterday.")
    exceptions_list = overview.get("exceptions", [])
    data = {
        "report_type": report_type,
        "report_date": end_date.isoformat(),
        "label": label,
        "period": {"start": start.isoformat(), "end": end.isoformat(), "label": label},
        "generated_at": models.utcnow().isoformat() + "Z",
        "data_mode": "demo" if status.get("mode") == "demo" else "live",
        "kpis": summary,
        "material_issues": material_issues,
        "operation_pending": operation_pending,
        "priority_actions": overview.get("revised_priority", [])[:10],
        "overdue_orders": [{"order_number": o["order_number"], "description": o["description"], "due_date": o["due_date"],
                            "delayed_days": o["delayed_days"], "pending_quantity": o["pending_quantity"]} for o in overview.get("overdue", [])],
        "at_risk_orders": [{"order_number": o["order_number"], "description": o["description"], "due_date": o["due_date"],
                            "status": o["status"], "pending_quantity": o["pending_quantity"]} for o in overview.get("at_risk", [])],
        "period_output": period_output,
        "compare": overview.get("compare", {}),
        "exceptions": exceptions_list,
        "remarks": remarks,
        "pending_analysis": analytics.get("pending_analysis", []),
        "lines": analytics.get("lines", []),
        "pending_orders": pending_orders,
        "completed_orders": completed_orders,
        "delayed_orders": delayed_orders,
        "team_summary": team_summary,
        "planned_vs_actual": planned_vs_actual,
        "next_day_plan": overview.get("tomorrow_plan", {}),
    }
    data["team_update"] = _team_update(data, data)
    return data


# ---------------------------------------------------------------------------
# Excel report
# ---------------------------------------------------------------------------

def _set_cell(cell, value):
    """Write a value and keep text that starts with '=' as plain text, not an Excel formula."""
    cell.value = value
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"
    return cell


def _header(ws, row: int, labels: List[str], widths: Optional[List[int]] = None, fill_hex: str = NAVY) -> None:
    fill = PatternFill("solid", fgColor=fill_hex)
    font = Font(color="FFFFFF", bold=True, size=10)
    for i, label in enumerate(labels, start=1):
        c = ws.cell(row=row, column=i, value=label)
        c.fill = fill
        c.font = font
        c.alignment = Alignment(vertical="center", wrap_text=True)
    if widths:
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w


def _write_excel_report(path: Path, data: Dict[str, Any], orders: List[Dict[str, Any]], operations: List[Dict[str, Any]]) -> None:
    wb = Workbook()
    thin = Side(style="thin", color=BORDER_COLOR)
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    k = data["kpis"]
    title = {"daily": "Daily Production Report", "weekly": "Weekly Production Summary", "monthly": "Monthly Production Summary"}[data["report_type"]]

    ws = wb.active
    ws.title = "Report Summary"
    ws.sheet_view.showGridLines = False
    ws["A1"] = title
    ws["A1"].font = Font(size=18, bold=True, color=NAVY)
    ws["A2"] = f"Period: {data['label']}   |   Generated: {data['generated_at'][:16].replace('T', ' ')} UTC"
    ws["A2"].font = Font(size=10, color="64748B")
    ws["A3"] = "Data source: " + ("SAP Demo Mode (synthetic sample data)" if data["data_mode"] == "demo" else "SAP Live Mode")
    ws["A3"].font = Font(size=9, italic=True, color=AMBER if data["data_mode"] == "demo" else GREEN)
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 22

    row = 5
    ws.cell(row=row, column=1, value="Key Figure").font = Font(bold=True, color="FFFFFF")
    ws.cell(row=row, column=1).fill = PatternFill("solid", fgColor=NAVY)
    ws.cell(row=row, column=2, value="Value").font = Font(bold=True, color="FFFFFF")
    ws.cell(row=row, column=2).fill = PatternFill("solid", fgColor=NAVY)
    figures = [
        ("Report Date", data["report_date"], "@"), ("Period", data["period"]["label"], "@"),
        ("Total Production Orders", k["total_orders"], "#,##0"), ("Completed Orders", k["completed_orders"], "#,##0"),
        ("In-Progress Orders", k["in_progress_orders"], "#,##0"), ("Delayed Orders", k["delayed_orders"], "#,##0"),
        ("At-Risk Orders", k["at_risk_orders"], "#,##0"), ("On-Hold Orders", k["on_hold_orders"], "#,##0"),
        ("Planned Production Quantity", k["planned_quantity"], "#,##0.##"),
        ("Actual Production Quantity", k["actual_quantity"], "#,##0.##"),
        ("Achievement %", k["achievement_pct"], '0.0"%"'), ("Pending Production Quantity", k["pending_quantity"], "#,##0.##"),
    ]
    for label, value, fmt in figures:
        row += 1
        a = ws.cell(row=row, column=1, value=label)
        b = ws.cell(row=row, column=2, value=value)
        a.border = border
        b.border = border
        b.number_format = fmt

    if data.get("period_output"):
        po = data["period_output"]
        row += 3
        ws.cell(row=row, column=1, value="Period Output (recorded daily output)").font = Font(bold=True, size=12, color=NAVY)
        for label, value, fmt in (("Period Start", po["start"], "@"), ("Period End", po["end"], "@"),
                                  ("Planned Output", po["planned_quantity"], "#,##0.##"),
                                  ("Actual Output", po["actual_quantity"], "#,##0.##"),
                                  ("Output Achievement %", po["achievement_pct"], '0.0"%"')):
            row += 1
            ws.cell(row=row, column=1, value=label).border = border
            c = ws.cell(row=row, column=2, value=value)
            c.border = border
            c.number_format = fmt

    row += 3
    ws.cell(row=row, column=1, value="Remarks").font = Font(bold=True, size=12, color=NAVY)
    for remark in data["remarks"]:
        row += 1
        _set_cell(ws.cell(row=row, column=1), remark).alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)

    # Orders sheet
    ws2 = wb.create_sheet("Orders")
    order_headers = ["Order Number", "Material", "Description", "Line", "Planned Qty", "Actual Qty", "Pending Qty",
                     "Achievement %", "Due Date", "Status", "Delay Days", "Remarks"]
    _header(ws2, 1, order_headers, [14, 16, 30, 12, 12, 12, 12, 13, 12, 14, 10, 34])
    for r_idx, o in enumerate(orders, start=2):
        values = [o["order_number"], o["material_number"], o["description"], o["production_line"], o["planned_quantity"],
                  o["actual_quantity"], o["pending_quantity"], o["achievement_pct"] or 0, o["due_date"] or "", o["status"],
                  o["delayed_days"], o["remarks"]]
        for c_idx, v in enumerate(values, start=1):
            cell = _set_cell(ws2.cell(row=r_idx, column=c_idx), v)
            cell.border = border
            if c_idx in (5, 6, 7):
                cell.number_format = "#,##0.##"
            if c_idx == 8:
                cell.number_format = '0.0"%"'
    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = f"A1:L{max(len(orders) + 1, 1)}"

    # Operations sheet
    ws3 = wb.create_sheet("Operation Pending")
    _header(ws3, 1, ["Operation", "Work Center", "Open Ops", "Pending Ops", "In Progress Ops", "On Hold Ops", "Pending Qty"],
            [38, 18, 11, 12, 16, 12, 14])
    for r_idx, op in enumerate(data["operation_pending"], start=2):
        vals = [op["operation"], op["work_center"], op["open_ops"], op["pending_ops"], op["in_progress_ops"], op["on_hold_ops"], op["pending_qty"]]
        for c_idx, v in enumerate(vals, start=1):
            cell = _set_cell(ws3.cell(row=r_idx, column=c_idx), v)
            cell.border = border
    if not data["operation_pending"]:
        ws3.cell(row=2, column=1, value="No open operations.")
    ws3.freeze_panes = "A2"

    # Priority actions sheet
    ws4 = wb.create_sheet("Priority Actions")
    _header(ws4, 1, ["Rank", "Order Number", "Description", "Line", "Due Date", "Status", "Pending Qty", "Delay Days", "Suggested Action"],
            [7, 14, 28, 12, 12, 14, 12, 10, 70])
    for r_idx, a in enumerate(data["priority_actions"], start=2):
        vals = [a["rank"], a["order_number"], a["description"], a["production_line"], a["due_date"] or "", a["status"],
                a["pending_quantity"], a["delayed_days"], a["suggested_action"]]
        for c_idx, v in enumerate(vals, start=1):
            cell = _set_cell(ws4.cell(row=r_idx, column=c_idx), v)
            cell.border = border
    ws4.freeze_panes = "A2"

    # Exceptions sheet
    ws5 = wb.create_sheet("Exceptions")
    _header(ws5, 1, ["Severity", "Entity", "Reference", "Issue"], [10, 18, 16, 90])
    for r_idx, e in enumerate(data.get("exceptions", []), start=2):
        vals = [e.get("severity", ""), e.get("entity", ""), e.get("reference", ""), e.get("issue", "")]
        for c_idx, v in enumerate(vals, start=1):
            cell = _set_cell(ws5.cell(row=r_idx, column=c_idx), v)
            cell.border = border
    if not data.get("exceptions"):
        ws5.cell(row=2, column=1, value="No exceptions.")
    ws5.freeze_panes = "A2"

    def _data_sheet(name: str, headers: List[str], widths: List[int], rows: List[List[Any]], empty_text: str) -> None:
        s = wb.create_sheet(name)
        _header(s, 1, headers, widths)
        for r_idx, vals in enumerate(rows, start=2):
            for c_idx, v in enumerate(vals, start=1):
                cell = _set_cell(s.cell(row=r_idx, column=c_idx), v)
                cell.border = border
                if isinstance(v, (int, float)):
                    cell.number_format = "#,##0.##"
        if not rows:
            s.cell(row=2, column=1, value=empty_text)
        s.freeze_panes = "A2"

    _data_sheet("Pending Orders", ["Order Number", "Description", "Line", "Due Date", "Status", "Planned Qty", "Actual Qty", "Pending Qty", "Achievement %", "Delay Days"],
                [14, 32, 14, 12, 14, 12, 12, 12, 13, 10],
                [[o["order_number"], o["description"], o.get("production_line") or "", o.get("due_date") or "", o["status"],
                  o["planned_quantity"], o["actual_quantity"], o["pending_quantity"], o["achievement_pct"], o["delayed_days"]]
                 for o in data.get("pending_orders", [])], "No pending orders.")
    _data_sheet("Completed Orders", ["Order Number", "Description", "Line", "Due Date", "Status", "Planned Qty", "Actual Qty", "Achievement %"],
                [14, 32, 14, 12, 14, 12, 12, 13],
                [[o["order_number"], o["description"], o.get("production_line") or "", o.get("due_date") or "", o["status"],
                  o["planned_quantity"], o["actual_quantity"], o["achievement_pct"]]
                 for o in data.get("completed_orders", [])], "No completed orders.")
    _data_sheet("Delayed Orders", ["Order Number", "Description", "Line", "Due Date", "Status", "Pending Qty", "Delay Days"],
                [14, 32, 14, 12, 14, 12, 10],
                [[o["order_number"], o["description"], o.get("production_line") or "", o.get("due_date") or "", o["status"],
                  o["pending_quantity"], o["delayed_days"]]
                 for o in data.get("delayed_orders", [])], "No delayed orders.")
    _data_sheet("Team Summary", ["Team / Line", "Orders", "Completed", "In Progress", "Delayed", "Planned Qty", "Actual Qty", "Pending Qty", "Variance", "Achievement %"],
                [20, 10, 11, 11, 9, 13, 13, 13, 12, 13],
                [[t["team"], t["orders"], t["completed_orders"], t["in_progress_orders"], t["delayed_orders"],
                  t["planned_quantity"], t["actual_quantity"], t["pending_quantity"], t["variance"], t["achievement_pct"]]
                 for t in data.get("team_summary", [])], "No team data.")
    plan = data.get("next_day_plan") or {}
    _data_sheet("Next-Day Plan", ["Rank", "Order Number", "Description", "Line", "Due Date", "Status", "Pending Qty", "Plan Qty", "Backlog After", "Note"],
                [7, 14, 32, 14, 12, 14, 12, 12, 13, 48],
                [[o["rank"], o["order_number"], o["description"], o.get("production_line") or "", o.get("due_date") or "",
                  o["status"], o["pending_quantity"], o["planned_qty_tomorrow"], o["backlog_after_tomorrow"], o["note"]]
                 for o in plan.get("orders", [])],
                f"No next-day plan quantities. {plan.get('message', 'No open pending quantity.')}")

    # Team update sheet
    ws6 = wb.create_sheet("Team Update")
    ws6.column_dimensions["A"].width = 120
    for r_idx, line in enumerate(data["team_update"].split("\n"), start=1):
        cell = _set_cell(ws6.cell(row=r_idx, column=1), line.replace("*", ""))
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(path)
    wb.close()


# ---------------------------------------------------------------------------
# PDF report
# ---------------------------------------------------------------------------

def _pdf_table(rows: List[List[Any]], col_widths: List[float], header_bg=colors.HexColor("#" + NAVY)) -> Table:
    table = Table(rows, colWidths=col_widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), header_bg),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#" + BORDER_COLOR)),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    table.setStyle(TableStyle(style))
    return table


def _esc(value: Any) -> str:
    text = html.escape(str(value if value is not None else ""))
    # The built-in PDF font covers Latin-1 only. Replace other characters so the PDF still builds.
    return text.encode("latin-1", "replace").decode("latin-1")


def _write_pdf_report(path: Path, data: Dict[str, Any]) -> None:
    doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm,
                            title=f"AI Production Planner - {data['report_type'].title()} Report",
                            author="AI Production Planner")
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1x", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=20, textColor=colors.HexColor("#" + NAVY), alignment=0, spaceAfter=2)
    sub = ParagraphStyle("subx", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#64748B"), spaceAfter=8)
    h2 = ParagraphStyle("h2x", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, textColor=colors.HexColor("#" + NAVY), spaceBefore=10, spaceAfter=5)
    body = ParagraphStyle("bodyx", parent=styles["Normal"], fontSize=9, leading=12.5)
    small = ParagraphStyle("smallx", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#475569"), leading=11)
    title = {"daily": "Daily Production Report", "weekly": "Weekly Production Summary", "monthly": "Monthly Production Summary"}[data["report_type"]]
    k = data["kpis"]
    story: List[Any] = [
        Paragraph(_esc(title), h1),
        Paragraph(f"Period: {_esc(data['label'])} &nbsp;|&nbsp; Generated: {_esc(data['generated_at'][:16].replace('T', ' '))} UTC &nbsp;|&nbsp; "
                  + ("SAP Demo Mode (synthetic data)" if data["data_mode"] == "demo" else "SAP Live Mode"), sub),
    ]
    # KPI table: 4 columns x 3 rows of cards.
    kpi_items = [
        ("Total Orders", _fmt(k["total_orders"])), ("Completed", _fmt(k["completed_orders"])),
        ("In Progress", _fmt(k["in_progress_orders"])), ("Delayed", _fmt(k["delayed_orders"])),
        ("Planned Qty", _fmt(k["planned_quantity"])), ("Actual Qty", _fmt(k["actual_quantity"])),
        ("Achievement", f"{k['achievement_pct']:.1f}%"), ("Pending Qty", _fmt(k["pending_quantity"])),
    ]
    kpi_rows = []
    for i in range(0, 8, 4):
        kpi_rows.append([Paragraph(f"<font size=7 color='#64748B'>{_esc(lbl).upper()}</font><br/><font size=13 color='#{NAVY}'><b>{_esc(val)}</b></font>", body) for lbl, val in kpi_items[i:i + 4]])
    kpi_table = Table(kpi_rows, colWidths=[doc.width / 4.0] * 4)
    kpi_table.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#" + BORDER_COLOR)),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#" + BORDER_COLOR)),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(kpi_table)
    story.append(Spacer(1, 6))

    if data.get("period_output"):
        po = data["period_output"]
        story.append(Paragraph("Period Output", h2))
        story.append(Paragraph(
            f"Recorded output from {_esc(po['start'])} to {_esc(po['end'])}: <b>{_fmt(po['actual_quantity'])}</b> produced "
            f"against <b>{_fmt(po['planned_quantity'])}</b> planned ({po['achievement_pct']:.1f}%).", body))

    pva = data.get("planned_vs_actual") or {}
    story.append(Paragraph("Planned vs Actual", h2))
    story.append(Paragraph(
        f"Overall planned <b>{_fmt(pva.get('planned_quantity'))}</b>, actual <b>{_fmt(pva.get('actual_quantity'))}</b>, "
        f"pending <b>{_fmt(pva.get('pending_quantity'))}</b>, variance <b>{_fmt(pva.get('variance'))}</b> "
        f"({pva.get('achievement_pct', 0):.1f}% achievement).", body))
    if pva.get("by_team"):
        rows = [["Team / Line", "Planned qty", "Actual qty", "Pending qty", "Variance", "Achievement"]]
        for t in pva["by_team"]:
            rows.append([_esc(t["team"]), _fmt(t["planned_quantity"]), _fmt(t["actual_quantity"]), _fmt(t.get("pending_quantity")),
                         _fmt(t["variance"]), f"{t['achievement_pct']:.1f}%"])
        story.append(_pdf_table(rows, [54 * mm, 34 * mm, 34 * mm, 34 * mm, 34 * mm, 34 * mm]))
    story.append(Spacer(1, 4))

    teams = data.get("team_summary") or []
    story.append(Paragraph("Team-wise Summary", h2))
    if teams:
        rows = [["Team / Line", "Orders", "Completed", "In progress", "Delayed", "Planned", "Actual", "Pending", "Achievement"]]
        for t in teams[:15]:
            rows.append([_esc(t["team"]), str(t["orders"]), str(t["completed_orders"]), str(t["in_progress_orders"]),
                         str(t["delayed_orders"]), _fmt(t["planned_quantity"]), _fmt(t["actual_quantity"]),
                         _fmt(t["pending_quantity"]), f"{t['achievement_pct']:.1f}%"])
        story.append(_pdf_table(rows, [40 * mm, 18 * mm, 24 * mm, 24 * mm, 20 * mm, 28 * mm, 28 * mm, 28 * mm, 29 * mm]))
    else:
        story.append(Paragraph("No team data.", body))
    story.append(Spacer(1, 4))

    plan = data.get("next_day_plan") or {}
    story.append(Paragraph(f"Next-Day Production Plan ({_esc(plan.get('date') or 'tomorrow')})", h2))
    if plan.get("orders"):
        story.append(Paragraph(
            f"Allocated <b>{_fmt(plan.get('total_planned_qty', 0))}</b> of <b>{_fmt(plan.get('total_pending_qty', 0))}</b> "
            f"pending quantity. Unallocated quantity stays in the backlog. {_esc(plan.get('message', ''))}", small))
        rows = [["#", "Order", "Description", "Line", "Due", "Status", "Pending", "Plan qty", "Backlog", "Note"]]
        for o in plan["orders"][:15]:
            rows.append([str(o["rank"]), _esc(o["order_number"]), _esc(o["description"])[:34], _esc(o.get("production_line") or ""),
                         _esc(o.get("due_date") or "-"), _esc(o["status"]), _fmt(o["pending_quantity"]),
                         _fmt(o["planned_qty_tomorrow"]), _fmt(o["backlog_after_tomorrow"]), Paragraph(_esc(o.get("note", "")), small)])
        story.append(_pdf_table(rows, [8 * mm, 22 * mm, 50 * mm, 20 * mm, 20 * mm, 22 * mm, 20 * mm, 20 * mm, 20 * mm, doc.width - 202 * mm]))
    else:
        story.append(Paragraph("No open pending quantity to allocate for tomorrow.", body))
    story.append(Spacer(1, 4))

    for heading, key, empty_text in (("Pending Orders", "pending_orders", "No pending orders."),
                                     ("Completed Orders", "completed_orders", "No completed orders."),
                                     ("Delayed Orders", "delayed_orders", "No delayed orders.")):
        items = data.get(key) or []
        story.append(Paragraph(heading, h2))
        if items:
            rows = [["Order", "Description", "Line", "Due", "Status", "Pending qty", "Delay"]]
            for o in items[:15]:
                rows.append([_esc(o["order_number"]), _esc(o["description"])[:55], _esc(o.get("production_line") or ""),
                             _esc(o.get("due_date") or "-"), _esc(o["status"]), _fmt(o["pending_quantity"]), str(o["delayed_days"])])
            story.append(_pdf_table(rows, [26 * mm, 100 * mm, 26 * mm, 26 * mm, 30 * mm, 30 * mm, 20 * mm]))
            if len(items) > 15:
                story.append(Paragraph(f"Showing first 15 of {len(items)}. The Excel report contains all rows.", small))
        else:
            story.append(Paragraph(empty_text, body))
        story.append(Spacer(1, 4))

    story.append(Paragraph("Priority Action Items", h2))
    rows = [["#", "Order", "Description", "Line", "Due", "Status", "Pending", "Delay", "Suggested action"]]
    for a in data["priority_actions"][:8]:
        rows.append([str(a["rank"]), _esc(a["order_number"]), _esc(a["description"])[:34], _esc(a["production_line"]), _esc(a["due_date"] or "-"),
                     _esc(a["status"]), _fmt(a["pending_quantity"]), str(a["delayed_days"]), Paragraph(_esc(a["suggested_action"]), small)])
    if len(rows) == 1:
        rows.append(["-", "-", "No open priority actions", "", "", "", "", "", ""])
    story.append(_pdf_table(rows, [8 * mm, 20 * mm, 48 * mm, 18 * mm, 20 * mm, 22 * mm, 18 * mm, 13 * mm, doc.width - 167 * mm]))
    story.append(PageBreak())

    story.append(Paragraph("Operation-wise Pending Status", h2))
    rows = [["Operation", "Work Center", "Open ops", "Pending ops", "In progress", "On hold", "Pending qty"]]
    for op in data["operation_pending"][:14]:
        rows.append([_esc(op["operation"]), _esc(op["work_center"]), str(op["open_ops"]), str(op["pending_ops"]),
                     str(op["in_progress_ops"]), str(op["on_hold_ops"]), _fmt(op["pending_qty"])])
    if len(rows) == 1:
        rows.append(["No open operations.", "", "", "", "", "", ""])
    story.append(_pdf_table(rows, [78 * mm, 34 * mm, 22 * mm, 24 * mm, 24 * mm, 22 * mm, 28 * mm]))
    story.append(Spacer(1, 4))

    story.append(Paragraph("Confirmed Material Issues", h2))
    if data["material_issues"]:
        rows = [["Order", "Material", "Description", "Required", "Available", "Shortage", "Source"]]
        for m in data["material_issues"]:
            rows.append([_esc(m["order_number"]), _esc(m["material_number"]), _esc(m["description"])[:40], _fmt(m["required_qty"]),
                         _fmt(m["available_qty"]), _fmt(m["shortage_qty"]), _esc(m["source"])])
        story.append(_pdf_table(rows, [24 * mm, 30 * mm, 66 * mm, 22 * mm, 22 * mm, 22 * mm, 80 * mm]))
    else:
        story.append(Paragraph("No material-related issue is confirmed by the available data. Unconfirmed shortages are not listed.", body))
    story.append(Spacer(1, 4))

    story.append(Paragraph("Overdue Orders", h2))
    if data["overdue_orders"]:
        rows = [["Order", "Description", "Due date", "Delay (days)", "Pending qty"]]
        for o in data["overdue_orders"][:20]:
            rows.append([_esc(o["order_number"]), _esc(o["description"])[:60], _esc(o["due_date"]), str(o["delayed_days"]), _fmt(o["pending_quantity"])])
        story.append(_pdf_table(rows, [28 * mm, 110 * mm, 30 * mm, 30 * mm, 34 * mm]))
    else:
        story.append(Paragraph("No overdue orders.", body))
    story.append(Spacer(1, 4))

    story.append(Paragraph("Orders at Risk of Missing the Due Date", h2))
    if data["at_risk_orders"]:
        rows = [["Order", "Description", "Due date", "Status", "Pending qty"]]
        for o in data["at_risk_orders"][:20]:
            rows.append([_esc(o["order_number"]), _esc(o["description"])[:60], _esc(o["due_date"]), _esc(o["status"]), _fmt(o["pending_quantity"])])
        story.append(_pdf_table(rows, [28 * mm, 110 * mm, 30 * mm, 32 * mm, 34 * mm]))
    else:
        story.append(Paragraph("No orders in the risk window.", body))
    story.append(Spacer(1, 4))

    story.append(Paragraph("Exceptions and Data Quality", h2))
    if data.get("exceptions"):
        rows = [["Severity", "Entity", "Reference", "Issue"]]
        for e in data["exceptions"][:20]:
            rows.append([_esc(e.get("severity", "")), _esc(e.get("entity", "")), _esc(e.get("reference", "")), Paragraph(_esc(e.get("issue", "")), small)])
        story.append(_pdf_table(rows, [20 * mm, 32 * mm, 28 * mm, doc.width - 80 * mm]))
    else:
        story.append(Paragraph("No exceptions found.", body))
    story.append(Spacer(1, 8))

    story.append(Paragraph("Remarks", h2))
    for remark in data["remarks"]:
        story.append(Paragraph("&bull; " + _esc(remark), body))
    doc.build(story)


def generate_report(db: Session, user: models.User, report_type: str, end_date: Optional[date] = None) -> Dict[str, Any]:
    report_type = (report_type or "daily").lower()
    if report_type not in {"daily", "weekly", "monthly"}:
        raise ValueError("Report type must be daily, weekly or monthly.")
    end_date = end_date or date.today()
    data = build_report_data(db, report_type, end_date)
    orders = list_orders(db, sort="priority")
    operations = all_operations(db)
    report = models.DailyReport(report_date=end_date, report_type=report_type,
                                title=f"{report_type.title()} Production Report - {data['label']}",
                                summary_json=data, team_update=data["team_update"], created_by=user.email)
    db.add(report)
    db.flush()
    excel_path = settings.report_dir / f"{report.id}_{report_type}.xlsx"
    pdf_path = settings.report_dir / f"{report.id}_{report_type}.pdf"
    _write_excel_report(excel_path, data, orders, operations)
    _write_pdf_report(pdf_path, data)
    report.excel_path = str(excel_path.name)
    report.pdf_path = str(pdf_path.name)
    db.commit()
    db.refresh(report)
    log_action(db, "report_generated", user_id=user.id, user_email=user.email, entity_type="report",
               entity_id=report.id, details={"report_type": report_type, "report_date": end_date.isoformat(), "title": report.title})
    return report_to_dict(report, include_summary=True)


def report_to_dict(report: models.DailyReport, include_summary: bool = False) -> Dict[str, Any]:
    out = {
        "id": report.id, "report_date": report.report_date.isoformat(), "report_type": report.report_type,
        "title": report.title, "team_update": report.team_update, "created_by": report.created_by,
        "created_at": iso_utc(report.created_at),
        "excel_url": f"/api/reports/{report.id}/download?format=xlsx",
        "pdf_url": f"/api/reports/{report.id}/download?format=pdf",
        "kpis": (report.summary_json or {}).get("kpis", {}),
    }
    if include_summary:
        out["summary"] = report.summary_json or {}
    return out
