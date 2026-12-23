# AI PRODUCTION PLANNER – Intelligent Manufacturing Operations Assistant

One AI agent for daily production planning. It reads SAP production orders, reads and updates Excel trackers, calculates planned vs actual production, prepares daily reports and proposes production plans. Every change to SAP or company Excel data needs explicit human approval.

- **Frontend:** React 19, Vite, Tailwind CSS 4, Recharts
- **Backend:** Python, FastAPI, SQLAlchemy, Pandas, OpenPyXL, ReportLab
- **Database:** PostgreSQL when `DATABASE_URL` is set, otherwise SQLite
- **AI:** one orchestrator with internal tools; built-in deterministic engine by default, optional OpenAI or Anthropic tool calling
- **SAP:** modular adapters for S/4HANA OData, ECC middleware and an authorized Windows GUI runner
- **Files:** XLSX, XLS, CSV input; XLSX and PDF output

---

## 1. Quick start

Requirements: Python 3.9+ and Node.js 20+.

### Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: defaults work for local demo
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On first start the backend creates the database tables, demo users, planning rules and 18 synthetic demo orders with 72 operations. Uploaded files, workbooks, reports and the SQLite database are stored in `backend/data/`.

### Frontend

```bash
cd frontend
npm install
npm run build
```

The FastAPI backend serves `frontend/dist` at **http://127.0.0.1:8000** (with SPA fallback).

For UI development with hot reload:

```bash
# terminal 1
cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
# terminal 2
cd frontend && npm run dev
```

Vite runs at `http://127.0.0.1:5173` and proxies `/api` to the backend.

### Demo login

Available only when `APP_ENV` is not `production`. Demo users and demo data are never seeded in production.

| Role | Email | Password |
|---|---|---|
| Admin | `admin@demo.local` | `Demo@1234` |
| Planner | `planner@demo.local` | `Planner@1234` |

Admins can change planning rules in Settings. All signed-in users can chat, read data, propose changes, approve or reject proposals and download reports.

---

## 2. Demo mode vs live mode

| Area | Demo (default) | Live |
|---|---|---|
| SAP data | Synthetic orders, operations and material stock tagged `sap_demo`, labelled in the UI and reports | Read from the configured adapter, tagged `sap_live` |
| SAP writes | Applied only to the local `sap_demo` mirror after approval; clearly labelled as demo in audit | Sent to SAP after approval and verified by read-back |
| Excel | Works on uploaded or generated workbooks; old versions are kept | Same |
| AI | Built-in command router, no key needed | OpenAI or Anthropic tool calling when a key is set |

If a live adapter is selected but settings are missing, the app shows the exact missing variable names and does not pretend to be connected. The dashboard shows the mode badge at all times.

> Current local build: **SAP Demo Mode** and **built-in AI engine**. No live SAP credentials or LLM key are configured. Demo data changed after live checks (order 10000409 actual 30, `Daily_Tracker.xlsx` v2, two saved daily reports, one rejected test proposal).

---

## 3. Pages and features

| Page | What works |
|---|---|
| **Dashboard** | KPIs from database rows: total, completed, pending, in-progress and delayed orders; planned, actual and pending quantity; achievement %; priority orders; pending approvals; SAP status; last sync. Five charts: planned vs actual, daily trend, status distribution, operation performance, pending by order. |
| **AI Production Chat** | One agent with starter commands, quick commands, file upload (`.xlsx/.xls/.csv`), browser voice input, conversation history, tables, KPI cards, approval cards, download links and task traces. |
| **SAP Orders** | Search, status/line/priority filters, sorting, detail modal with operations and material availability, "Ask the agent about this order", sync and test-connection buttons. |
| **Operation Tracking** | Operation KPI strip, filter by status/work center/order, search, sort, and a bottleneck view (overdue, at-risk, unassigned, unstarted). |
| **Excel Workspace** | Upload `.xlsx/.xls/.csv`, generate a new tracking workbook, column mapping, preview grid, row editor, add/delete/sort rows, bulk update and date fill (approval required), revenue calculation, conditional formatting (overdue/achievement/pending), analysis, version history, download any version. |
| **Production Planning** | Today's plan, overdue list, at-risk list, remaining quantity, bottleneck analysis, yesterday vs today comparison, urgency ranking, capacity view, revised priority list, shift-wise daily targets, work center loading, next-day plan and data quality checks. |
| **Analytics** | KPI cards and charts for planned vs actual, daily trends, status mix, operation-wise performance, pending analysis and material exceptions. |
| **Daily Reports** | Generate daily, weekly or monthly reports. Includes planned vs actual, team-wise summary, pending, completed and delayed orders, next-day plan, confirmed material issues, operation-wise pending, priority actions and remarks. Download Excel/PDF, copy team update, print. |
| **Approval Center** | Pending, executed, rejected and invalidated proposals. Shows before/after values, target records, approver and timestamps. Approve, reject and edit proposal. |
| **Audit History** | Every login, sync, chat action, proposal, approval, rejection, execution and failure with user, entity, details and timestamp. |
| **SAP Connection** | Adapter status, connection test, non-secret runtime settings (mode, adapter, URL, paths, client, TLS verify) and secret-set indicators. Live status changes are blocked. Credentials stay in backend/.env. |
| **Settings & Integrations** | SAP adapter status and live steps, AI provider status, planning-rule form (thresholds, lines, daily capacity, shift shares), security posture and demo accounts. |

