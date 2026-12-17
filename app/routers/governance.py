"""Module 7: Governance, Messaging & Analytical Reporting (#47 - #56)."""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.models import (
    Announcement,
    AuditLog,
    ClubProposal,
    EscrowHold,
    Facility,
    FacilityReservation,
    LedgerAccount,
    LedgerEntry,
    RentalBooking,
    SafetyReport,
    TransactionMessage,
    TutoringSession,
    User,
)
from app.services.audit_service import record_audit, verify_audit_chain
from app.services.ledger_service import get_or_create_user_wallet, post_double_entry, settle_escrow_hold
from app.services.pdf_service import build_semester_summary_pdf

router = APIRouter(prefix="/api/governance", tags=["7. Governance, Messaging & Analytical Reporting"])


class MessageCreate(BaseModel):
    booking_type: str = Field(pattern="^(rental|tutoring|facility|dispute)$")
    booking_id: int
    recipient_id: Optional[int] = None
    content: str = Field(min_length=1, max_length=2000)


class TokenTransferRequest(BaseModel):
    to_user_id: int
    amount: float = Field(gt=0)
    memo: str = "Peer token transfer"


class EscrowSettleRequest(BaseModel):
    action: str = Field(pattern="^(release_to_payee|refund_to_payer|split)$")
    refund_to_payer_amount: float = Field(default=0.0, ge=0.0)
    payout_to_payee_amount: float = Field(default=0.0, ge=0.0)


class AnnouncementCreate(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    body: str = Field(min_length=5)
    target_role: str = "all"
    target_department: str = "all"
    priority: str = Field(default="normal", pattern="^(normal|high|urgent)$")


class SafetyReportCreate(BaseModel):
    is_anonymous: bool = False
    category: str = Field(pattern="^(harassment|theft|hazard|misconduct|other)$")
    location: str = Field(min_length=2)
    description: str = Field(min_length=5)


class ClubProposalCreate(BaseModel):
    club_name: str = Field(min_length=2)
    event_title: str = Field(min_length=3)
    description: str = Field(min_length=5)
    proposed_date: str
    budget_requested: float = Field(default=0.0, ge=0.0)
    expected_attendees: int = Field(default=50, ge=1)


class ClubProposalReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected|revision_requested)$")
    review_notes: str = Field(min_length=3)


