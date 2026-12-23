"""SAP connection, adapter selection and status.

Modes:
  demo: synthetic data tagged source="sap_demo". Clearly labelled. Never shown as live SAP.
  live: company-approved adapter (OData, ECC middleware or Windows GUI runner).
        Missing configuration is reported; it is never hidden or replaced with demo data.
"""
import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting, SAPConnection, utcnow
from ..services.demo_data import demo_orders as build_demo_orders
from ..services.planning_engine import safe_date, safe_float

ODATA_ORDER_FIELDS: Dict[str, List[str]] = {
    "order_number": ["ManufacturingOrder", "ProductionOrder"],
    "material_number": ["Material"],
    "description": ["OrderLongText", "ProductionOrderDescription", "MfgOrderDesc"],
    "planned_quantity": ["TotalQuantity"],
    "actual_quantity": ["MfgOrderConfirmedYieldQty", "ConfirmedYieldQuantity"],
    "start_date": ["MfgOrderPlannedStartDate", "ProductionOrderStartDate"],
    "due_date": ["MfgOrderPlannedEndDate", "ProductionOrderEndDate"],
    "production_line": ["ProductionLine", "ProductionPlant"],
    "work_center": ["WorkCenter", "ProductionPlant"],
    "plant": ["ProductionPlant", "Plant"],
    "remarks": ["OrderLongText"],
}
ODATA_OPERATION_FIELDS: Dict[str, List[str]] = {
    "order_number": ["ManufacturingOrder", "ProductionOrder"],
    "operation_number": ["ManufacturingOrderOperation", "Operation"],
    "description": ["MfgOrderOperationText", "OperationDescription"],
    "work_center": ["WorkCenter"],
    "planned_qty": ["OpPlannedTotalQuantity", "OpPlannedQuantity"],
    "actual_qty": ["OpTotalConfirmedYieldQty", "OpConfirmedYieldQuantity"],
    "start_date": ["OpActualExecutionStartDate", "OpErlstSchedldExecStrtDte", "OpLtstSchedldExecStrtDte"],
    "end_date": ["OpActualExecutionEndDate", "OpErlstSchedldExecEndDte", "OpLtstSchedldExecEndDte"],
}
DEFAULT_ORDER_WRITE_MAP = {
    "planned_quantity": "TotalQuantity",
    "due_date": "MfgOrderPlannedEndDate",
    "start_date": "MfgOrderPlannedStartDate",
    "remarks": "OrderLongText",
    "description": "OrderLongText",
}
DEFAULT_OPERATION_WRITE_MAP = {
    "operation_description": "MfgOrderOperationText",
    "work_center": "WorkCenter",
    "description": "MfgOrderOperationText",
}


class SAPError(Exception):
    """Base SAP error shown to the user."""


class SAPNotConfigured(SAPError):
    def __init__(self, missing: List[str], message: Optional[str] = None):
        self.missing = missing
        super().__init__(message or "SAP Live Mode is not configured. Missing: " + ", ".join(missing))


class SAPReadError(SAPError):
    pass


class SAPWriteError(SAPError):
    pass


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().upper() in {"X", "TRUE", "1", "YES"}


def _load_map(env_json: Optional[str], defaults: Dict[str, List[str]], env_name: str = "SAP_FIELD_MAP") -> Dict[str, List[str]]:
    merged = {k: list(v) for k, v in defaults.items()}
    if env_json:
        try:
            override = json.loads(env_json)
        except Exception as exc:
            raise SAPNotConfigured([], f"{env_name} is not valid JSON. Fix the value in backend/.env. No request was sent to SAP.") from exc
        if not isinstance(override, dict):
            raise SAPNotConfigured([], f"{env_name} must be a JSON object. Fix the value in backend/.env. No request was sent to SAP.")
        for k, v in override.items():
            if isinstance(v, list):
                merged[k] = [str(x) for x in v]
            else:
                merged[k] = [str(v)]
    return merged


def _load_write_map(env_json: Optional[str], defaults: Dict[str, str], env_name: str = "SAP_ORDER_WRITE_MAP") -> Dict[str, str]:
    merged = dict(defaults)
    if env_json:
        try:
            override = json.loads(env_json)
        except Exception as exc:
            raise SAPNotConfigured([], f"{env_name} is not valid JSON. Fix the value in backend/.env. No request was sent to SAP.") from exc
        if not isinstance(override, dict):
            raise SAPNotConfigured([], f"{env_name} must be a JSON object. Fix the value in backend/.env. No request was sent to SAP.")
        merged.update({str(k): str(v) for k, v in override.items()})
    return merged


def _pick(raw: Dict[str, Any], candidates: List[str]) -> Any:
    for key in candidates:
        if key in raw and raw[key] not in (None, ""):
            return raw[key]
    # Case-insensitive fallback for middleware variants.
    lower = {k.lower(): v for k, v in raw.items()}
    for key in candidates:
        if key.lower() in lower and lower[key.lower()] not in (None, ""):
            return lower[key.lower()]
    return None


def _derive_order_status(raw: Dict[str, Any]) -> str:
    if _flag(raw.get("OrderIsMarkedForDeletion")):
        return "DLFL"
    if _flag(raw.get("OrderIsLocked")):
        return "LOCKED"
    if _flag(raw.get("OrderIsTechnicallyCompleted")):
        return "TECO"
    if _flag(raw.get("OrderIsClosed")):
        return "CLSD"
    if _flag(raw.get("OrderIsDelivered")):
        return "DLV"
    if _flag(raw.get("OrderIsReleased")) or _flag(raw.get("OrderIsPartiallyReleased")):
        return "REL"
    if _flag(raw.get("OrderIsCreated")):
        return "CRTD"
    return str(raw.get("ProductionOrderStatus") or raw.get("OrderStatus") or raw.get("status") or "")