---

## 4. Example chat commands

SAP:
- `Fetch today's production orders from SAP.`
- `Get the details of order 10000401.`
- `Show all pending production orders.`
- `Find completed production orders.`
- `Retrieve operation-wise status.`
- `Find the last operation completed for each order.`
- `Identify the next pending operation for order 10000401.`
- `Compare planned and actual quantities.`
- `Update actual quantity of order 10000409 to 30.` (creates a proposal)
- `Update operation status of order 10000401 operation 0030 to Completed.` (creates a proposal)
- `Retrieve material availability information.`

Excel:
- `Create a new production tracking workbook.`
- `Update actual quantity of order 10000401 to 150 in my tracker.` (creates a proposal)
- `Add a new record to my tracker: order 40009999, material FG-TEST-1, planned 50, actual 0, due 2026-12-30, line B`
- `Sort orders by delivery date in my tracker.`
- `Filter pending orders in my workbook.`
- `Find duplicate order IDs in my tracker.`
- `Calculate pending quantities and production achievement in my tracker.`
- `Highlight overdue orders in my tracker.`
- `Create a pivot-table-style summary.`

Planning:
- `Show today's production plan.`
- `Identify overdue production orders.`
- `Identify orders at risk of missing delivery dates.`
- `Calculate remaining production quantity.`
- `Analyze operation-wise bottlenecks.`
- `Compare yesterday's and today's production.`
- `Prioritize orders by delivery date and urgency.`
- `Analyze production capacity.`
- `Suggest a revised production priority list.`
- `Identify missing or inconsistent data.`

Reporting:
- `Generate daily production reports.`
- `Generate weekly production summaries.`
- `Generate monthly production summaries.`
- `Create a management-ready production report.`
- `Prepare team status updates.`
- `Generate Excel and PDF reports for today's report.`

The built-in router is rule-based so it works without an API key. With an LLM key set, the same internal tools are exposed to one model through the orchestrator.

---

## 5. Human approval workflow

1. The user asks the agent to change SAP or Excel data.
2. The agent prepares a proposal with target records and before/after values. No data changes yet.
3. The proposal stores a SHA-256 fingerprint of the source records and files. For live SAP it also stores a hash of the current SAP record read from the adapter. For Excel it includes a SHA-256 hash of the stored workbook file.
4. The user approves, rejects or edits the proposal in the chat card or Approval Center. Only the requester or an admin can edit a proposal.
5. On approve or edit, the backend re-reads the source and re-computes the fingerprint. If source data changed (including the SAP record or the workbook file), the proposal becomes `invalidated` and a new proposal is required. Approval uses an atomic status claim so one proposal cannot execute twice.
6. On execution the backend applies the change:
   - **Demo SAP:** updates the local `sap_demo` mirror and marks the result as demo.
   - **Live SAP:** calls the configured adapter and verifies the result by read-back.
   - **Excel:** writes a new immutable workbook version. The original file and older versions stay available.
7. The result, errors and verification status go to the audit log.

Only the proposer or an admin can edit a proposal. The app has `admin` and `planner` roles; both can approve proposals.

---

## 6. Planning engine

Formulas:

- `Pending Quantity = Planned Quantity - Actual Quantity`
- `Achievement % = (Actual Quantity / Planned Quantity) × 100`
- `Production Variance = Actual Quantity - Planned Quantity`
- `Delay Days = today - Due Date` when an order is incomplete and past due