@router.post("/messages", status_code=201)
def send_transaction_message(
    payload: MessageCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#47 Direct Transaction Messaging Channel Linked to Specific Bookings."""
    msg = TransactionMessage(
        booking_type=payload.booking_type,
        booking_id=payload.booking_id,
        sender_id=user.id,
        recipient_id=payload.recipient_id,
        content=payload.content,
    )
    db.add(msg)
    db.commit()
    return {"message_id": msg.id, "created_at": msg.created_at.isoformat()}


@router.get("/messages")
def list_transaction_messages(
    booking_type: Optional[str] = None,
    booking_id: Optional[int] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(TransactionMessage).order_by(TransactionMessage.id.asc())
    if booking_type:
        q = q.filter(TransactionMessage.booking_type == booking_type)
    if booking_id is not None:
        q = q.filter(TransactionMessage.booking_id == booking_id)
    user_map = {u.id: u.full_name for u in db.query(User).all()}
    return [
        {
            "id": m.id,
            "booking_type": m.booking_type,
            "booking_id": m.booking_id,
            "sender_id": m.sender_id,
            "sender_name": user_map.get(m.sender_id, "User"),
            "recipient_id": m.recipient_id,
            "content": m.content,
            "created_at": m.created_at.isoformat(),
        }
        for m in q.all()
    ]


@router.get("/ledger")
def get_ledger_overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """#48 Internal Double-Entry Token & Ledger Engine + #49 Escrow Holds."""
    my_wallet = get_or_create_user_wallet(db, user.id)
    db.commit()
    accounts = db.query(LedgerAccount).order_by(LedgerAccount.id.asc()).all()
    entries = db.query(LedgerEntry).order_by(LedgerEntry.id.desc()).limit(50).all()
    escrows = db.query(EscrowHold).order_by(EscrowHold.id.desc()).limit(30).all()
    acc_map = {a.id: a.account_code for a in accounts}
    return {
        "my_wallet": {
            "account_code": my_wallet.account_code,
            "balance": my_wallet.balance,
        },
        "accounts": [
            {"id": a.id, "account_code": a.account_code, "account_type": a.account_type, "balance": a.balance}
            for a in accounts
        ],
        "entries": [
            {
                "id": e.id,
                "transaction_ref": e.transaction_ref,
                "debit_account": acc_map.get(e.debit_account_id, str(e.debit_account_id)),
                "credit_account": acc_map.get(e.credit_account_id, str(e.credit_account_id)),
                "amount": e.amount,
                "memo": e.memo,
                "created_at": e.created_at.isoformat(),
            }
            for e in entries
        ],
        "escrows": [
            {
                "id": h.id,
                "payer_id": h.payer_id,
                "payee_id": h.payee_id,
                "amount": h.amount,
                "purpose": h.purpose,
                "reference_type": h.reference_type,
                "status": h.status,
                "created_at": h.created_at.isoformat(),
            }
            for h in escrows
        ],
    }


@router.post("/ledger/transfer", status_code=201)
def transfer_tokens(
    payload: TokenTransferRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#48 Double-entry peer token transfer."""
    if payload.to_user_id == user.id:
        raise HTTPException(status_code=400, detail="Cannot transfer to yourself")
    recipient = db.get(User, payload.to_user_id)
    if not recipient:
        raise HTTPException(status_code=404, detail="Recipient user not found")
    src = get_or_create_user_wallet(db, user.id)
    dst = get_or_create_user_wallet(db, recipient.id)
    entry = post_double_entry(
        db,
        debit_account=src,
        credit_account=dst,
        amount=payload.amount,
        memo=payload.memo,
        reference_type="peer_transfer",
    )
    db.commit()
    return {"transaction_ref": entry.transaction_ref, "new_balance": src.balance}


@router.post("/escrow/{escrow_id}/settle")
def settle_escrow_admin(
    escrow_id: int,
    payload: EscrowSettleRequest,
    admin: User = Depends(require_permission("governance:escrow_arbitrate")),
    db: Session = Depends(get_db),
):
    """#49 Automated Escrow Holding & Release + #50 Administrative Escrow Arbitration."""
    escrow = db.get(EscrowHold, escrow_id)
    if not escrow:
        raise HTTPException(status_code=404, detail="Escrow hold not found")
    settle_escrow_hold(
        db,
        escrow,
        action=payload.action,
        refund_to_payer_amount=payload.refund_to_payer_amount,
        payout_to_payee_amount=payload.payout_to_payee_amount,
        memo_prefix="Admin escrow settlement",
    )
    record_audit(
        db,
        actor_id=admin.id,
        actor_role=admin.role,
        action="ESCROW_SETTLED",
        resource_type="escrow_hold",
        resource_id=escrow.id,
        details={"action": payload.action, "status": escrow.status},
    )
    db.commit()
    return {"escrow_id": escrow.id, "status": escrow.status}


@router.get("/announcements")
def list_announcements(
    role: Optional[str] = None,
    department: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """#51 Targeted Notice & Announcement Broadcast Engine."""
    rows = db.query(Announcement).order_by(Announcement.id.desc()).all()
    out = []
    for a in rows:
        if role and a.target_role not in ("all", role):
            continue
        if department and a.target_department not in ("all", department):
            continue
        out.append(
            {
                "id": a.id,
                "title": a.title,
                "body": a.body,
                "target_role": a.target_role,
                "target_department": a.target_department,
                "priority": a.priority,
                "created_at": a.created_at.isoformat(),
            }
        )
    return out


@router.post("/announcements", status_code=201)
def create_announcement(
    payload: AnnouncementCreate,
    user: User = Depends(require_permission("governance:announce")),
    db: Session = Depends(get_db),
):
    ann = Announcement(
        author_id=user.id,
        title=payload.title,
        body=payload.body,
        target_role=payload.target_role,
        target_department=payload.target_department,
        priority=payload.priority,
    )
    db.add(ann)
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="ANNOUNCEMENT_BROADCAST",
        resource_type="announcement",
        resource_id=ann.id,
        details={"target_role": ann.target_role, "priority": ann.priority},
    )
    db.commit()
    return {"announcement_id": ann.id, "priority": ann.priority}


@router.post("/safety-reports", status_code=201)
def submit_safety_report(
    payload: SafetyReportCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#52 Community Safety & Misconduct Reporting Tool."""
    report = SafetyReport(
        reporter_id=None if payload.is_anonymous else user.id,
        is_anonymous=payload.is_anonymous,
        category=payload.category,
        location=payload.location,
        description=payload.description,
        status="open",
    )
    db.add(report)
    db.flush()
    record_audit(
        db,
        actor_id=None if payload.is_anonymous else user.id,
        actor_role="anonymous" if payload.is_anonymous else user.role,
        action="SAFETY_REPORT_SUBMITTED",
        resource_type="safety_report",
        resource_id=report.id,
        details={"category": report.category, "anonymous": report.is_anonymous},
    )
    db.commit()
    return {"report_id": report.id, "status": report.status, "is_anonymous": report.is_anonymous}


@router.get("/safety-reports")
def list_safety_reports(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(SafetyReport).order_by(SafetyReport.id.desc())
    if user.role != "admin":
        q = q.filter(SafetyReport.reporter_id == user.id)
    return [
        {
            "id": r.id,
            "is_anonymous": r.is_anonymous,
            "category": r.category,
            "location": r.location,
            "description": r.description,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in q.all()
    ]


@router.post("/club-proposals", status_code=201)
def submit_club_proposal(
    payload: ClubProposalCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#53 Event & Student Club Proposal Approval Workflow (Submit)."""
    prop = ClubProposal(
        proposer_id=user.id,
        club_name=payload.club_name,
        event_title=payload.event_title,
        description=payload.description,
        proposed_date=payload.proposed_date,
        budget_requested=payload.budget_requested,
        expected_attendees=payload.expected_attendees,
        status="pending",
    )
    db.add(prop)
    db.commit()
    return {"proposal_id": prop.id, "status": prop.status}


@router.get("/club-proposals")
def list_club_proposals(db: Session = Depends(get_db)):
    props = db.query(ClubProposal).order_by(ClubProposal.id.desc()).all()
    return [
        {
            "id": p.id,
            "club_name": p.club_name,
            "event_title": p.event_title,
            "description": p.description,
            "proposed_date": p.proposed_date,
            "budget_requested": p.budget_requested,
            "expected_attendees": p.expected_attendees,
            "status": p.status,
            "review_notes": p.review_notes,
        }
        for p in props
    ]


@router.post("/club-proposals/{proposal_id}/review")
def review_club_proposal(
    proposal_id: int,
    payload: ClubProposalReview,
    admin: User = Depends(require_permission("governance:approve_club")),
    db: Session = Depends(get_db),
):
    """#53 Event & Student Club Proposal Approval Workflow (Approve/Reject)."""
    prop = db.get(ClubProposal, proposal_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    prop.status = payload.decision
    prop.reviewer_id = admin.id
    prop.review_notes = payload.review_notes
    record_audit(
        db,
        actor_id=admin.id,
        actor_role=admin.role,
        action="CLUB_PROPOSAL_REVIEWED",
        resource_type="club_proposal",
        resource_id=prop.id,
        details={"decision": payload.decision},
    )
    db.commit()
    return {"proposal_id": prop.id, "status": prop.status, "review_notes": prop.review_notes}


@router.get("/analytics/executive")
def executive_analytics(db: Session = Depends(get_db)):
    """#54 Executive Campus Facility Utilization Analytics Dashboard."""
    facilities = db.query(Facility).all()
    reservations = db.query(FacilityReservation).all()
    res_count_by_fac: dict[int, int] = {}
    for r in reservations:
        res_count_by_fac[r.facility_id] = res_count_by_fac.get(r.facility_id, 0) + 1

    facility_utilization = [
        {
            "facility_code": f.code,
            "facility_name": f.name,
            "type": f.facility_type,
            "capacity": f.capacity,
            "bookings_count": res_count_by_fac.get(f.id, 0),
            "utilization_pct": min(100.0, round(res_count_by_fac.get(f.id, 0) * 18.5, 1)),
        }
        for f in facilities
    ]

    return {
        "kpis": {
            "total_users": db.query(User).count(),
            "verified_ids": db.query(User).filter(User.id_verification_status == "verified").count(),
            "active_rentals": db.query(RentalBooking).filter(RentalBooking.status.in_(["reserved", "active"])).count(),
            "tutoring_sessions": db.query(TutoringSession).count(),
            "facility_reservations": len(reservations),
            "held_escrow_tokens": round(
                sum(e.amount for e in db.query(EscrowHold).filter(EscrowHold.status == "held").all()), 2
            ),
            "audit_chain_valid": verify_audit_chain(db)["valid"],
        },
        "facility_utilization": facility_utilization,
    }


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = 50,
    user: User = Depends(require_permission("governance:audit_view")),
    db: Session = Depends(get_db),
):
    """#55 Immutable System Action & Administrative Audit Logger."""
    logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
    integrity = verify_audit_chain(db)
    return {
        "chain_integrity": integrity,
        "entries": [
            {
                "id": l.id,
                "actor_id": l.actor_id,
                "actor_role": l.actor_role,
                "action": l.action,
                "resource_type": l.resource_type,
                "resource_id": l.resource_id,
                "details": json.loads(l.details_json or "{}"),
                "prev_hash": l.prev_hash,
                "entry_hash": l.entry_hash,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs
        ],
    }


@router.get("/reports/semester-pdf")
def export_semester_pdf(
    semester: str = "Fall 2026",
    db: Session = Depends(get_db),
):
    """#56 Semester Activity PDF Summary Report Exporter."""
    pdf_bytes = build_semester_summary_pdf(db, semester_label=semester)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="CampusSphere_{semester.replace(" ", "_")}_Report.pdf"'},
    )
