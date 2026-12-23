import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def uid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(50), default="planner")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProductionOrder(Base):
    __tablename__ = "production_orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    order_number: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    material_number: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(String(255), default="")
    planned_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    actual_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    pending_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    achievement_pct: Mapped[float] = mapped_column(Float, default=0.0)
    variance: Mapped[float] = mapped_column(Float, default=0.0)
    start_date: Mapped[date] = mapped_column(Date, nullable=True)
    due_date: Mapped[date] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="Not Started", index=True)
    raw_status: Mapped[str] = mapped_column(String(80), default="")
    delayed_days: Mapped[int] = mapped_column(Integer, default=0)
    at_risk: Mapped[bool] = mapped_column(Boolean, default=False)
    priority_score: Mapped[float] = mapped_column(Float, default=0.0)
    production_line: Mapped[str] = mapped_column(String(100), default="")
    work_center: Mapped[str] = mapped_column(String(100), default="")
    plant: Mapped[str] = mapped_column(String(40), default="1000")
    remarks: Mapped[str] = mapped_column(Text, default="")
    material_json: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(40), default="sap_demo", index=True)
    source_ref: Mapped[str] = mapped_column(String(120), default="")
    data_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(255), default="system")

    operations: Mapped[list["ProductionOperation"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="ProductionOperation.sequence"
    )


class ProductionOperation(Base):
    __tablename__ = "production_operations"
    __table_args__ = (UniqueConstraint("order_number", "operation_number", name="uq_order_operation"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    order_id: Mapped[str] = mapped_column(String(36), ForeignKey("production_orders.id", ondelete="CASCADE"), index=True)
    order_number: Mapped[str] = mapped_column(String(64), index=True)
    operation_number: Mapped[str] = mapped_column(String(20), default="0010")
    sequence: Mapped[int] = mapped_column(Integer, default=1)
    description: Mapped[str] = mapped_column(String(255), default="")
    work_center: Mapped[str] = mapped_column(String(100), default="")
    production_line: Mapped[str] = mapped_column(String(100), default="")
    planned_qty: Mapped[float] = mapped_column(Float, default=0.0)
    actual_qty: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(40), default="Pending", index=True)
    raw_status: Mapped[str] = mapped_column(String(80), default="")
    start_date: Mapped[date] = mapped_column(Date, nullable=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(String(40), default="sap_demo")
    data_version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    order: Mapped[ProductionOrder] = relationship(back_populates="operations")


class ProductionRecord(Base):
    __tablename__ = "production_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    order_number: Mapped[str] = mapped_column(String(64), index=True, default="")
    record_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    quantity: Mapped[float] = mapped_column(Float, default=0.0)
    planned_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    production_line: Mapped[str] = mapped_column(String(100), default="")
    source: Mapped[str] = mapped_column(String(40), default="sap_demo")
    remarks: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UploadedFile(Base):
    __tablename__ = "uploaded_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), default="xlsx")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sheet_names: Mapped[list] = mapped_column(JSON, default=list)
    active_sheet: Mapped[str] = mapped_column(String(255), default="")
    columns_json: Mapped[list] = mapped_column(JSON, default=list)
    mapping_json: Mapped[dict] = mapped_column(JSON, default=dict)
    header_row: Mapped[int] = mapped_column(Integer, default=1)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="uploaded")
    uploaded_by: Mapped[str] = mapped_column(String(255), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    versions: Mapped[list["ExcelVersion"]] = relationship(
        back_populates="file", cascade="all, delete-orphan", order_by="ExcelVersion.version"
    )


class ExcelVersion(Base):
    __tablename__ = "excel_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    file_id: Mapped[str] = mapped_column(String(36), ForeignKey("uploaded_files.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    stored_name: Mapped[str] = mapped_column(String(255), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(String(255), default="Original upload")
    created_by: Mapped[str] = mapped_column(String(255), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    file: Mapped[UploadedFile] = relationship(back_populates="versions")


class TaskHistory(Base):
    __tablename__ = "task_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    conversation_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    command: Mapped[str] = mapped_column(Text, default="")
    intent: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(30), default="completed")
    result_summary: Mapped[str] = mapped_column(Text, default="")
    tool_calls_json: Mapped[list] = mapped_column(JSON, default=list)
    provider: Mapped[str] = mapped_column(String(30), default="local")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    completed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    conversation_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    user_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    role: Mapped[str] = mapped_column(String(20), default="user")
    content: Mapped[str] = mapped_column(Text, default="")
    data_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    title: Mapped[str] = mapped_column(String(255), default="")
    action_type: Mapped[str] = mapped_column(String(60), index=True, default="")
    target_type: Mapped[str] = mapped_column(String(30), default="")
    target_id: Mapped[str] = mapped_column(String(80), default="")
    target_name: Mapped[str] = mapped_column(String(255), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    changes_json: Mapped[dict] = mapped_column(JSON, default=dict)
    before_json: Mapped[dict] = mapped_column(JSON, default=dict)
    after_json: Mapped[dict] = mapped_column(JSON, default=dict)
    source_version: Mapped[str] = mapped_column(String(80), default="")
    source_fingerprint: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    execution_result: Mapped[dict] = mapped_column(JSON, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    decision_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str] = mapped_column(String(255), default="")
    executed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    changes: Mapped[list["ApprovalChange"]] = relationship(
        back_populates="approval", cascade="all, delete-orphan", order_by="ApprovalChange.created_at"
    )


class ApprovalChange(Base):
    __tablename__ = "approval_changes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    approval_id: Mapped[str] = mapped_column(String(36), ForeignKey("approval_requests.id", ondelete="CASCADE"), index=True)
    entity_type: Mapped[str] = mapped_column(String(40), default="")
    entity_key: Mapped[str] = mapped_column(String(120), default="")
    field: Mapped[str] = mapped_column(String(120), default="")
    before_value: Mapped[str] = mapped_column(Text, default="")
    after_value: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    approval: Mapped[ApprovalRequest] = relationship(back_populates="changes")


class SAPConnection(Base):
    __tablename__ = "sap_connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    mode: Mapped[str] = mapped_column(String(20), default="demo")
    adapter: Mapped[str] = mapped_column(String(30), default="odata")
    status: Mapped[str] = mapped_column(String(30), default="connected")
    is_configured: Mapped[bool] = mapped_column(Boolean, default=True)
    message: Mapped[str] = mapped_column(Text, default="")
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    last_checked_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    last_sync_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(36), default="")
    user_email: Mapped[str] = mapped_column(String(255), default="system")
    action: Mapped[str] = mapped_column(String(80), index=True, default="")
    entity_type: Mapped[str] = mapped_column(String(50), default="")
    entity_id: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(30), default="success")
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class DailyReport(Base):
    __tablename__ = "daily_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    report_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    report_type: Mapped[str] = mapped_column(String(20), default="daily")
    title: Mapped[str] = mapped_column(String(255), default="")
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict)
    team_update: Mapped[str] = mapped_column(Text, default="")
    excel_path: Mapped[str] = mapped_column(String(500), default="")
    pdf_path: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(255), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_json: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(255), default="system")
