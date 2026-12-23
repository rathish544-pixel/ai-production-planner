"""SAP operation queries."""
from typing import Any, Dict, List, Optional

from .sap_connection import BaseSAPAdapter
from .sap_reader import read_operations


def get_operations(order_number: Optional[str] = None, adapter: Optional[BaseSAPAdapter] = None) -> List[Dict[str, Any]]:
    ops = read_operations(adapter)
    if order_number:
        ops = [o for o in ops if o["order_number"] == str(order_number)]
    return ops


def get_operation(order_number: str, operation_number: str, adapter: Optional[BaseSAPAdapter] = None) -> Optional[Dict[str, Any]]:
    for op in get_operations(order_number, adapter):
        if op["operation_number"] == str(operation_number):
            return op
    return None


def operation_status_counts(operations: List[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for op in operations:
        status = op.get("status") or "Pending"
        counts[status] = counts.get(status, 0) + 1
    return counts
