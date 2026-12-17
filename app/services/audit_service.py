"""Immutable SHA-256 hash-chained System Action & Administrative Audit Logger (#55)."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.models import AuditLog, utcnow

GENESIS_HASH = "0" * 64


def _compute_hash(
    prev_hash: str,
    actor_id: Optional[int],
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: Optional[str],
    details_json: str,
    timestamp_iso: str,
) -> str:
    payload = "|".join(
        [
            prev_hash,
            str(actor_id or ""),
            actor_role,
            action,
            resource_type,
            str(resource_id or ""),
            details_json,
            timestamp_iso,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _ts_str(dt) -> str:
    return dt.replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%S.%f")


def record_audit(
    db: Session,
    *,
    actor_id: Optional[int],
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: Optional[Any] = None,
    details: Optional[dict[str, Any]] = None,
) -> AuditLog:
    last_entry = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    prev_hash = last_entry.entry_hash if last_entry else GENESIS_HASH
    ts = utcnow().replace(tzinfo=None)
    details_json = json.dumps(details or {}, sort_keys=True, default=str)
    res_id_str = str(resource_id) if resource_id is not None else None
    entry_hash = _compute_hash(
        prev_hash,
        actor_id,
        actor_role,
        action,
        resource_type,
        res_id_str,
        details_json,
        _ts_str(ts),
    )
    entry = AuditLog(
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=res_id_str,
        details_json=details_json,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        created_at=ts,
    )
    db.add(entry)
    db.flush()
    return entry


def verify_audit_chain(db: Session) -> dict[str, Any]:
    """Verify cryptographic integrity of the entire immutable audit log chain."""
    entries = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
    expected_prev = GENESIS_HASH
    for entry in entries:
        if entry.prev_hash != expected_prev:
            return {
                "valid": False,
                "checked_entries": len(entries),
                "broken_at_id": entry.id,
                "reason": "prev_hash mismatch",
            }
        recomputed = _compute_hash(
            entry.prev_hash,
            entry.actor_id,
            entry.actor_role,
            entry.action,
            entry.resource_type,
            entry.resource_id,
            entry.details_json,
            _ts_str(entry.created_at),
        )
        if recomputed != entry.entry_hash:
            return {
                "valid": False,
                "checked_entries": len(entries),
                "broken_at_id": entry.id,
                "reason": "entry_hash tamper detected",
            }
        expected_prev = entry.entry_hash
    return {
        "valid": True,
        "checked_entries": len(entries),
        "head_hash": expected_prev,
    }
