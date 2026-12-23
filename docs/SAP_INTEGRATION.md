# SAP Integration Guide

This document describes the SAP adapter contracts for **AI PRODUCTION PLANNER**. All adapters use the same rules:

- SAP credentials stay in the backend environment. They are never sent to the browser or the LLM.
- Reads never change SAP data.
- Every write starts as a proposal and runs only after a human approves it.
- Before execution the backend re-reads the source row. If it changed since the proposal was created, the proposal becomes `invalidated`.
- After a live write, the adapter reads the record back and compares the requested values. A mismatch is reported as an error, never as success.
- Unsupported or unmapped write fields stop the write before anything is sent to SAP.

---

## 1. Configuration

Set these in `backend/.env`:

```dotenv
SAP_MODE=demo            # demo | live
SAP_ADAPTER=odata        # odata | ecc_middleware | gui_runner
```

`SAP_MODE=demo` uses synthetic data and never contacts SAP. Demo writes update only the local `sap_demo` mirror and are labelled as demo in the UI and audit log.

`SAP_MODE=live` requires the adapter settings below. If they are missing, `/api/sap/status`, `/api/sap/test`, `/api/sap/sync` and the SAP Connection page show the exact variable names. No request is sent.

Runtime overrides (admin only, SAP Connection page or `PUT /api/sap/settings`):

- Non-secret fields can be stored in `app_settings` under `sap_connection`: `mode`, `adapter`, `odata_base_url`, `middleware_base_url`, `gui_runner_url`, `orders_path`, `operations_path`, `materials_path`, `client` and `verify_ssl`.
- Usernames, passwords and tokens are never stored in the database or returned to the browser. They stay in `backend/.env` only. The API returns only whether each secret is set.
- Empty URL or path fields fall back to the environment value. `GET /api/sap/settings` shows effective settings and status; `PUT /api/sap/settings` requires the admin role and writes an audit entry (`sap_settings_updated`).

Live write safeguards:

- Live SAP order `raw_status` changes (release, hold, cancel, close or delete) are blocked before any request is sent. Use the approved SAP GUI process instead.
- Every other live write still needs an approval tied to the current SAP record and is verified by read-back.
- `read_work_centers()` and `read_routings()` are available on all adapters. They derive work center and routing data from operation records (the routing source).

UI actions:

- `POST /api/sap/test` — runs the adapter connection check.
- `POST /api/sap/sync` — reads all orders and operations, upserts them into the planner database and marks the last sync time. On the first successful live sync, synthetic `sap_demo` rows and demo production records are removed so demo and real data never mix.

---

## 2. Adapter 1: SAP S/4HANA OData (`odata`)

Default service: `API_PRODUCTION_ORDER_2_SRV`, plus an optional stock API for materials.

### 2.1 Environment variables

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `SAP_ODATA_BASE_URL` | yes | — | Scheme, host and port, e.g. `https://sap.example.com:4433`. No trailing slash. |
| `SAP_CLIENT` | no | `100` | Sent as `sap-client` query parameter. |
| `SAP_USERNAME` | yes | — | Technical user. Do not use a personal dialog account. |
| `SAP_PASSWORD` | yes | — | Technical user password. |
| `SAP_VERIFY_SSL` | no | `true` | Verify TLS certificates. Keep true in production. |
| `SAP_ORDERS_PATH` | no | `/sap/opu/odata/sap/API_PRODUCTION_ORDER_2_SRV/A_ProductionOrder_2` | Order entity set. |
| `SAP_OPERATIONS_PATH` | no | `/sap/opu/odata/sap/API_PRODUCTION_ORDER_2_SRV/A_ProductionOrderOperation_2` | Operation entity set. |
| `SAP_MATERIALS_PATH` | no | empty | Optional stock entity set for material availability. Leave empty when not approved. |
| `SAP_FIELD_MAP` | no | empty | JSON object overriding read field names (see 2.2). |
| `SAP_ORDER_WRITE_MAP` | no | defaults (see 2.4) | JSON object overriding order write fields. |
| `SAP_OP_WRITE_MAP` | no | defaults (see 2.4) | JSON object overriding operation write fields. |