Safeguards: zero planned quantity, missing dates, negative values, duplicate order numbers, missing operation statuses and inconsistent records. Data-quality findings are listed on the Planning page.

Order status comes from the SAP raw status when it is a known status; otherwise it is derived:

- **Completed:** actual >= planned and planned > 0
- **Not Started:** actual <= 0
- **In Progress:** 0 < actual < planned
- **On Hold:** SAP raw status is hold or locked
- **Delayed:** incomplete and past due date

Configurable rules (Settings page, admin only): completed tolerance, at-risk window, delayed handling, default order status, line names and daily capacity (default 80/day per line), achievement bands, and material shortage exceptions.

Bottlenecks are split into **confirmed** (from data: overdue orders, orders at risk, delayed operations in key work centers, unassigned work, unstarted operations due today) and **possible causes**. The app does not invent delay reasons.

---

## 7. Excel engine

- Reads `.xlsx`, `.xls` and `.csv` with OpenPyXL, xlrd and Pandas.
- Detects header rows and common column names (Order Number, Material Number, Description, Planned Quantity, Actual Quantity, Pending Quantity, Start Date, Due Date, Operation Number, Status, Production Line, Work Center, Remarks, and short forms such as Order, Material, Plan Qty, Actual Qty, Due).
- Stores a column mapping per file. Users can edit the mapping on the Excel page.
- Row edits, added rows, deleted rows, sorts and formats run only through an approved proposal. Each execution writes a new version file. Old versions are never changed.
- Generated tracking workbooks include `Overview` (formulas), `Production Orders` and `Mapping`.
- Conditional formats are normal Excel rules (overdue due dates, low achievement, pending work) plus cell styles.
- Formulas are written as real Excel formulas. The preview grid shows stored values. OpenPyXL does not recalculate; Excel recalculates when the file opens.

---

## 8. Database models

Defined in `backend/app/models.py`:

- `User`
- `ProductionOrder`
- `ProductionOperation`
- `ProductionRecord`
- `UploadedFile` (Excel file metadata and current version)
- `ExcelFileVersion` (immutable version file and change summary)
- `ExcelColumnMapping`
- `TaskHistory` (chat conversation and messages)
- `ApprovalRequest`
- `ApprovalChange`
- `SAPConnection`
- `AuditLog`
- `DailyReport`
- `AppSetting`

All records use UUID string identifiers and UTC timestamps. Orders, operations, proposals, audit rows and reports keep the source label (`sap_demo`, `sap_live`, `excel_upload`, etc.).

---

## 9. API overview

All routes are under `/api` and need a bearer token except `/api/health` and `/api/auth/login`. Interactive docs: **http://127.0.0.1:8000/docs**.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `GET /auth/me` |
| Dashboard | `GET /dashboard`, `GET /orders`, `GET /orders/{order_number}`, `GET /operations` |
| SAP | `GET /sap/status`, `POST /sap/test`, `POST /sap/sync`, `GET/PUT /sap/settings` |
| Excel | `GET/POST /excel/files`, `POST /excel/upload`, `GET /excel/files/{id}`, `PUT /excel/files/{id}/mapping`, `GET /excel/files/{id}/analysis`, `GET /excel/files/{id}/download?version=N`, `POST /excel/files/{id}/propose/update|add-row|delete-row|sort|format|bulk-update|fill-dates`, `POST /excel/workbooks` |
| Planning | `GET /planning/overview`, `GET /analytics` |
| Reports | `POST /reports/generate`, `GET /reports`, `GET /reports/{id}`, `GET /reports/{id}/download?format=xlsx|pdf` |
| Approvals | `GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/approve`, `POST /approvals/{id}/reject`, `PUT /approvals/{id}` |
| Audit & settings | `GET /audit`, `GET /settings`, `PUT /settings/planning-rules` |
| Chat | `POST /chat`, `GET /chat/conversations`, `GET /chat/conversations/{id}` |

---

## 10. Security notes

