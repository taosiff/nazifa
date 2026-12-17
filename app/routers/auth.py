"""Module 1: User Verification & Access Control (#1 - #5)."""
from __future__ import annotations

import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core.config import ALLOWED_EMAIL_DOMAINS
from app.core.database import get_db
from app.core.security import (
    RBAC_MATRIX,
    create_access_token,
    get_current_user,
    hash_password,
    is_institutional_email,
    require_permission,
    verify_password,
)
from app.models.models import User, UserFlag
from app.services.audit_service import record_audit
from app.services.ledger_service import get_or_create_user_wallet
from app.services.trust_service import recalculate_trust_score

router = APIRouter(prefix="/api/auth", tags=["1. User Verification & Access Control"])


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(default="student", pattern="^(student|tutor|faculty|driver)$")
    department: str = Field(default="Computer Science", max_length=80)
    institutional_id: Optional[str] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str


class SubmitIdCredentialRequest(BaseModel):
    institutional_id: str = Field(min_length=3, max_length=64)
    id_document_ref: str = Field(min_length=3, max_length=255)


class ReviewIdCredentialRequest(BaseModel):
    decision: str = Field(pattern="^(verified|rejected)$")
    notes: Optional[str] = None


class FlagUserRequest(BaseModel):
    reason: str = Field(min_length=3)
    severity: str = Field(default="medium", pattern="^(low|medium|high|critical)$")


class SuspendUserRequest(BaseModel):
    suspend: bool = True
    reason: str = Field(default="Administrative policy review")


def _serialize_user(user: User, wallet_balance: Optional[float] = None) -> dict:
    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "department": user.department,
        "institutional_id": user.institutional_id,
        "email_verified": user.email_verified,
        "id_verification_status": user.id_verification_status,
        "id_document_ref": user.id_document_ref,
        "trust_score": user.trust_score,
        "completed_transactions": user.completed_transactions,
        "dispute_count": user.dispute_count,
        "is_suspended": user.is_suspended,
        "suspension_reason": user.suspension_reason,
        "flag_count": user.flag_count,
        "wallet_balance": wallet_balance,
        "created_at": user.created_at.isoformat(),
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_user(payload: RegisterRequest, db: Session = Depends(get_db)):
    """#1 Institutional Email Domain Restriction & Account Verification."""
    if not is_institutional_email(payload.email):
        raise HTTPException(
            status_code=400,
            detail=f"Registration restricted to institutional email domains: {', '.join(ALLOWED_EMAIL_DOMAINS)}",
        )
    if db.query(User).filter(User.email == payload.email.lower()).first():
        raise HTTPException(status_code=409, detail="Email is already registered")

    code = f"{secrets.randbelow(900000) + 100000}"
    user = User(
        full_name=payload.full_name,
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        department=payload.department,
        institutional_id=payload.institutional_id,
        email_verified=False,
        email_verification_code=code,
    )
    db.add(user)
    db.flush()
    wallet = get_or_create_user_wallet(db, user.id)
    recalculate_trust_score(db, user)
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="USER_REGISTERED",
        resource_type="user",
        resource_id=user.id,
        details={"email": user.email, "role": user.role},
    )
    db.commit()
    token = create_access_token(user.id, user.role, user.email)
    return {
        "access_token": token,
        "token_type": "bearer",
        "verification_code_demo": code,
        "user": _serialize_user(user, wallet.balance),
    }


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    """#1 Complete institutional email verification."""
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.email_verification_code != payload.code:
        raise HTTPException(status_code=400, detail="Invalid verification code")
    user.email_verified = True
    user.email_verification_code = None
    recalculate_trust_score(db, user)
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="EMAIL_VERIFIED",
        resource_type="user",
        resource_id=user.id,
    )
    db.commit()
    return {"message": "Institutional email verified", "trust_score": user.trust_score}


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.is_suspended:
        raise HTTPException(status_code=403, detail=f"Account suspended: {user.suspension_reason}")
    wallet = get_or_create_user_wallet(db, user.id)
    db.commit()
    token = create_access_token(user.id, user.role, user.email)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _serialize_user(user, wallet.balance),
    }


@router.get("/me")
def get_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wallet = get_or_create_user_wallet(db, user.id)
    db.commit()
    return {
        "user": _serialize_user(user, wallet.balance),
        "permissions": sorted(RBAC_MATRIX.get(user.role, set())),
    }


