"""SAP production order queries."""
from typing import Any, Dict, List, Optional

from .sap_connection import BaseSAPAdapter, get_adapter
from .sap_reader import read_production_orders


def get_production_orders(adapter: Optional[BaseSAPAdapter] = None) -> List[Dict[str, Any]]:
    return read_production_orders(adapter)


def get_order_details(order_number: str, adapter: Optional[BaseSAPAdapter] = None) -> Optional[Dict[str, Any]]:
    for order in get_production_orders(adapter):
        if order["order_number"] == str(order_number):
            return order
    return None


def get_last_completed_operation(operations: List[Dict[str, Any]]) -> Dict[str, str]:
    """For each order, return the completed operation with the highest sequence."""
    last: Dict[str, Dict[str, Any]] = {}
    for op in operations:
        if op.get("status") != "Completed":
            continue
        key = op["order_number"]
        if key not in last or (op.get("sequence") or 0) >= (last[key].get("sequence") or 0):
            last[key] = op
    return {k: {"operation_number": v["operation_number"], "description": v.get("description", ""),
                "work_center": v.get("work_center", "")} for k, v in last.items()}


def get_next_pending_operation(operations: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """For each order, return the first operation that is not complete."""
    pending: Dict[str, Dict[str, Any]] = {}
    for op in sorted(operations, key=lambda o: (o.get("order_number", ""), o.get("sequence") or 0)):
        key = op["order_number"]
        if op.get("status") == "Completed":
            continue
        if key not in pending:
            pending[key] = {"operation_number": op["operation_number"], "description": op.get("description", ""),
                            "status": op.get("status", "Pending"), "work_center": op.get("work_center", "")}
    return pending