- Passwords are stored as PBKDF2-HMAC-SHA256 salted hashes.
- Sessions use signed JWT bearer tokens (`SECRET_KEY`, expiry from `ACCESS_TOKEN_EXPIRE_MINUTES`). In production the app refuses to start with the default or a short `SECRET_KEY`.
- Uploaded workbooks are checked for zip bombs before OpenPyXL opens them. Macro-enabled `.xlsm` files are rejected. Text that starts with `=` is stored as plain text, not as an Excel formula, in uploaded files, edits and generated reports.
- Secrets live only in `backend/.env` or the process environment. They are never sent to the browser or the LLM. The settings API shows only "set / not set".
- The AI cannot run free-form SQL. It can call only the fixed internal tool functions.
- Uploads are limited to `.xlsx`, `.xls` and `.csv`, are size-checked and are stored under `backend/data/uploads` with generated names.
- Source files are never deleted or overwritten. Excel edits create new versions.
- Every proposal execution re-checks the source fingerprint before writing.
- Demo accounts and synthetic data exist only when `APP_ENV` is not `production`.
- Bind the server to `127.0.0.1` behind a TLS reverse proxy. Do not expose the app directly to the public internet.

---

## 11. Tests

```bash
cd backend
.venv/bin/python -m pytest -q
```

Current result: **63 passed**.

Test files cover:

- `test_planning_engine.py`: planning formulas, status classification, edge cases (zero planned, missing dates, negative values, duplicates).
- `test_api_core.py`: password hashing, JWT, roles, dashboard, SAP status and missing live config, sync, approval binding and invalidation, reject, audit, reports, settings, chat commands, Excel round trip.
- `test_excel_engine.py`: header detection, column mapping, generated workbook, row edit/add/delete/sort/format, versions, download, safety checks, formula-injection protection, zip-bomb rejection and style-preserving sort.
- `test_sap_adapters.py`: demo adapter, OData auth/read/normalize/write/verify with mocked HTTP, missing config errors, invalid field-map JSON, middleware and GUI runner contracts, no fake success.
- `test_api_workflows.py`: flows through the API: chat proposals, edits, Excel approval and versioning, report generation and download, demo write isolation, edit permissions, single execution, workbook tamper invalidation and live SAP source-change invalidation.
- `test_new_features.py`: shift targets, work center loading, next-day plan, Excel revenue and bulk/date-fill approvals, new report sections (JSON/Excel/PDF), runtime SAP connection settings, raw-status write guard and adapter work center/routing reads.
- `test_router_behaviors.py`: chat router commands for daily targets, tomorrow's plan, routing, work center loading, today's orders, tracker bulk update, date fill and revenue.

Live browser checks (Chromium via the preview panel, 1440×950 and a narrow viewport) passed against `http://127.0.0.1:5173` on 23 Dec 2026: all 12 routes rendered without console errors; login, an order detail modal, a chat target command, SAP Connection test, report generation and Excel download, and an Excel sort proposal that was rejected in the Approval Center all worked. Live SAP with real credentials, a real LLM key, other browsers and physical devices were not tested.

---

## 12. Missing external configuration

No live credentials are included in this workspace.

| Service | Missing in this build | What to set |
|---|---|---|
| SAP live (S/4HANA OData) | Base URL, user, password | `SAP_MODE=live`, `SAP_ADAPTER=odata`, `SAP_ODATA_BASE_URL`, `SAP_CLIENT`, `SAP_USERNAME`, `SAP_PASSWORD` |
| SAP live (ECC middleware) | Endpoint URL, bearer token | `SAP_MODE=live`, `SAP_ADAPTER=ecc_middleware`, `SAP_ECC_MIDDLEWARE_URL`, `SAP_ECC_MIDDLEWARE_TOKEN` |
| SAP live (GUI runner) | Runner URL, token | `SAP_MODE=live`, `SAP_ADAPTER=gui_runner`, `SAP_GUI_RUNNER_URL`, `SAP_GUI_RUNNER_TOKEN` |
| Material stock | Optional endpoint | `SAP_MATERIALS_PATH` (OData) or `/materials` on the middleware |
| LLM | API key | `AI_PROVIDER=openai` + `OPENAI_API_KEY`, or `AI_PROVIDER=anthropic` + `ANTHROPIC_API_KEY` |
| PostgreSQL | Database server (optional) | `DATABASE_URL=postgresql+psycopg2://user:pass@host:5432/dbname` |

Without these values the app runs in demo mode and labels data as synthetic. Selecting live mode without the variables shows the exact missing names in the UI.

---

## 13. Exact steps to connect live SAP

Full contract details for all three adapters: **[docs/SAP_INTEGRATION.md](docs/SAP_INTEGRATION.md)**.

