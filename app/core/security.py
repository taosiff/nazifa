"""Security, JWT auth, institutional domain guard, and RBAC Permission Matrix (#1, #3)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    ALLOWED_EMAIL_DOMAINS,
    JWT_ALGORITHM,
    SECRET_KEY,
)
from app.core.database import get_db

bearer_scheme = HTTPBearer(auto_error=False)

# Role-Based Access Control (RBAC) Permission Matrix (#3)
RBAC_MATRIX: dict[str, set[str]] = {
    "admin": {
        "*",
        "users:verify_id",
        "users:suspend",
        "users:flag",
        "users:view_all",
        "rentals:manage",
        "rentals:arbitrate",
        "tutoring:manage",
        "exams:create",
        "exams:grade",
        "exams:override",
        "exams:take",
        "facilities:manage",
        "facilities:book",
        "facilities:timetable",
        "facilities:seatplan",
        "facilities:attendance",
        "facilities:equipment_lend",
        "transit:manage",
        "transit:telemetry",
        "transit:alert",
        "governance:announce",
        "governance:approve_club",
        "governance:audit_view",
        "governance:analytics",
        "governance:report_pdf",
        "governance:escrow_arbitrate",
    },
    "faculty": {
        "rentals:browse",
        "rentals:create",
        "rentals:book",
        "tutoring:browse",
        "tutoring:book",
        "exams:create",
        "exams:grade",
        "exams:override",
        "facilities:book",
        "facilities:timetable",
        "facilities:seatplan",
        "facilities:attendance",
        "facilities:consultation_host",
        "facilities:equipment_lend",
        "facilities:maintenance_report",
        "transit:view",
        "governance:announce",
        "governance:message",
        "governance:safety_report",
        "governance:analytics",
        "governance:report_pdf",
    },
    "tutor": {
        "rentals:browse",
        "rentals:create",
        "rentals:book",
        "tutoring:browse",
        "tutoring:host",
        "tutoring:book",
        "exams:take",
        "facilities:book",
        "facilities:attendance_checkin",
        "facilities:consultation_book",
        "facilities:maintenance_report",
        "transit:view",
        "governance:message",
        "governance:safety_report",
        "governance:club_propose",
    },
    "student": {
        "rentals:browse",
        "rentals:create",
        "rentals:book",
        "tutoring:browse",
        "tutoring:book",
        "exams:take",
        "facilities:book",
        "facilities:attendance_checkin",
        "facilities:consultation_book",
        "facilities:maintenance_report",
        "transit:view",
        "governance:message",
        "governance:safety_report",
        "governance:club_propose",
    },
    "driver": {
        "transit:view",
        "transit:telemetry",
        "transit:alert",
        "facilities:maintenance_report",
        "governance:safety_report",
    },
}


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, hex_digest = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return hmac.compare_digest(dk.hex(), hex_digest)
    except ValueError:
        return False


def is_institutional_email(email: str) -> bool:
    """Validate institutional email domain restriction (#1)."""
    if "@" not in email:
        return False
    domain = email.rsplit("@", 1)[1].strip().lower()
    return any(domain == allowed or domain.endswith(f".{allowed}") for allowed in ALLOWED_EMAIL_DOMAINS)


def create_access_token(user_id: int, role: str, email: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "email": email,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
        ) from exc


def has_permission(role: str, permission: str) -> bool:
    perms = RBAC_MATRIX.get(role, set())
    return "*" in perms or permission in perms


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    from app.models.models import User

    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    payload = decode_access_token(credentials.credentials)
    user = db.get(User, int(payload["sub"]))
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if user.is_suspended:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Account suspended: {user.suspension_reason or 'Policy violation'}",
        )
    return user


def require_permission(permission: str):
    def _checker(user=Depends(get_current_user)):
        if not has_permission(user.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' lacks required permission '{permission}'",
            )
        return user

    return _checker


def require_roles(roles: Iterable[str]):
    allowed = set(roles)

    def _checker(user=Depends(get_current_user)):
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted; requires one of {sorted(allowed)}",
            )
        return user

    return _checker
