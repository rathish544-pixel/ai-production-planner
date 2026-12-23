"""Deterministic, synthetic demo data. Never mixed into SAP live data.

Every record produced here is clearly tagged with source="sap_demo".
Dates are relative to the day the generator runs, so demo data stays current.
"""
import random
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

OP_ROUTES: Dict[str, List[Tuple[str, str, str]]] = {
    "pump": [
        ("0010", "Casting and raw material issue", "WC-MACH-01"),
        ("0020", "CNC machining", "WC-CNC-02"),
        ("0030", "Assembly", "WC-ASSY-03"),
        ("0040", "Pressure test and packing", "WC-TEST-04"),
    ],
    "gearbox": [
        ("0010", "Housing machining", "WC-CNC-02"),
        ("0020", "Gear cutting", "WC-GEAR-05"),
        ("0030", "Sub-assembly", "WC-ASSY-03"),
        ("0040", "Run-in test", "WC-TEST-04"),
    ],
    "valve": [
        ("0010", "Body machining", "WC-CNC-02"),
        ("0020", "Seat lapping", "WC-LAP-06"),
        ("0030", "Assembly", "WC-ASSY-03"),
        ("0040", "Leak test", "WC-TEST-04"),
    ],
    "shaft": [
        ("0010", "Bar cutting", "WC-MACH-01"),
        ("0020", "Turning", "WC-CNC-02"),
        ("0030", "Grinding", "WC-GRIND-07"),
        ("0040", "Inspection", "WC-TEST-04"),
    ],
    "fabricated": [
        ("0010", "Cutting", "WC-FAB-08"),
        ("0020", "Welding", "WC-WELD-09"),
        ("0030", "Painting", "WC-PAINT-10"),
        ("0040", "Final inspection", "WC-TEST-04"),
    ],
}

# order_number, material, description, planned, due offset, progress, line, route, raw marker, has_due_date
_ORDER_TEMPLATES: List[Tuple[str, str, str, float, int, float, str, str, str, bool]] = [
    ("10000401", "FG-PUMP-210", "Hydraulic Pump Assembly", 240, -4, 0.55, "Line A", "pump", "REL", True),
    ("10000402", "FG-GBOX-118", "Gearbox Housing Machining", 180, -2, 0.80, "Line B", "gearbox", "REL", True),
    ("10000403", "FG-VALVE-042", "Control Valve Body", 300, -1, 1.00, "Line C", "valve", "TECO", True),
    ("10000404", "FG-MANIFOLD-77", "Stainless Steel Manifold", 160, 0, 0.45, "Line A", "fabricated", "REL", True),
    ("10000405", "FG-SHAFT-305", "Drive Shaft Assembly", 200, 0, 0.65, "Line D", "shaft", "HOLD", True),
    ("10000406", "FG-HX-064", "Heat Exchanger Core", 120, 1, 0.35, "Line B", "fabricated", "REL", True),
    ("10000407", "FG-IMP-350", "Pump Impeller", 350, 2, 0.10, "Line C", "pump", "REL", True),
    ("10000408", "FG-BRG-220", "Bearing Housing", 220, 3, 0.70, "Line A", "gearbox", "REL", True),
    ("10000409", "FG-GEARSET-14", "Gear Set", 140, 5, 0.25, "Line B", "gearbox", "REL", True),
    ("10000410", "FG-ACT-090", "Valve Actuator", 90, 6, 0.00, "Line D", "valve", "REL", True),
    ("10000411", "FG-FRAME-060", "Frame Weldment", 60, 7, 1.00, "Line A", "fabricated", "TECO", True),
    ("10000412", "FG-GUARD-500", "Coupling Guard", 500, 8, 0.90, "Line C", "fabricated", "REL", True),
    ("10000413", "FG-ROD-110", "Piston Rod", 110, 9, 1.00, "Line D", "shaft", "TECO", True),
    ("10000414", "FG-SEAL-420", "Seal Kit", 420, 10, 0.15, "Line D", "valve", "REL", True),
    ("10000415", "FG-SHROUD-075", "Cooler Fan Shroud", 75, 12, 0.00, "Line A", "fabricated", "CRTD", True),
    ("10000416", "FG-BRACKET-260", "Mounting Bracket", 260, -5, 0.95, "Line C", "fabricated", "REL", True),
    ("10000417", "FG-GASKET-1000", "Gasket Set", 1000, 4, 0.80, "Line B", "valve", "REL", True),
    ("10000418", "FG-FIXTURE-000", "Test Fixture Frame (incomplete master data)", 0, 0, 0.00, "Line D", "fabricated", "", False),
]