Short version for SAP S/4HANA OData:

1. Ask the SAP security team for a technical user with read access to `API_PRODUCTION_ORDER_2_SRV` (`A_ProductionOrder_2`, `A_ProductionOrderOperation_2`) and write access only to the fields you will allow from the tool (defaults: order long text, planned start/end dates, total quantity; operation text and work center).
2. In `backend/.env` set:
   ```dotenv
   SAP_MODE=live
   SAP_ADAPTER=odata
   SAP_ODATA_BASE_URL=https://your-sap-host:443
   SAP_CLIENT=100
   SAP_USERNAME=YOUR_TECH_USER
   SAP_PASSWORD=YOUR_PASSWORD
   SAP_VERIFY_SSL=true
   ```
3. Confirm the OData paths if your service differs: `SAP_ORDERS_PATH`, `SAP_OPERATIONS_PATH`, and optionally `SAP_MATERIALS_PATH`.
4. Confirm which fields are writable. Override with `SAP_ORDER_WRITE_MAP` / `SAP_OP_WRITE_MAP`. Unsupported fields return a clear error and nothing is sent to SAP.
5. Restart the backend. In Settings, click **Test connection**, then **Sync SAP orders**.
6. The first successful sync removes demo rows and loads live rows. Check the dashboard and SAP Orders page.
7. Ask the agent for a small update. Check the approval card before/after values, approve it, then confirm the audit entry and the read-back result.

For SAP ECC without OData: use `SAP_ADAPTER=ecc_middleware` with your approved RFC/BAPI middleware, or `SAP_ADAPTER=gui_runner` with the authorized Windows runner. Both use the same approval and read-back rules.

For AI: set `AI_PROVIDER=openai` (or `anthropic`), add the API key and optional model name, then restart. If the provider fails, the built-in router handles the command and the UI shows a warning.

---

## 14. Production deployment checklist

Render Blueprint files are included: `render.yaml`, `Dockerfile`, `.dockerignore`. See **[docs/RENDER_DEPLOY.md](docs/RENDER_DEPLOY.md)** for one-service Render deployment steps, required secrets and free-plan limits (ephemeral disk; use a paid instance plus disk for persistent files).

1. Build the frontend: `cd frontend && npm ci && npm run build`.
2. Set backend environment:
   ```dotenv
   APP_ENV=production
   SECRET_KEY=<long random string, at least 32 characters>
   ADMIN_EMAIL=you@company.com
   ADMIN_PASSWORD=<strong password, at least 8 characters>
   DATABASE_URL=postgresql+psycopg2://planner:...@db-host:5432/ai_production_planner
   DATA_DIR=/var/lib/ai-production-planner
   SAP_MODE=live
   SAP_ADAPTER=odata
   ```
   In production the app creates only the admin account from `ADMIN_EMAIL` / `ADMIN_PASSWORD`. Demo users and synthetic demo data are not created. Remove `ADMIN_PASSWORD` from the environment after the first start.
3. Run the backend with a process manager, for example:
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
   ```
   SQLite is single-host only. With PostgreSQL, multiple workers are safe for reads; approvals re-check state before writing.
4. Put Nginx or another TLS reverse proxy in front of `127.0.0.1:8000` with company SSO/VPN access. The app must not be open to the public internet.
5. Back up `DATA_DIR` (uploads, workbook versions, reports) and the database on a schedule.
6. Keep `backend/.env` readable only by the service account. Never commit it.

---

## 15. Known limits

- Live SAP and LLM integration were tested with mocked HTTP and unit tests only. No real SAP system or LLM key was available in this environment. Live SAP source-change invalidation is covered with a fake adapter, not a real SAP system.
- The default OData write map does not write `actual_quantity` or operation status because `API_PRODUCTION_ORDER_2_SRV` normally does not allow direct yield or status changes. Use an approved confirmation API, middleware, GUI runner or a confirmed write map.
- Material availability is read on demand (when asked in chat or opened in the order modal), not stored during sync. OData stock depends on `SAP_MATERIALS_PATH`.
- The built-in command router understands the documented command patterns and common variations. Open-ended phrasing needs an LLM provider.
- OpenPyXL does not recalculate formulas. Excel recalculates when the downloaded file opens.
- Capacity uses configured line capacity (default 80 units/day per line). The Settings page lets you change it. Routing-based capacity is not part of this MVP.