Example:

```dotenv
SAP_MODE=live
SAP_ADAPTER=odata
SAP_ODATA_BASE_URL=https://sap.example.com:4433
SAP_CLIENT=100
SAP_USERNAME=PLANNER_API
SAP_PASSWORD=change-me
SAP_VERIFY_SSL=true
```

### 2.2 Read field mapping

Default order fields. The adapter uses the first non-empty field in each list. The defaults match `API_PRODUCTION_ORDER_2_SRV` field names.

| Planner field | OData fields (in order) |
|---|---|
| `order_number` | `ManufacturingOrder`, `ProductionOrder` |
| `material_number` | `Material` |
| `description` | `OrderLongText`, `ProductionOrderDescription`, `MfgOrderDesc` |
| `planned_quantity` | `TotalQuantity` |
| `actual_quantity` | `MfgOrderConfirmedYieldQty`, `ConfirmedYieldQuantity` |
| `start_date` | `MfgOrderPlannedStartDate`, `ProductionOrderStartDate` |
| `due_date` | `MfgOrderPlannedEndDate`, `ProductionOrderEndDate` |
| `production_line` | `ProductionLine`, then `ProductionPlant` as fallback |
| `work_center` | `WorkCenter`, then `ProductionPlant` as fallback |
| `plant` | `ProductionPlant`, `Plant` |
| `remarks` | `OrderLongText` |
| `raw_status` | derived from `OrderIsTechnicallyCompleted` (TECO), `OrderIsClosed` (CLSD), `OrderIsDelivered` (DLV), `OrderIsLocked` (LOCKED), `OrderIsMarkedForDeletion` (DLFL), `OrderIsReleased` or `OrderIsPartiallyReleased` (REL), `OrderIsCreated` (CRTD), then `ProductionOrderStatus` / `OrderStatus` / `status` |

Default operation fields:

| Planner field | OData fields (in order) |
|---|---|
| `order_number` | `ManufacturingOrder`, `ProductionOrder` |
| `operation_number` | `ManufacturingOrderOperation`, `Operation` |
| `description` | `MfgOrderOperationText`, `OperationDescription` |
| `work_center` | `WorkCenter` |
| `planned_qty` | `OpPlannedTotalQuantity`, `OpPlannedQuantity` |
| `actual_qty` | `OpTotalConfirmedYieldQty`, `OpConfirmedYieldQuantity` |
| `start_date` | `OpActualExecutionStartDate`, `OpErlstSchedldExecStrtDte`, `OpLtstSchedldExecStrtDte` |
| `end_date` | `OpActualExecutionEndDate`, `OpErlstSchedldExecEndDte`, `OpLtstSchedldExecEndDte` |
| operation status | derived: `OperationIsLocked` -> On Hold; `OperationIsConfirmed`, `OperationIsTechlyCompleted` or `OperationIsClosed` -> Completed; `OperationIsPartiallyConfirmed` -> In Progress; actual > 0 -> In Progress; else Pending |

Read requests use `$top=500` and follow `__next` / `@odata.nextLink` for up to 20 pages. HTTP 4xx/5xx responses surface as errors with the SAP error text (max 500 characters).

Override field names with JSON if your service differs, for example:

```dotenv
SAP_FIELD_MAP={"description":"OrderLongText","actual_quantity":"YieldQuantity"}
```

Fields not listed keep their default. An invalid JSON value fails the sync with an error.

### 2.3 Permissions to request

Ask the SAP security team for:

1. A technical user with read authorization for `API_PRODUCTION_ORDER_2_SRV`:
   - `A_ProductionOrder_2` (read)
   - `A_ProductionOrderOperation_2` (read)
2. Optional: read on the stock API entity set. The stock JSON should contain `Material` and one of `AvailableStock`, `available_qty` or `MatlWrhsStkQtyInMatlBaseUnit`.
3. Write authorization only on fields you approve for planner changes. Defaults:
   - Order: `OrderLongText` (remarks), `MfgOrderPlannedStartDate` (start date), `MfgOrderPlannedEndDate` (due date), `TotalQuantity` (planned quantity).
   - Operation: `MfgOrderOperationText` (description), `WorkCenter`.