# Synthetic material shortages (order number -> shortage quantity). Demo only.
_SHORTAGES = {"10000401": 150, "10000407": 60, "10000409": 25, "10000414": 30}


def demo_orders(today: Optional[date] = None) -> List[Dict[str, Any]]:
    today = today or date.today()
    result: List[Dict[str, Any]] = []
    for order_no, material, desc, planned, due_off, progress, line, route, raw, has_due in _ORDER_TEMPLATES:
        due = today + timedelta(days=due_off) if has_due else None
        start = today - timedelta(days=max(4, abs(due_off) + 5))
        actual = round(planned * progress, 2) if planned > 0 else 0.0
        if raw == "HOLD" and actual >= planned and planned > 0:
            actual = round(planned * 0.9, 2)
        material_available = max(planned - _SHORTAGES.get(order_no, 0), 0.0)
        pending = max(planned - actual, 0.0)
        material_status = "Available" if planned > 0 and material_available >= pending else ("Shortage" if planned > 0 else "Unknown")
        operations = _build_operations(order_no, planned, actual, progress, raw, line, route, start, due, today)
        result.append({
            "order_number": order_no,
            "material_number": material,
            "description": desc,
            "planned_quantity": planned,
            "actual_quantity": actual,
            "start_date": start,
            "due_date": due,
            "raw_status": raw,
            "production_line": line,
            "work_center": operations[0]["work_center"] if operations else "",
            "plant": "1000",
            "remarks": "Demo data" + (" - source master data is incomplete" if not has_due else ""),
            "material": {
                "required_qty": planned,
                "available_qty": material_available,
                "shortage_qty": round(max(pending - material_available, 0.0), 2) if planned > 0 else 0.0,
                "unit": "PC",
                "status": material_status,
                "confirmed": planned > 0,
                "source": "SAP demo dataset (synthetic)",
            },
            "operations": operations,
            "source": "sap_demo",
            "source_ref": "DEMO-S4HANA",
        })
    return result


def _build_operations(order_no: str, planned: float, actual: float, progress: float, raw: str, line: str,
                      route: str, start: date, due: Optional[date], today: date) -> List[Dict[str, Any]]:
    steps = OP_ROUTES[route]
    n = len(steps)
    ops: List[Dict[str, Any]] = []
    if progress >= 1.0 or raw == "TECO":
        completed_count = n
        current_index = -1
    else:
        completed_count = min(int(progress * n), n - 1) if planned > 0 else 0
        current_index = completed_count
    for i, (op_no, desc, wc) in enumerate(steps):
        if i < completed_count:
            status, op_actual = "Completed", planned
        elif i == current_index:
            status = "On Hold" if raw == "HOLD" else ("In Progress" if actual > 0 else "Pending")
            op_actual = actual if status != "Pending" else 0.0
        else:
            status, op_actual = "Pending", 0.0
        op_start = start + timedelta(days=i * 2)
        op_end = min(op_start + timedelta(days=2), due) if due else op_start + timedelta(days=2)
        ops.append({
            "order_number": order_no,
            "operation_number": op_no,
            "sequence": i + 1,
            "description": desc,
            "work_center": wc,
            "production_line": line,
            "planned_qty": planned,
            "actual_qty": round(op_actual, 2),
            "status": status,
            "raw_status": "PCNF" if status == "Completed" else ("PCNF" if status == "In Progress" else ("HOLD" if status == "On Hold" else "OPEN")),
            "start_date": op_start,
            "end_date": op_end,
            "source": "sap_demo",
        })
    return ops


def demo_production_records(today: Optional[date] = None) -> List[Dict[str, Any]]:
    today = today or date.today()
    rng = random.Random(41)
    records: List[Dict[str, Any]] = []
    line_share = [("Line A", 0.38), ("Line B", 0.24), ("Line C", 0.22), ("Line D", 0.16)]
    for offset in range(13, -1, -1):
        d = today - timedelta(days=offset)
        planned = 620.0 + rng.randint(-25, 35)
        if offset == 0:
            planned = 640.0
            actual = 498.0
        else:
            actual = planned - rng.randint(-18, 55)
        for line, share in line_share:
            records.append({
                "order_number": "",
                "record_date": d,
                "quantity": round(actual * share, 2),
                "planned_quantity": round(planned * share, 2),
                "production_line": line,
                "source": "sap_demo",
                "remarks": "Synthetic daily output",
            })
    return records