@router.get("/rbac-matrix")
def get_rbac_matrix():
    """#3 Role-Based Access Control (RBAC) Permission Matrix."""
    return {
        "allowed_email_domains": list(ALLOWED_EMAIL_DOMAINS),
        "roles": {role: sorted(perms) for role, perms in RBAC_MATRIX.items()},
    }


@router.post("/digital-id/submit")
def submit_digital_id(
    payload: SubmitIdCredentialRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#2 Student & Faculty Digital ID Credential Verification Pipeline (Submission)."""
    user.institutional_id = payload.institutional_id
    user.id_document_ref = payload.id_document_ref
    user.id_verification_status = "pending"
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="DIGITAL_ID_SUBMITTED",
        resource_type="user",
        resource_id=user.id,
        details={"institutional_id": payload.institutional_id},
    )
    db.commit()
    return {"message": "Digital ID submitted for verification", "status": user.id_verification_status}


@router.post("/digital-id/{user_id}/review")
def review_digital_id(
    user_id: int,
    payload: ReviewIdCredentialRequest,
    admin: User = Depends(require_permission("users:verify_id")),
    db: Session = Depends(get_db),
):
    """#2 Student & Faculty Digital ID Credential Verification Pipeline (Admin Review)."""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Target user not found")
    target.id_verification_status = payload.decision
    target.id_reviewed_by = admin.id
    recalculate_trust_score(db, target)
    record_audit(
        db,
        actor_id=admin.id,
        actor_role=admin.role,
        action="DIGITAL_ID_REVIEWED",
        resource_type="user",
        resource_id=target.id,
        details={"decision": payload.decision, "notes": payload.notes},
    )
    db.commit()
    return {
        "user_id": target.id,
        "id_verification_status": target.id_verification_status,
        "trust_score": target.trust_score,
    }


@router.get("/users")
def list_users(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return [_serialize_user(u) for u in users]


@router.get("/users/{user_id}/trust")
def get_user_trust(user_id: int, db: Session = Depends(get_db)):
    """#4 Dynamic User Trust & Reputation Rating Engine."""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    score = recalculate_trust_score(db, target)
    db.commit()
    return {
        "user_id": target.id,
        "full_name": target.full_name,
        "role": target.role,
        "trust_score": score,
        "tier": "Platinum" if score >= 90 else "Gold" if score >= 75 else "Standard" if score >= 55 else "Restricted",
        "factors": {
            "email_verified": target.email_verified,
            "id_verification_status": target.id_verification_status,
            "completed_transactions": target.completed_transactions,
            "dispute_count": target.dispute_count,
            "flag_count": target.flag_count,
            "is_suspended": target.is_suspended,
        },
    }


@router.post("/users/{user_id}/flag")
def flag_user(
    user_id: int,
    payload: FlagUserRequest,
    actor: User = Depends(require_permission("users:flag")),
    db: Session = Depends(get_db),
):
    """#5 Administrative Account Suspension & Flagging System (Flag)."""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    flag = UserFlag(
        user_id=target.id,
        flagged_by=actor.id,
        reason=payload.reason,
        severity=payload.severity,
    )
    db.add(flag)
    target.flag_count += 1
    recalculate_trust_score(db, target)
    record_audit(
        db,
        actor_id=actor.id,
        actor_role=actor.role,
        action="USER_FLAGGED",
        resource_type="user",
        resource_id=target.id,
        details={"reason": payload.reason, "severity": payload.severity},
    )
    db.commit()
    return {"flag_id": flag.id, "user_id": target.id, "flag_count": target.flag_count, "trust_score": target.trust_score}


@router.post("/users/{user_id}/suspend")
def suspend_user(
    user_id: int,
    payload: SuspendUserRequest,
    actor: User = Depends(require_permission("users:suspend")),
    db: Session = Depends(get_db),
):
    """#5 Administrative Account Suspension & Flagging System (Suspend / Reinstate)."""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == actor.id:
        raise HTTPException(status_code=400, detail="Cannot suspend your own admin account")
    target.is_suspended = payload.suspend
    target.suspension_reason = payload.reason if payload.suspend else None
    recalculate_trust_score(db, target)
    record_audit(
        db,
        actor_id=actor.id,
        actor_role=actor.role,
        action="USER_SUSPENDED" if payload.suspend else "USER_REINSTATED",
        resource_type="user",
        resource_id=target.id,
        details={"reason": payload.reason},
    )
    db.commit()
    return {
        "user_id": target.id,
        "is_suspended": target.is_suspended,
        "suspension_reason": target.suspension_reason,
        "trust_score": target.trust_score,
    }