The default write map does **not** include `actual_quantity` or operation status. `API_PRODUCTION_ORDER_2_SRV` usually does not allow direct updates to confirmed yield or operation status. Use an approved confirmation/middleware API, the ECC middleware adapter, the GUI runner, or set `SAP_ORDER_WRITE_MAP` / `SAP_OP_WRITE_MAP` only after your SAP team confirms the fields are writable.

### 2.4 Write behavior

Order update:

1. Build the body from `SAP_ORDER_WRITE_MAP` or defaults. If any proposed field has no mapping, stop with an error before any HTTP call.
2. Send `PATCH {base}{SAP_ORDERS_PATH}('{order_number}')` with:
   - `X-CSRF-Token` from a `GET` with `x-csrf-token: Fetch`
   - `X-Requested-With: XMLHttpRequest`
   - `If-Match: *`
   - Dates as `YYYY-MM-DDT00:00:00`, quantities as strings.
3. On HTTP >= 400, return the SAP error. Nothing is marked as executed.
4. Read back the order entity and compare every proposed field (quantities tolerance 0.001, dates as dates, text trimmed).
5. Any mismatch is an execution error. Only a full match returns success.

Operation update:

1. Map fields with `SAP_OP_WRITE_MAP` (defaults: `description` -> `MfgOrderOperationText`, `work_center` -> `WorkCenter`). Unmapped fields stop before any call.
2. Find the operation with `$filter` on order and operation number.
3. Use `OrderInternalBillOfOperations` and `OrderIntBillOfOperationsItem` as key fields. If absent, stop with an error.
4. Send `PATCH` with the same CSRF handling. `If-Match` uses the operation `LastChangeDateTime` when present.
5. Read back the operation and compare the proposed fields.

### 2.5 Material availability

- If `SAP_MATERIALS_PATH` is empty, material availability is reported as unavailable with a clear message.
- If set, the adapter reads up to 500 records and indexes them by `Material`. The agent and order modal match stock to an order by material number (or order number for adapters that use order keys).
- Data is marked live and confirmed only when it comes from this endpoint.

---

## 3. Adapter 2: SAP ECC middleware (`ecc_middleware`)

Use this when ECC access is provided through a company-approved REST middleware or gateway in front of RFC/BAPI calls.

### 3.1 Environment variables

| Variable | Required | Meaning |
|---|---|---|
| `SAP_ECC_MIDDLEWARE_URL` | yes | Base URL of the approved middleware. |
| `SAP_ECC_MIDDLEWARE_TOKEN` | yes | Bearer token. |

The adapter sends `Authorization: Bearer <token>` and `Accept: application/json`.

### 3.2 Endpoint contract

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Connection check. HTTP < 400 means connected. |
| `GET` | `/production-orders` | Order list. Return a JSON list or an object with `items`, `results`, `orders`, `operations` or `data`. |
| `GET` | `/production-operations` | Operation list. Same envelope options. |
| `GET` | `/materials` | Material availability. Return `{"materials": {...}}` or a plain map. |
| `GET` | `/production-orders/{order}` | Read one order for approval binding and read-back. Return the order or `{"order": {...}}`. |
| `GET` | `/production-operations/{order}/{operation}` | Read one operation. Return the object or `{"operation": {...}}`. |
| `PATCH` | `/production-orders/{order}` | Body: `{"changes": {field: value}}`. |
| `PATCH` | `/production-operations/{order}/{operation}` | Body: `{"changes": {field: value}}`. |

### 3.3 Order fields

Use normalized field names. Aliases in brackets are accepted.

| Field | Type | Notes |
|---|---|---|
| `order_number` (`order`) | string | Required. |
| `material_number` (`material`) | string | |
| `description` | string | |
| `planned_quantity` | number | Negative values become 0. |
| `actual_quantity` | number | Negative values become 0. |
| `start_date`, `due_date` | date or date string | |
| `raw_status` (`status`) | string | Mapped to planner status when recognized. |
| `production_line`, `work_center`, `plant`, `remarks` | string | |
| `material` | object | Optional, e.g. `{"required_qty":120,"available_qty":90,"shortage_qty":30,"status":"Shortage"}`. |