def _derive_operation_status(raw: Dict[str, Any], actual: float) -> str:
    if _flag(raw.get("OperationIsLocked")):
        return "On Hold"
    if _flag(raw.get("OperationIsConfirmed")) or _flag(raw.get("OperationIsTechlyCompleted")) or _flag(raw.get("OperationIsClosed")):
        return "Completed"
    if _flag(raw.get("OperationIsPartiallyConfirmed")):
        return "In Progress"
    return "In Progress" if actual > 0 else "Pending"


def _normalize_date(value: Any) -> Optional[str]:
    d = safe_date(value)
    return d.isoformat() if d else None


class BaseSAPAdapter:
    mode = "live"
    name = "base"

    def missing_config(self) -> List[str]:
        return []

    def status(self) -> Dict[str, Any]:
        missing = self.missing_config()
        return {"mode": "live", "adapter": self.name, "configured": not missing, "connected": False,
                "status": "not_configured" if missing else "ready", "missing_config": missing,
                "message": ("Missing configuration: " + ", ".join(missing)) if missing
                else "Adapter is configured but has not been tested yet."}

    def check_connection(self) -> Dict[str, Any]:
        return self.status()

    def read_orders(self) -> List[Dict[str, Any]]:
        raise SAPReadError(f"{self.name} adapter does not implement order reads.")

    def read_operations(self) -> List[Dict[str, Any]]:
        raise SAPReadError(f"{self.name} adapter does not implement operation reads.")

    def read_materials(self) -> Dict[str, Any]:
        return {"available": False, "message": "Material availability is not available from this adapter."}

    def read_work_centers(self) -> List[Dict[str, Any]]:
        """Derive work center data from operation records (the routing source)."""
        groups: Dict[str, Dict[str, Any]] = {}
        for op in self.read_operations():
            wc = str(op.get("work_center") or "").strip() or "Unassigned"
            g = groups.setdefault(wc, {"work_center": wc, "production_line": str(op.get("production_line") or ""),
                                       "operation_count": 0, "orders": set()})
            g["operation_count"] += 1
            if op.get("order_number"):
                g["orders"].add(str(op["order_number"]))
            if not g["production_line"] and op.get("production_line"):
                g["production_line"] = str(op["production_line"])
        return [{"work_center": g["work_center"], "production_line": g["production_line"],
                 "operation_count": g["operation_count"], "order_count": len(g["orders"])}
                for g in sorted(groups.values(), key=lambda x: x["work_center"])]

    def read_routings(self, order_number: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return routing operations from operation records, optionally for one order."""
        ops = self.read_operations()
        out = []
        for op in ops:
            if order_number and str(op.get("order_number") or "") != str(order_number):
                continue
            out.append({"order_number": str(op.get("order_number") or ""),
                        "operation_number": str(op.get("operation_number") or ""),
                        "sequence": int(op.get("sequence") or 0),
                        "description": str(op.get("description") or ""),
                        "work_center": str(op.get("work_center") or ""),
                        "production_line": str(op.get("production_line") or ""),
                        "planned_qty": op.get("planned_qty", 0.0), "actual_qty": op.get("actual_qty", 0.0),
                        "status": str(op.get("status") or ""),
                        "start_date": op.get("start_date"), "end_date": op.get("end_date"),
                        "source": str(op.get("source") or "")})
        out.sort(key=lambda r: (r["order_number"], r["sequence"], r["operation_number"]))
        return out

    def read_order_raw(self, order_number: str) -> Dict[str, Any]:
        raise SAPReadError("Single order read is not implemented.")

    def update_order(self, order_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        raise SAPWriteError("Live SAP writes are not implemented for this adapter.")

    def update_operation(self, order_number: str, operation_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        raise SAPWriteError("Live SAP writes are not implemented for this adapter.")


class DemoSAPAdapter(BaseSAPAdapter):
    mode = "demo"
    name = "demo"

    def status(self) -> Dict[str, Any]:
        return {
            "mode": "demo", "adapter": "demo", "configured": True, "connected": True, "status": "demo",
            "missing_config": [],
            "message": "SAP Demo Mode. Synthetic sample data only. No live SAP system is connected.",
        }

    def check_connection(self) -> Dict[str, Any]:
        return self.status()

    def read_orders(self) -> List[Dict[str, Any]]:
        items = []
        for item in build_demo_orders(date.today()):
            items.append({k: item[k] for k in (
                "order_number", "material_number", "description", "planned_quantity", "actual_quantity",
                "start_date", "due_date", "raw_status", "production_line", "work_center", "plant",
                "remarks", "material", "source", "source_ref")})
        return items

    def read_operations(self) -> List[Dict[str, Any]]:
        ops: List[Dict[str, Any]] = []
        for item in build_demo_orders(date.today()):
            for op in item["operations"]:
                ops.append({
                    "order_number": op["order_number"], "operation_number": op["operation_number"],
                    "sequence": op["sequence"], "description": op["description"], "work_center": op["work_center"],
                    "production_line": op["production_line"], "planned_qty": op["planned_qty"],
                    "actual_qty": op["actual_qty"], "status": op["status"], "raw_status": op["raw_status"],
                    "start_date": op["start_date"], "end_date": op["end_date"], "source": "sap_demo",
                })
        return ops

    def read_materials(self) -> Dict[str, Any]:
        materials = {}
        for item in build_demo_orders(date.today()):
            materials[item["order_number"]] = item["material"]
        return {"available": True, "source": "SAP Demo Mode (synthetic)", "materials": materials}

    def update_order(self, order_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        raise SAPWriteError("Demo SAP has no remote system. Approved demo updates are applied to the local labelled demo mirror.")

    def update_operation(self, order_number: str, operation_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        raise SAPWriteError("Demo SAP has no remote system. Approved demo updates are applied to the local labelled demo mirror.")


class ODataSAPAdapter(BaseSAPAdapter):
    name = "odata"

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        cfg = config or {}
        self.base_url = (cfg.get("odata_base_url") or settings.sap_odata_base_url or "").rstrip("/")
        self.orders_path = cfg.get("orders_path") or settings.sap_orders_path
        self.operations_path = cfg.get("operations_path") or settings.sap_operations_path
        self.materials_path = cfg.get("materials_path") if "materials_path" in cfg else settings.sap_materials_path
        if not self.materials_path:
            self.materials_path = settings.sap_materials_path
        self.verify = cfg.get("verify_ssl") if isinstance(cfg.get("verify_ssl"), bool) else settings.sap_verify_ssl
        self.timeout = 20.0
        # Credentials and client are only read from backend environment variables.
        self.username = settings.sap_username or ""
        self.password = settings.sap_password or ""
        self.client_name = cfg.get("client") or settings.sap_client
        self.order_fields = _load_map(settings.sap_field_map, ODATA_ORDER_FIELDS)
        self.operation_fields = _load_map(settings.sap_field_map, ODATA_OPERATION_FIELDS)
        self.order_write_map = _load_write_map(settings.sap_order_write_map, DEFAULT_ORDER_WRITE_MAP, "SAP_ORDER_WRITE_MAP")
        self.op_write_map = _load_write_map(settings.sap_op_write_map, DEFAULT_OPERATION_WRITE_MAP, "SAP_OP_WRITE_MAP")

    def missing_config(self) -> List[str]:
        missing = []
        if not self.base_url:
            missing.append("SAP_ODATA_BASE_URL")
        if not self.username:
            missing.append("SAP_USERNAME")
        if not self.password:
            missing.append("SAP_PASSWORD")
        return missing

    def _params(self, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p: Dict[str, Any] = {"sap-client": self.client_name}
        if extra:
            p.update(extra)
        return p

    def _request(self, method: str, url: str, *, params: Optional[Dict[str, Any]] = None,
                 json_body: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None) -> httpx.Response:
        if self.missing_config():
            raise SAPNotConfigured(self.missing_config())
        try:
            with httpx.Client(auth=(self.username, self.password), verify=self.verify,
                              timeout=self.timeout, follow_redirects=True) as client:
                return client.request(method, url, params=params, json=json_body, headers=headers)
        except httpx.TimeoutException as exc:
            raise SAPReadError("SAP did not answer before the timeout.") from exc
        except httpx.HTTPError as exc:
            raise SAPReadError(f"Could not reach SAP: {type(exc).__name__}") from exc

    @staticmethod
    def _error_text(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            err = data.get("error")
            if isinstance(err, dict):
                msg = err.get("message")
                if isinstance(msg, dict):
                    return str(msg.get("value") or msg)[:500]
                return str(msg or err)[:500]
        except Exception:
            pass
        return (resp.text or "")[:500]

    @staticmethod
    def _extract_items(data: Any) -> List[Dict[str, Any]]:
        if isinstance(data, dict):
            d = data.get("d", data)
            if isinstance(d, dict) and isinstance(d.get("results"), list):
                return d["results"]
            if isinstance(d, list):
                return d
            if isinstance(d.get("value"), list):
                return d["value"]
        return []

    @staticmethod
    def _next_link(data: Any) -> Optional[str]:
        if not isinstance(data, dict):
            return None
        d = data.get("d", data)
        if isinstance(d, dict):
            return d.get("__next") or d.get("@odata.nextLink") or data.get("@odata.nextLink")
        return None

    def _get_all(self, path: str, params: Optional[Dict[str, Any]] = None, max_pages: int = 20) -> List[Dict[str, Any]]:
        url = self.base_url + path
        items: List[Dict[str, Any]] = []
        pages = 0
        while url and pages < max_pages:
            pages += 1
            resp = self._request("GET", url, params=self._params(params) if pages == 1 else None,
                                 headers={"Accept": "application/json"})
            if resp.status_code >= 400:
                raise SAPReadError(f"SAP returned HTTP {resp.status_code}: {self._error_text(resp)}")
            data = resp.json()
            items.extend(self._extract_items(data))
            url = self._next_link(data)
        return items

    def check_connection(self) -> Dict[str, Any]:
        base = self.status()
        if not base["configured"]:
            return base
        try:
            resp = self._request("GET", self.base_url + self.orders_path, params=self._params({"$top": 1}),
                                 headers={"Accept": "application/json"})
            if resp.status_code < 400:
                base.update({"connected": True, "status": "connected", "message": "Connected to SAP S/4HANA OData service."})
            else:
                base.update({"connected": False, "status": "error",
                             "message": f"SAP connection test failed: HTTP {resp.status_code} {self._error_text(resp)}"})
        except SAPError as exc:
            base.update({"connected": False, "status": "error", "message": str(exc)})
        return base

    def _normalize_order(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        f = self.order_fields
        actual = max(safe_float(_pick(raw, f["actual_quantity"])), 0.0)
        return {
            "order_number": str(_pick(raw, f["order_number"]) or ""),
            "material_number": str(_pick(raw, f["material_number"]) or ""),
            "description": str(_pick(raw, f["description"]) or ""),
            "planned_quantity": max(safe_float(_pick(raw, f["planned_quantity"])), 0.0),
            "actual_quantity": actual,
            "start_date": _normalize_date(_pick(raw, f["start_date"])),
            "due_date": _normalize_date(_pick(raw, f["due_date"])),
            "raw_status": _derive_order_status(raw),
            "production_line": str(_pick(raw, f["production_line"]) or ""),
            "work_center": str(_pick(raw, f["work_center"]) or ""),
            "plant": str(_pick(raw, f["plant"]) or ""),
            "remarks": "",
            "material": {"available": False, "note": "Material availability is not included in the order header."},
            "source": "sap_live",
            "source_ref": "SAP_S4HANA_ODATA",
            "_raw": raw,
        }

    def read_orders(self) -> List[Dict[str, Any]]:
        raw_items = self._get_all(self.orders_path, {"$top": 500})
        result = []
        for raw in raw_items:
            norm = self._normalize_order(raw)
            if norm["order_number"]:
                result.append(norm)
        return result

    def _normalize_operation(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        f = self.operation_fields
        planned = max(safe_float(_pick(raw, f["planned_qty"])), 0.0)
        actual = max(safe_float(_pick(raw, f["actual_qty"])), 0.0)
        op_no = str(_pick(raw, f["operation_number"]) or "").strip()
        try:
            sequence = int(float(op_no))
        except ValueError:
            sequence = 0
        return {
            "order_number": str(_pick(raw, f["order_number"]) or ""),
            "operation_number": op_no,
            "sequence": sequence,
            "description": str(_pick(raw, f["description"]) or ""),
            "work_center": str(_pick(raw, f["work_center"]) or ""),
            "production_line": "",
            "planned_qty": planned,
            "actual_qty": actual,
            "status": _derive_operation_status(raw, actual),
            "raw_status": "",
            "start_date": _normalize_date(_pick(raw, f["start_date"])),
            "end_date": _normalize_date(_pick(raw, f["end_date"])),
            "source": "sap_live",
            "_raw": raw,
        }

    def read_operations(self) -> List[Dict[str, Any]]:
        raw_items = self._get_all(self.operations_path, {"$top": 500})
        result = []
        for raw in raw_items:
            norm = self._normalize_operation(raw)
            if norm["order_number"] and norm["operation_number"]:
                result.append(norm)
        return result

    def read_materials(self) -> Dict[str, Any]:
        if not self.materials_path:
            return {"available": False, "message": "Material availability is not configured. Set SAP_MATERIALS_PATH or the SAP Connection page to an approved stock API."}
        try:
            items = self._get_all(self.materials_path, {"$top": 500})
        except SAPError as exc:
            return {"available": False, "message": str(exc)}
        materials = {}
        for raw in items:
            mat = str(raw.get("Material") or raw.get("material") or "")
            if not mat:
                continue
            materials[mat] = {
                "available_qty": safe_float(raw.get("AvailableStock") or raw.get("available_qty") or raw.get("MatlWrhsStkQtyInMatlBaseUnit")),
                "unit": str(raw.get("MaterialBaseUnit") or raw.get("unit") or ""),
                "plant": str(raw.get("Plant") or raw.get("plant") or ""),
                "source": "SAP live material API",
                "confirmed": True,
            }
        return {"available": True, "source": "SAP live material API", "materials": materials}

    def read_order_raw(self, order_number: str) -> Dict[str, Any]:
        url = self.base_url + self.orders_path + "('" + order_number.replace("'", "''") + "')"
        resp = self._request("GET", url, params=self._params(), headers={"Accept": "application/json"})
        if resp.status_code >= 400:
            raise SAPReadError(f"Could not read order {order_number}: HTTP {resp.status_code} {self._error_text(resp)}")
        data = resp.json()
        d = data.get("d", data) if isinstance(data, dict) else {}
        if not isinstance(d, dict):
            raise SAPReadError("Unexpected SAP response for the order.")
        return d

    def _csrf(self, client: httpx.Client) -> str:
        resp = client.get(self.base_url + self.orders_path, params=self._params({"$top": 0}),
                          headers={"x-csrf-token": "Fetch", "x-requested-with": "XMLHttpRequest", "Accept": "application/json"})
        token = resp.headers.get("x-csrf-token")
        if resp.status_code >= 400 or not token:
            raise SAPWriteError(f"Could not get a CSRF token from SAP: HTTP {resp.status_code} {self._error_text(resp)}")
        return token

    def _patch(self, url: str, body: Dict[str, Any], if_match: str = "*") -> httpx.Response:
        if self.missing_config():
            raise SAPNotConfigured(self.missing_config())
        try:
            with httpx.Client(auth=(self.username, self.password), verify=self.verify,
                              timeout=self.timeout, follow_redirects=True) as client:
                token = self._csrf(client)
                headers = {"x-csrf-token": token, "x-requested-with": "XMLHttpRequest", "If-Match": if_match,
                           "Content-Type": "application/json", "Accept": "application/json"}
                return client.patch(url, params=self._params(), json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise SAPWriteError(f"SAP write failed before a response: {type(exc).__name__}") from exc

    @staticmethod
    def _compare(field: str, intended: Any, actual: Any) -> bool:
        if actual is None:
            return False
        if field in {"start_date", "due_date"}:
            return safe_date(intended) == safe_date(actual)
        if field in {"planned_quantity", "actual_quantity"}:
            return abs(safe_float(intended) - safe_float(actual)) < 0.001
        return str(intended).strip() == str(actual).strip()

    def update_order(self, order_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        body: Dict[str, Any] = {}
        unmapped = []
        for field, value in changes.items():
            sap_field = self.order_write_map.get(field)
            if not sap_field:
                unmapped.append(field)
                continue
            if field in {"start_date", "due_date"}:
                body[sap_field] = f"{safe_date(value)}T00:00:00" if safe_date(value) else None
            elif field in {"planned_quantity", "actual_quantity"}:
                body[sap_field] = str(value)
            else:
                body[sap_field] = value
        if unmapped:
            raise SAPWriteError(
                "This OData adapter is not configured to write: " + ", ".join(unmapped) +
                ". Confirm writable fields with your SAP team and set SAP_ORDER_WRITE_MAP. No change was sent to SAP."
            )
        if not body:
            raise SAPWriteError("No writable fields were proposed.")
        url = self.base_url + self.orders_path + "('" + order_number.replace("'", "''") + "')"
        resp = self._patch(url, body)
        if resp.status_code >= 400:
            raise SAPWriteError(f"SAP rejected the order update: HTTP {resp.status_code} {self._error_text(resp)}")
        after = self.read_order_raw(order_number)
        mismatches = []
        for field, value in changes.items():
            sap_field = self.order_write_map.get(field)
            if sap_field and sap_field in after and not self._compare(field, value, after.get(sap_field)):
                mismatches.append(f"{field}: wanted {value}, read back {after.get(sap_field)}")
        if mismatches:
            raise SAPWriteError("SAP accepted the request, but verification failed: " + "; ".join(mismatches))
        return {"status": "success", "mode": "live", "adapter": "odata", "order_number": order_number,
                "sent_fields": list(body.keys()), "verified": True}

    def _find_operation_raw(self, order_number: str, operation_number: str) -> Dict[str, Any]:
        order_field = self.operation_fields["order_number"][0]
        op_field = self.operation_fields["operation_number"][0]
        flt = f"{order_field} eq '{order_number.replace(chr(39), chr(39) * 2)}' and {op_field} eq '{operation_number.replace(chr(39), chr(39) * 2)}'"
        resp = self._request("GET", self.base_url + self.operations_path, params=self._params({"$filter": flt, "$top": 2}),
                             headers={"Accept": "application/json"})
        if resp.status_code >= 400:
            raise SAPReadError(f"Could not read operation {operation_number}: HTTP {resp.status_code} {self._error_text(resp)}")
        items = self._extract_items(resp.json())
        if not items:
            raise SAPWriteError(f"Operation {operation_number} was not found on order {order_number}.")
        return items[0]

    def update_operation(self, order_number: str, operation_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        body: Dict[str, Any] = {}
        unmapped = []
        for field, value in changes.items():
            sap_field = self.op_write_map.get(field)
            if sap_field:
                body[sap_field] = value
            else:
                unmapped.append(field)
        if unmapped:
            raise SAPWriteError(
                "This OData adapter is not configured to write: " + ", ".join(unmapped) +
                ". API_PRODUCTION_ORDER_2_SRV does not normally allow direct operation status or yield changes. "
                "Use an approved confirmation/middleware API or the GUI runner, or set SAP_OP_WRITE_MAP after approval. "
                "No change was sent to SAP."
            )
        if not body:
            raise SAPWriteError("No writable fields were proposed.")
        raw = self._find_operation_raw(order_number, operation_number)
        key1 = raw.get("OrderInternalBillOfOperations")
        key2 = raw.get("OrderIntBillOfOperationsItem")
        if not key1 or not key2:
            raise SAPWriteError("Operation key fields OrderInternalBillOfOperations / OrderIntBillOfOperationsItem were not found.")
        url = self.base_url + self.operations_path + f"(OrderInternalBillOfOperations='{key1}',OrderIntBillOfOperationsItem='{key2}')"
        etag = raw.get("LastChangeDateTime")
        if_match = f"W/\"'{etag}'\"" if etag else "*"
        resp = self._patch(url, body, if_match=if_match)
        if resp.status_code >= 400:
            raise SAPWriteError(f"SAP rejected the operation update: HTTP {resp.status_code} {self._error_text(resp)}")
        after = self._find_operation_raw(order_number, operation_number)
        mismatches = []
        for field, value in changes.items():
            sap_field = self.op_write_map.get(field)
            if sap_field and sap_field in after and str(after.get(sap_field)).strip() != str(value).strip():
                mismatches.append(f"{field}: wanted {value}, read back {after.get(sap_field)}")
        if mismatches:
            raise SAPWriteError("SAP accepted the request, but verification failed: " + "; ".join(mismatches))
        return {"status": "success", "mode": "live", "adapter": "odata", "order_number": order_number,
                "operation_number": operation_number, "sent_fields": list(body.keys()), "verified": True}


class MiddlewareSAPAdapter(BaseSAPAdapter):
    """REST contract for a company-approved ECC RFC/BAPI middleware.

    GET  {base}/health
    GET  {base}/production-orders
    GET  {base}/production-operations
    GET  {base}/materials
    GET  {base}/production-orders/{order}
    PATCH {base}/production-orders/{order}        body: {"changes": {...}}
    PATCH {base}/production-operations/{order}/{operation}  body: {"changes": {...}}
    """
    name = "ecc_middleware"
    url_env = "SAP_ECC_MIDDLEWARE_URL"
    token_env = "SAP_ECC_MIDDLEWARE_TOKEN"

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        cfg = config or {}
        self.base_url = (cfg.get("middleware_base_url") or settings.sap_ecc_middleware_url or "").rstrip("/")
        # Middleware tokens are secrets and stay in backend environment variables only.
        self.token = settings.sap_ecc_middleware_token or ""

    def missing_config(self) -> List[str]:
        missing = []
        if not self.base_url:
            missing.append("SAP_ECC_MIDDLEWARE_URL")
        if not self.token:
            missing.append("SAP_ECC_MIDDLEWARE_TOKEN")
        return missing

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=25.0, verify=True, follow_redirects=True)

    def check_connection(self) -> Dict[str, Any]:
        base = self.status()
        if not base["configured"]:
            return base
        try:
            with self._client() as client:
                resp = client.get(self.base_url + "/health", headers=self._headers())
            if resp.status_code < 400:
                base.update({"connected": True, "status": "connected", "message": "Connected to the approved SAP middleware."})
            else:
                base.update({"connected": False, "status": "error", "message": f"Middleware health check failed: HTTP {resp.status_code}"})
        except httpx.HTTPError as exc:
            base.update({"connected": False, "status": "error", "message": f"Could not reach middleware: {type(exc).__name__}"})
        return base

    def _get(self, path: str) -> Any:
        if self.missing_config():
            raise SAPNotConfigured(self.missing_config())
        try:
            with self._client() as client:
                resp = client.get(self.base_url + path, headers=self._headers())
        except httpx.HTTPError as exc:
            raise SAPReadError(f"Could not reach SAP middleware: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise SAPReadError(f"SAP middleware returned HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def _list(self, path: str) -> List[Dict[str, Any]]:
        data = self._get(path)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("items", "results", "orders", "operations", "data"):
                if isinstance(data.get(key), list):
                    return data[key]
        return []

    def read_orders(self) -> List[Dict[str, Any]]:
        raw = self._list("/production-orders")
        out = []
        for r in raw:
            out.append({
                "order_number": str(r.get("order_number") or r.get("order") or ""),
                "material_number": str(r.get("material_number") or r.get("material") or ""),
                "description": str(r.get("description") or ""),
                "planned_quantity": max(safe_float(r.get("planned_quantity")), 0.0),
                "actual_quantity": max(safe_float(r.get("actual_quantity")), 0.0),
                "start_date": _normalize_date(r.get("start_date")),
                "due_date": _normalize_date(r.get("due_date")),
                "raw_status": str(r.get("raw_status") or r.get("status") or ""),
                "production_line": str(r.get("production_line") or ""),
                "work_center": str(r.get("work_center") or ""),
                "plant": str(r.get("plant") or ""),
                "remarks": str(r.get("remarks") or ""),
                "material": r.get("material") if isinstance(r.get("material"), dict) else {"available": False},
                "source": "sap_live", "source_ref": "SAP_ECC_MIDDLEWARE",
            })
        return out

    def read_operations(self) -> List[Dict[str, Any]]:
        raw = self._list("/production-operations")
        out = []
        for r in raw:
            actual = max(safe_float(r.get("actual_qty")), 0.0)
            out.append({
                "order_number": str(r.get("order_number") or r.get("order") or ""),
                "operation_number": str(r.get("operation_number") or r.get("operation") or ""),
                "sequence": int(safe_float(r.get("sequence")) or 0),
                "description": str(r.get("description") or ""),
                "work_center": str(r.get("work_center") or ""),
                "production_line": str(r.get("production_line") or ""),
                "planned_qty": max(safe_float(r.get("planned_qty")), 0.0),
                "actual_qty": actual,
                "status": str(r.get("status") or ("In Progress" if actual > 0 else "Pending")),
                "raw_status": str(r.get("raw_status") or ""),
                "start_date": _normalize_date(r.get("start_date")),
                "end_date": _normalize_date(r.get("end_date")),
                "source": "sap_live",
            })
        return out

    def read_materials(self) -> Dict[str, Any]:
        try:
            data = self._get("/materials")
        except SAPError as exc:
            return {"available": False, "message": str(exc)}
        materials = data.get("materials") if isinstance(data, dict) and isinstance(data.get("materials"), dict) else data
        if not isinstance(materials, dict):
            return {"available": False, "message": "The middleware materials response has an unexpected format."}
        return {"available": True, "source": "SAP middleware material API", "materials": materials}

    def read_order_raw(self, order_number: str) -> Dict[str, Any]:
        data = self._get(f"/production-orders/{quote(order_number, safe='')}")
        if isinstance(data, dict) and isinstance(data.get("order"), dict):
            return data["order"]
        return data if isinstance(data, dict) else {}

    def read_operation_raw(self, order_number: str, operation_number: str) -> Dict[str, Any]:
        data = self._get(f"/production-operations/{quote(order_number, safe='')}/{quote(operation_number, safe='')}")
        if isinstance(data, dict) and isinstance(data.get("operation"), dict):
            return data["operation"]
        return data if isinstance(data, dict) else {}

    def _patch(self, path: str, changes: Dict[str, Any]) -> httpx.Response:
        if self.missing_config():
            raise SAPNotConfigured(self.missing_config())
        try:
            with self._client() as client:
                return client.patch(self.base_url + path, headers=self._headers(), json={"changes": changes})
        except httpx.HTTPError as exc:
            raise SAPWriteError(f"Could not reach SAP middleware: {type(exc).__name__}") from exc

    def update_order(self, order_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        resp = self._patch(f"/production-orders/{quote(order_number, safe='')}", changes)
        if resp.status_code >= 400:
            raise SAPWriteError(f"SAP middleware rejected the update: HTTP {resp.status_code} {resp.text[:300]}")
        after = self.read_order_raw(order_number)
        mismatches = [f for f, v in changes.items() if not self._verify_value(f, v, after.get(f))]
        if mismatches:
            raise SAPWriteError("Middleware accepted the update, but read-back verification failed for: " + ", ".join(mismatches))
        return {"status": "success", "mode": "live", "adapter": self.name, "order_number": order_number, "verified": True, "response": resp.json() if resp.content else {}}

    def update_operation(self, order_number: str, operation_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        resp = self._patch(f"/production-operations/{quote(order_number, safe='')}/{quote(operation_number, safe='')}", changes)
        if resp.status_code >= 400:
            raise SAPWriteError(f"SAP middleware rejected the operation update: HTTP {resp.status_code} {resp.text[:300]}")
        after = self.read_operation_raw(order_number, operation_number)
        mismatches = [f for f, v in changes.items() if not self._verify_value(f, v, after.get(f))]
        if mismatches:
            raise SAPWriteError("Middleware accepted the update, but read-back verification failed for: " + ", ".join(mismatches))
        return {"status": "success", "mode": "live", "adapter": self.name, "order_number": order_number,
                "operation_number": operation_number, "verified": True, "response": resp.json() if resp.content else {}}

    @staticmethod
    def _verify_value(field: str, intended: Any, actual: Any) -> bool:
        if actual is None:
            return False
        if field in {"start_date", "due_date"}:
            return safe_date(intended) == safe_date(actual)
        if field in {"planned_quantity", "actual_quantity"}:
            return abs(safe_float(intended) - safe_float(actual)) < 0.001
        return str(intended).strip().lower() == str(actual).strip().lower()


class GuiRunnerSAPAdapter(MiddlewareSAPAdapter):
    """Authorized Windows GUI runner integration point.

    Contract (documented in docs/SAP_INTEGRATION.md):
      GET  {base}/health
      GET  {base}/api/production-orders
      GET  {base}/api/production-operations
      GET  {base}/api/production-orders/{order}
      GET  {base}/api/production-operations/{order}/{operation}
      POST {base}/api/execute  body: {"action": "update_order"|"update_operation", "order_number": ..., "operation_number": ..., "changes": {...}}
    The runner must return the new record, or the adapter reads it back for verification.
    """
    name = "gui_runner"

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        cfg = config or {}
        self.base_url = (cfg.get("gui_runner_url") or settings.sap_gui_runner_url or "").rstrip("/")
        # Runner tokens are secrets and stay in backend environment variables only.
        self.token = settings.sap_gui_runner_token or ""

    def missing_config(self) -> List[str]:
        missing = []
        if not self.base_url:
            missing.append("SAP_GUI_RUNNER_URL")
        if not self.token:
            missing.append("SAP_GUI_RUNNER_TOKEN")
        return missing

    def read_orders(self) -> List[Dict[str, Any]]:
        raw = self._list("/api/production-orders")
        out = []
        for r in raw:
            out.append({
                "order_number": str(r.get("order_number") or ""), "material_number": str(r.get("material_number") or ""),
                "description": str(r.get("description") or ""), "planned_quantity": max(safe_float(r.get("planned_quantity")), 0.0),
                "actual_quantity": max(safe_float(r.get("actual_quantity")), 0.0),
                "start_date": _normalize_date(r.get("start_date")), "due_date": _normalize_date(r.get("due_date")),
                "raw_status": str(r.get("raw_status") or r.get("status") or ""), "production_line": str(r.get("production_line") or ""),
                "work_center": str(r.get("work_center") or ""), "plant": str(r.get("plant") or ""), "remarks": str(r.get("remarks") or ""),
                "material": r.get("material") if isinstance(r.get("material"), dict) else {"available": False},
                "source": "sap_live", "source_ref": "SAP_GUI_RUNNER",
            })
        return out

    def read_operations(self) -> List[Dict[str, Any]]:
        raw = self._list("/api/production-operations")
        out = []
        for r in raw:
            actual = max(safe_float(r.get("actual_qty")), 0.0)
            out.append({
                "order_number": str(r.get("order_number") or ""), "operation_number": str(r.get("operation_number") or ""),
                "sequence": int(safe_float(r.get("sequence")) or 0), "description": str(r.get("description") or ""),
                "work_center": str(r.get("work_center") or ""), "production_line": str(r.get("production_line") or ""),
                "planned_qty": max(safe_float(r.get("planned_qty")), 0.0), "actual_qty": actual,
                "status": str(r.get("status") or ("In Progress" if actual > 0 else "Pending")),
                "raw_status": str(r.get("raw_status") or ""), "start_date": _normalize_date(r.get("start_date")),
                "end_date": _normalize_date(r.get("end_date")), "source": "sap_live",
            })
        return out

    def read_materials(self) -> Dict[str, Any]:
        return {"available": False, "message": "Material availability is not read through the GUI runner. Configure SAP_MATERIALS_PATH with the OData or middleware adapter."}

    def read_order_raw(self, order_number: str) -> Dict[str, Any]:
        data = self._get(f"/api/production-orders/{quote(order_number, safe='')}")
        return data.get("order", data) if isinstance(data, dict) else {}

    def read_operation_raw(self, order_number: str, operation_number: str) -> Dict[str, Any]:
        data = self._get(f"/api/production-operations/{quote(order_number, safe='')}/{quote(operation_number, safe='')}")
        return data.get("operation", data) if isinstance(data, dict) else {}

    def _execute(self, action: str, order_number: str, changes: Dict[str, Any], operation_number: Optional[str] = None) -> httpx.Response:
        if self.missing_config():
            raise SAPNotConfigured(self.missing_config())
        body = {"action": action, "order_number": order_number, "changes": changes}
        if operation_number:
            body["operation_number"] = operation_number
        try:
            with self._client() as client:
                return client.post(self.base_url + "/api/execute", headers=self._headers(), json=body)
        except httpx.HTTPError as exc:
            raise SAPWriteError(f"Could not reach SAP GUI runner: {type(exc).__name__}") from exc

    def update_order(self, order_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        resp = self._execute("update_order", order_number, changes)
        if resp.status_code >= 400:
            raise SAPWriteError(f"SAP GUI runner rejected the update: HTTP {resp.status_code} {resp.text[:300]}")
        after = self.read_order_raw(order_number)
        mismatches = [f for f, v in changes.items() if not self._verify_value(f, v, after.get(f))]
        if mismatches:
            raise SAPWriteError("GUI runner reported success, but read-back verification failed for: " + ", ".join(mismatches))
        return {"status": "success", "mode": "live", "adapter": self.name, "order_number": order_number, "verified": True}

    def update_operation(self, order_number: str, operation_number: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        resp = self._execute("update_operation", order_number, changes, operation_number)
        if resp.status_code >= 400:
            raise SAPWriteError(f"SAP GUI runner rejected the operation update: HTTP {resp.status_code} {resp.text[:300]}")
        after = self.read_operation_raw(order_number, operation_number)
        mismatches = [f for f, v in changes.items() if not self._verify_value(f, v, after.get(f))]
        if mismatches:
            raise SAPWriteError("GUI runner reported success, but read-back verification failed for: " + ", ".join(mismatches))
        return {"status": "success", "mode": "live", "adapter": self.name, "order_number": order_number,
                "operation_number": operation_number, "verified": True}


SAP_SETTINGS_KEY = "sap_connection"


def _connection_overrides(db: Optional[Session]) -> Dict[str, Any]:
    if db is None:
        return {}
    row = db.get(AppSetting, SAP_SETTINGS_KEY)
    return dict(row.value_json) if row and isinstance(row.value_json, dict) else {}


def get_connection_settings(db: Optional[Session] = None) -> Dict[str, Any]:
    """Non-secret effective SAP connection settings: environment values plus admin UI overrides."""
    ov = _connection_overrides(db)

    def pick(key: str, env_value: Any) -> Any:
        value = ov.get(key)
        if isinstance(value, str):
            value = value.strip()
        return value if value not in (None, "") else env_value

    verify = ov.get("verify_ssl")
    return {
        "mode": str(pick("mode", settings.sap_mode) or "demo").lower(),
        "adapter": str(pick("adapter", settings.sap_adapter) or "odata").lower(),
        "odata_base_url": pick("odata_base_url", settings.sap_odata_base_url),
        "middleware_base_url": pick("middleware_base_url", settings.sap_ecc_middleware_url),
        "gui_runner_url": pick("gui_runner_url", settings.sap_gui_runner_url),
        "orders_path": pick("orders_path", settings.sap_orders_path),
        "operations_path": pick("operations_path", settings.sap_operations_path),
        "materials_path": pick("materials_path", settings.sap_materials_path),
        "client": pick("client", settings.sap_client),
        "verify_ssl": verify if isinstance(verify, bool) else settings.sap_verify_ssl,
    }


def get_adapter(db: Optional[Session] = None) -> BaseSAPAdapter:
    cfg = get_connection_settings(db)
    if (cfg.get("mode") or "demo").lower() != "live":
        return DemoSAPAdapter()
    adapter = (cfg.get("adapter") or "odata").lower()
    if adapter == "odata":
        return ODataSAPAdapter(cfg)
    if adapter in {"ecc_middleware", "ecc", "rfc"}:
        return MiddlewareSAPAdapter(cfg)
    if adapter in {"gui_runner", "gui"}:
        return GuiRunnerSAPAdapter(cfg)
    raise SAPNotConfigured([], f"Unknown SAP adapter '{adapter}'. Use odata, ecc_middleware or gui_runner.")


def compute_status(db: Optional[Session] = None, check: bool = False) -> Dict[str, Any]:
    cfg = get_connection_settings(db)
    try:
        adapter = get_adapter(db)
    except SAPNotConfigured as exc:
        return {"mode": cfg["mode"], "adapter": cfg["adapter"], "configured": False, "connected": False,
                "status": "not_configured", "missing_config": exc.missing, "message": str(exc)}
    status = adapter.check_connection() if check else adapter.status()
    status["missing_config"] = adapter.missing_config()
    return status


def get_sap_status(db: Session, check: bool = False) -> Dict[str, Any]:
    """Return SAP status. Credentials and tokens are never included."""
    computed = compute_status(db=db, check=check)
    row = db.get(SAPConnection, "sap-default")
    now = utcnow()
    if row is None:
        row = SAPConnection(id="sap-default", mode=computed["mode"], adapter=computed["adapter"],
                            status=computed["status"], is_configured=computed["configured"],
                            message=computed["message"], details_json={})
        db.add(row)
    changed_config = row.mode != computed["mode"] or row.adapter != computed["adapter"]
    row.mode = computed["mode"]
    row.adapter = computed["adapter"]
    row.status = computed["status"]
    row.is_configured = computed["configured"]
    row.message = computed["message"]
    row.details_json = {"missing_config": computed.get("missing_config", [])}
    if check or changed_config:
        row.last_checked_at = now
    db.commit()
    return {
        "mode": computed["mode"],
        "adapter": computed["adapter"],
        "configured": computed["configured"],
        "connected": computed.get("connected", False),
        "status": computed["status"],
        "message": computed["message"],
        "missing_config": computed.get("missing_config", []),
        "last_checked_at": row.last_checked_at.isoformat() + "Z" if row.last_checked_at else None,
        "last_sync_at": row.last_sync_at.isoformat() + "Z" if row.last_sync_at else None,
        "is_demo": computed["mode"] == "demo",
    }


def mark_synced(db: Session) -> None:
    row = db.get(SAPConnection, "sap-default")
    if row is None:
        row = SAPConnection(id="sap-default", mode=settings.sap_mode, adapter=settings.sap_adapter)
        db.add(row)
    row.last_sync_at = utcnow()
    db.commit()
