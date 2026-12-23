"""SAP material availability helper."""
from typing import Any, Dict, Optional

from .sap_connection import BaseSAPAdapter
from .sap_reader import read_materials


def get_material_availability(adapter: Optional[BaseSAPAdapter] = None) -> Dict[str, Any]:
    return read_materials(adapter)


def materials_for_orders(order_numbers, adapter: Optional[BaseSAPAdapter] = None,
                         material_numbers=None) -> Dict[str, Any]:
    """Return material records relevant to the given orders.

    Adapters may index stock by order number (demo, middleware) or by material number
    (OData stock API). Filter on both keys; if neither matches, return all records so the
    caller can still match them.
    """
    result = read_materials(adapter)
    if not result.get("available"):
        return result
    wanted = {str(o) for o in order_numbers or []} | {str(m) for m in material_numbers or []}
    mats = result.get("materials", {})
    if not wanted:
        return result
    filtered = {k: v for k, v in mats.items() if k in wanted}
    return {**result, "materials": filtered or mats}
