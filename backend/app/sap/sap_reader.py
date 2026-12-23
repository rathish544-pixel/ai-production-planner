"""Read helpers shared by the SAP modules and the API layer."""
from typing import Any, Dict, List

from .sap_connection import BaseSAPAdapter, get_adapter


def read_production_orders(adapter: BaseSAPAdapter = None) -> List[Dict[str, Any]]:
    return (adapter or get_adapter()).read_orders()


def read_operations(adapter: BaseSAPAdapter = None) -> List[Dict[str, Any]]:
    return (adapter or get_adapter()).read_operations()


def read_materials(adapter: BaseSAPAdapter = None) -> Dict[str, Any]:
    return (adapter or get_adapter()).read_materials()


def read_order_raw(order_number: str, adapter: BaseSAPAdapter = None) -> Dict[str, Any]:
    return (adapter or get_adapter()).read_order_raw(order_number)