### 3.4 Operation fields

`order_number` (`order`), `operation_number` (`operation`), `sequence`, `description`, `work_center`, `production_line`, `planned_qty`, `actual_qty`, `status`, `raw_status`, `start_date`, `end_date`.

If `status` is missing, the adapter sets `In Progress` when `actual_qty > 0`, else `Pending`.

### 3.5 Write and verification

- `PATCH /production-orders/{order}` with `{"changes": {...}}`.
- `PATCH /production-operations/{order}/{operation}` with `{"changes": {...}}`.
- The middleware must return HTTP < 400. The adapter then calls the matching `GET` and compares each changed field (quantities tolerance 0.001, dates as dates, text case-insensitive).
- A mismatch is an execution error. Check middleware logs and the audit entry.

### 3.6 Material response

`/materials` should return a map keyed by material number or order number:

```json
{
  "materials": {
    "FG-PUMP-210": {"available_qty": 90, "unit": "EA", "plant": "1000", "source": "ECC middleware", "confirmed": true}
  }
}
```

---

## 4. Adapter 3: Authorized Windows GUI runner (`gui_runner`)

Use only where the company permits an authorized Windows local runner for SAP GUI automation. It runs on the company network and is called over HTTP(S) with a bearer token.

### 4.1 Environment variables

| Variable | Required | Meaning |
|---|---|---|
| `SAP_GUI_RUNNER_URL` | yes | Base URL of the runner. |
| `SAP_GUI_RUNNER_TOKEN` | yes | Bearer token. |

### 4.2 Endpoint contract

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Connection check. |
| `GET` | `/api/production-orders` | Order list. |
| `GET` | `/api/production-operations` | Operation list. |
| `GET` | `/api/production-orders/{order}` | Read one order. Return the object or `{"order": {...}}`. |
| `GET` | `/api/production-operations/{order}/{operation}` | Read one operation. Return the object or `{"operation": {...}}`. |
| `POST` | `/api/execute` | Run an approved change (below). |

`POST /api/execute` body:

```json
{
  "action": "update_order",
  "order_number": "10000401",
  "changes": {"actual_quantity": 150}
}
```

For operations, `action` is `update_operation` and the body also has `operation_number`.

The runner must return HTTP < 400 only after the SAP GUI action succeeds. The adapter then reads the record back and verifies each changed field. A mismatch is an execution error.

Materials: the GUI runner does not read stock. Material availability returns "not available" with a hint to configure `SAP_MATERIALS_PATH` or the middleware.

Read fields use the same normalized names as the middleware adapter (sections 3.3 and 3.4).

---

## 5. Approval binding and status codes

Proposal execution checks, in order:

1. Proposal is `pending` or `edited`. A rejected, executed or invalidated proposal cannot run.
2. The source still exists and matches the stored fingerprint. If the order, operation or Excel workbook changed, the proposal becomes `invalidated` and the user must create a new proposal.
3. Requested changes pass validation (field names, types, ranges, no unchanged values).
4. The adapter or Excel engine applies the change.
5. Result is stored: `executed` on success, `failed` with the error message on failure.
6. Audit records are written for approve, reject, edit and execute, including the mode (`sap_demo` or `sap_live`) and verification result.

Demo SAP proposals run only against local `sap_demo` rows. Audit details include `"demo": true` so demo actions are never confused with real SAP changes.

---

## 6. Mocked verification in the test suite

`backend/tests/test_sap_adapters.py` uses `httpx.MockTransport` to verify:

- Demo mode never contacts the network, and demo writes raise an explicit error instead of faking success.
- Missing OData, middleware and GUI runner variables return the exact missing names.
- OData CSRF fetch, PATCH body, read-back verification and error paths (HTTP error, verification mismatch).
- Unsupported write fields stop before any HTTP call.
- Middleware and GUI runner read/write contracts, including verification failures.
- The app reports missing live configuration when live mode is selected without credentials.

Run:

```bash
cd backend
.venv/bin/python -m pytest -q tests/test_sap_adapters.py
```
