from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from .. import models


def log_action(db: Session, action: str, *, user_id: str = "", user_email: str = "system",
               entity_type: str = "", entity_id: str = "", status: str = "success",
               details: Optional[Dict[str, Any]] = None) -> models.AuditLog:
    entry = models.AuditLog(
        user_id=user_id or "",
        user_email=user_email or "system",
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id or ""),
        status=status,
        details_json=_json_safe(details or {}),
        created_at=models.utcnow(),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def audit_to_dict(entry: models.AuditLog) -> Dict[str, Any]:
    return {
        "id": entry.id,
        "user_id": entry.user_id,
        "user_email": entry.user_email,
        "action": entry.action,
        "entity_type": entry.entity_type,
        "entity_id": entry.entity_id,
        "status": entry.status,
        "details": entry.details_json or {},
        "created_at": iso_utc(entry.created_at),
    }


def iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + "Z"


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
