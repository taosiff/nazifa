"""Module 2: Peer-to-Peer Resource Exchange & Rental Logistics (#6 - #15)."""
from __future__ import annotations

import json
import secrets
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import UPLOAD_DIR
from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.models import (
    EscrowHold,
    RentalBooking,
    RentalDispute,
    RentalInspection,
    RentalItem,
    User,
    utcnow,
)
from app.services.audit_service import record_audit
from app.services.ledger_service import create_escrow_hold, get_or_create_user_wallet, post_double_entry, settle_escrow_hold
from app.services.photo_hash_service import compare_perceptual_hashes, compute_photo_hashes
from app.services.trust_service import recalculate_trust_score

router = APIRouter(prefix="/api/rentals", tags=["2. P2P Resource Exchange & Rental Logistics"])


class RentalItemCreate(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    category: str = Field(pattern="^(textbook|electronics|lab_gear|calculator|sports|other)$")
    course_code: Optional[str] = None
    description: str = ""
    total_stock: int = Field(default=1, ge=1, le=500)
    daily_rate: float = Field(default=5.0, ge=0.0)
    security_deposit: float = Field(default=20.0, ge=0.0)
    condition_grade: str = "Good"


class FeeEstimateRequest(BaseModel):
    item_id: int
    start_date: str  # YYYY-MM-DD
    end_date: str    # YYYY-MM-DD
    quantity: int = Field(default=1, ge=1)


class RentalBookingCreate(BaseModel):
    item_id: int
    start_date: str
    end_date: str
    quantity: int = Field(default=1, ge=1)


class PinHandshakeRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=4)


class DisputeCreate(BaseModel):
    reason: str = Field(min_length=5)
    damage_assessment: str = ""
    claimed_deduction: float = Field(default=0.0, ge=0.0)


class DisputeArbitrateRequest(BaseModel):
    resolution: str = Field(pattern="^(refund_borrower|forfeit_to_owner|split)$")
    refund_to_borrower: float = Field(default=0.0, ge=0.0)
    payout_to_owner: float = Field(default=0.0, ge=0.0)
    resolution_notes: str = Field(min_length=3)


def _days_between(start_str: str, end_str: str) -> int:
    try:
        s = date.fromisoformat(start_str)
        e = date.fromisoformat(end_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Dates must be in YYYY-MM-DD format") from exc
    if e < s:
        raise HTTPException(status_code=400, detail="end_date must be on or after start_date")
    return max(1, (e - s).days + 1)


@router.get("/items")
def list_items(
    category: Optional[str] = None,
    course_code: Optional[str] = None,
    available_only: bool = False,
    db: Session = Depends(get_db),
):
    """#6 Categorized Peer Resource & Textbook Catalog + #7 Real-Time Stock Tracker."""
    q = db.query(RentalItem).filter(RentalItem.is_active == True)  # noqa: E712
    if category:
        q = q.filter(RentalItem.category == category)
    if course_code:
        q = q.filter(RentalItem.course_code.ilike(f"%{course_code}%"))
    if available_only:
        q = q.filter(RentalItem.available_stock > 0)
    items = q.order_by(RentalItem.id.desc()).all()
    return [
        {
            "id": i.id,
            "owner_id": i.owner_id,
            "owner_name": i.owner.full_name if i.owner else "Unknown",
            "title": i.title,
            "category": i.category,
            "course_code": i.course_code,
            "description": i.description,
            "total_stock": i.total_stock,
            "available_stock": i.available_stock,
            "daily_rate": i.daily_rate,
            "security_deposit": i.security_deposit,
            "condition_grade": i.condition_grade,
        }
        for i in items
    ]


@router.post("/items", status_code=201)
def create_item(
    payload: RentalItemCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#6 Create catalog item."""
    item = RentalItem(
        owner_id=user.id,
        title=payload.title,
        category=payload.category,
        course_code=payload.course_code,
        description=payload.description,
        total_stock=payload.total_stock,
        available_stock=payload.total_stock,
        daily_rate=payload.daily_rate,
        security_deposit=payload.security_deposit,
        condition_grade=payload.condition_grade,
    )
    db.add(item)
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="RENTAL_ITEM_CREATED",
        resource_type="rental_item",
        resource_id=item.id,
        details={"title": item.title, "category": item.category},
    )
    db.commit()
    return {"id": item.id, "title": item.title, "available_stock": item.available_stock}


@router.post("/calculate-fee")
def calculate_fee(payload: FeeEstimateRequest, db: Session = Depends(get_db)):
    """#8 Custom Security Deposit & Daily Rental Fee Calculator."""
    item = db.get(RentalItem, payload.item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Rental item not found")
    days = _days_between(payload.start_date, payload.end_date)
    daily_fee_total = round(item.daily_rate * days * payload.quantity, 2)
    deposit_total = round(item.security_deposit * payload.quantity, 2)
    # Multi-day discount: 10% off daily fee for 7+ days
    discount = round(daily_fee_total * 0.10, 2) if days >= 7 else 0.0
    net_rental_fee = round(daily_fee_total - discount, 2)
    return {
        "item_id": item.id,
        "days": days,
        "quantity": payload.quantity,
        "daily_rate": item.daily_rate,
        "gross_rental_fee": daily_fee_total,
        "multi_day_discount": discount,
        "net_rental_fee": net_rental_fee,
        "security_deposit": deposit_total,
        "total_payable": round(net_rental_fee + deposit_total, 2),
    }


@router.get("/items/{item_id}/calendar")
def item_calendar(item_id: int, db: Session = Depends(get_db)):
    """#13 Rental Calendar Booking & Reservation Engine (availability view)."""
    item = db.get(RentalItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    bookings = (
        db.query(RentalBooking)
        .filter(
            RentalBooking.item_id == item_id,
            RentalBooking.status.in_(["reserved", "active"]),
        )
        .order_by(RentalBooking.start_date.asc())
        .all()
    )
    return {
        "item_id": item.id,
        "title": item.title,
        "total_stock": item.total_stock,
        "available_stock": item.available_stock,
        "reservations": [
            {
                "booking_id": b.id,
                "start_date": b.start_date,
                "end_date": b.end_date,
                "quantity": b.quantity,
                "status": b.status,
            }
            for b in bookings
        ],
    }


@router.post("/bookings", status_code=201)
def create_booking(
    payload: RentalBookingCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#7 Stock reservation, #8 Fee calc, #12 4-Digit PIN Handshake, #13 Calendar Booking, #14 Automated Escrow Deposit Hold."""
    item = db.get(RentalItem, payload.item_id)
    if not item or not item.is_active:
        raise HTTPException(status_code=404, detail="Rental item not found")
    if item.available_stock < payload.quantity:
        raise HTTPException(status_code=409, detail=f"Insufficient stock ({item.available_stock} available)")

    days = _days_between(payload.start_date, payload.end_date)
    gross = round(item.daily_rate * days * payload.quantity, 2)
    discount = round(gross * 0.10, 2) if days >= 7 else 0.0
    daily_fee_total = round(gross - discount, 2)
    deposit_total = round(item.security_deposit * payload.quantity, 2)
    total_payable = round(daily_fee_total + deposit_total, 2)

    # Pay daily rental fee directly to owner via double-entry ledger, hold security deposit in Escrow (#14, #48, #49)
    borrower_wallet = get_or_create_user_wallet(db, user.id)
    owner_wallet = get_or_create_user_wallet(db, item.owner_id)
    if borrower_wallet.balance < total_payable:
        raise HTTPException(status_code=400, detail=f"Insufficient token balance ({borrower_wallet.balance} < {total_payable})")

    if daily_fee_total > 0 and item.owner_id != user.id:
        post_double_entry(
            db,
            debit_account=borrower_wallet,
            credit_account=owner_wallet,
            amount=daily_fee_total,
            memo=f"Rental fee for '{item.title}' ({days} days)",
            reference_type="rental_fee",
            reference_id=item.id,
        )

    escrow = None
    if deposit_total > 0:
        escrow = create_escrow_hold(
            db,
            payer_id=user.id,
            payee_id=item.owner_id,
            amount=deposit_total,
            purpose=f"Security deposit for '{item.title}'",
            reference_type="rental",
        )

    pin = f"{secrets.randbelow(9000) + 1000}"
    booking = RentalBooking(
        item_id=item.id,
        borrower_id=user.id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        quantity=payload.quantity,
        daily_fee_total=daily_fee_total,
        security_deposit_amount=deposit_total,
        total_payable=total_payable,
        status="reserved",
        handover_pin=pin,
        escrow_id=escrow.id if escrow else None,
    )
    item.available_stock -= payload.quantity
    db.add(booking)
    db.flush()
    if escrow:
        escrow.reference_id = booking.id
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="RENTAL_BOOKED",
        resource_type="rental_booking",
        resource_id=booking.id,
        details={"item_id": item.id, "deposit": deposit_total, "fee": daily_fee_total},
    )
    db.commit()
    return {
        "booking_id": booking.id,
        "status": booking.status,
        "handover_pin": booking.handover_pin,
        "daily_fee_total": booking.daily_fee_total,
        "security_deposit_held": booking.security_deposit_amount,
        "escrow_id": booking.escrow_id,
    }


@router.get("/bookings")
def list_bookings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(RentalBooking).order_by(RentalBooking.id.desc())
    if user.role != "admin":
        owned_ids = [i.id for i in db.query(RentalItem.id).filter(RentalItem.owner_id == user.id).all()]
        q = q.filter((RentalBooking.borrower_id == user.id) | (RentalBooking.item_id.in_(owned_ids)))
    bookings = q.all()
    return [
        {
            "id": b.id,
            "item_id": b.item_id,
            "item_title": b.item.title if b.item else "",
            "borrower_id": b.borrower_id,
            "borrower_name": b.borrower.full_name if b.borrower else "",
            "start_date": b.start_date,
            "end_date": b.end_date,
            "quantity": b.quantity,
            "daily_fee_total": b.daily_fee_total,
            "security_deposit_amount": b.security_deposit_amount,
            "status": b.status,
            "handover_pin": b.handover_pin,
            "pin_verified_at": b.pin_verified_at.isoformat() if b.pin_verified_at else None,
            "escrow_id": b.escrow_id,
        }
        for b in bookings
    ]


@router.post("/bookings/{booking_id}/verify-pin")
def verify_handover_pin(
    booking_id: int,
    payload: PinHandshakeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#12 Verification 4-Digit PIN Handshake Protocol for Physical Handover."""
    booking = db.get(RentalBooking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status != "reserved":
        raise HTTPException(status_code=400, detail=f"Cannot verify PIN in status '{booking.status}'")
    if booking.handover_pin != payload.pin:
        raise HTTPException(status_code=400, detail="Invalid 4-digit handover PIN")
    booking.status = "active"
    booking.pin_verified_at = utcnow()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="RENTAL_PIN_HANDSHAKE_VERIFIED",
        resource_type="rental_booking",
        resource_id=booking.id,
    )
    db.commit()
    return {"booking_id": booking.id, "status": booking.status, "pin_verified_at": booking.pin_verified_at.isoformat()}


@router.post("/bookings/{booking_id}/inspect")
async def log_inspection(
    booking_id: int,
    stage: str = Form(..., pattern="^(pre_rental|post_rental)$"),
    checklist_json: str = Form(default='{"scratches": false, "functional": true, "accessories_complete": true}'),
    notes: str = Form(default=""),
    photo: Optional[UploadFile] = File(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#9 Pre-Rental Inspection, #10 Post-Rental Return Inspection, #11 Photo Hashing Pipeline."""
    booking = db.get(RentalBooking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    try:
        json.loads(checklist_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="checklist_json must be valid JSON") from exc

    photo_filename = None
    sha256_hash = None
    phash = None
    hash_distance = None
    match_score = None

    if photo is not None:
        raw_bytes = await photo.read()
        hashes = compute_photo_hashes(raw_bytes)
        sha256_hash = hashes["sha256_hash"]
        phash = hashes["perceptual_hash"]
        safe_name = f"booking_{booking.id}_{stage}_{secrets.token_hex(4)}.bin"
        (UPLOAD_DIR / safe_name).write_bytes(raw_bytes)
        photo_filename = safe_name

    if stage == "post_rental":
        pre = (
            db.query(RentalInspection)
            .filter(RentalInspection.booking_id == booking.id, RentalInspection.stage == "pre_rental")
            .order_by(RentalInspection.id.desc())
            .first()
        )
        if pre and phash and pre.perceptual_hash:
            hash_distance, match_score = compare_perceptual_hashes(pre.perceptual_hash, phash)

    inspection = RentalInspection(
        booking_id=booking.id,
        stage=stage,
        inspector_id=user.id,
        checklist_json=checklist_json,
        notes=notes,
        photo_filename=photo_filename,
        sha256_hash=sha256_hash,
        perceptual_hash=phash,
        hash_distance_from_pre=hash_distance,
        condition_match_score=match_score,
    )
    db.add(inspection)
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action=f"RENTAL_INSPECTION_{stage.upper()}",
        resource_type="rental_booking",
        resource_id=booking.id,
        details={"sha256": sha256_hash, "perceptual_hash": phash, "match_score": match_score},
    )
    db.commit()
    return {
        "inspection_id": inspection.id,
        "stage": stage,
        "sha256_hash": sha256_hash,
        "perceptual_hash": phash,
        "hash_distance_from_pre": hash_distance,
        "condition_match_score": match_score,
    }


@router.post("/bookings/{booking_id}/return")
def complete_return(
    booking_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#10 Complete return + #14 Automated Security Deposit Release Protocol."""
    booking = db.get(RentalBooking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status not in ("active", "reserved"):
        raise HTTPException(status_code=400, detail=f"Booking already '{booking.status}'")

    booking.status = "returned"
    if booking.item:
        booking.item.available_stock = min(booking.item.total_stock, booking.item.available_stock + booking.quantity)

    # Automatically refund held security deposit back to borrower (#14)
    escrow_status = "none"
    if booking.escrow_id:
        escrow = db.get(EscrowHold, booking.escrow_id)
        if escrow and escrow.status == "held":
            settle_escrow_hold(db, escrow, action="refund_to_payer", memo_prefix="Deposit release on clean return")
            escrow_status = escrow.status

    borrower = db.get(User, booking.borrower_id)
    if borrower:
        borrower.completed_transactions += 1
        recalculate_trust_score(db, borrower)

    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="RENTAL_RETURNED_DEPOSIT_RELEASED",
        resource_type="rental_booking",
        resource_id=booking.id,
        details={"escrow_status": escrow_status},
    )
    db.commit()
    return {"booking_id": booking.id, "status": booking.status, "escrow_status": escrow_status}


@router.post("/bookings/{booking_id}/dispute", status_code=201)
def raise_dispute(
    booking_id: int,
    payload: DisputeCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#15 Item Damage & Condition Dispute Audit Log."""
    booking = db.get(RentalBooking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    booking.status = "disputed"
    dispute = RentalDispute(
        booking_id=booking.id,
        raised_by=user.id,
        reason=payload.reason,
        damage_assessment=payload.damage_assessment,
        claimed_deduction=payload.claimed_deduction,
        status="open",
    )
    db.add(dispute)
    borrower = db.get(User, booking.borrower_id)
    if borrower:
        borrower.dispute_count += 1
        recalculate_trust_score(db, borrower)
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="RENTAL_DISPUTE_OPENED",
        resource_type="rental_dispute",
        resource_id=dispute.id,
        details={"booking_id": booking.id, "claimed_deduction": payload.claimed_deduction},
    )
    db.commit()
    return {"dispute_id": dispute.id, "booking_id": booking.id, "status": dispute.status}


@router.get("/disputes")
def list_disputes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    disputes = db.query(RentalDispute).order_by(RentalDispute.id.desc()).all()
    return [
        {
            "id": d.id,
            "booking_id": d.booking_id,
            "raised_by": d.raised_by,
            "reason": d.reason,
            "damage_assessment": d.damage_assessment,
            "claimed_deduction": d.claimed_deduction,
            "status": d.status,
            "resolution_notes": d.resolution_notes,
            "refund_to_borrower": d.refund_to_borrower,
            "payout_to_owner": d.payout_to_owner,
            "created_at": d.created_at.isoformat(),
        }
        for d in disputes
    ]


@router.post("/disputes/{dispute_id}/arbitrate")
def arbitrate_dispute(
    dispute_id: int,
    payload: DisputeArbitrateRequest,
    admin: User = Depends(require_permission("governance:escrow_arbitrate")),
    db: Session = Depends(get_db),
):
    """#15 + #50 Administrative Dispute Arbitration Panel for Escrow Refunds."""
    dispute = db.get(RentalDispute, dispute_id)
    if not dispute:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if dispute.status != "open":
        raise HTTPException(status_code=400, detail="Dispute already resolved")

    booking = db.get(RentalBooking, dispute.booking_id)
    escrow = db.get(EscrowHold, booking.escrow_id) if (booking and booking.escrow_id) else None

    if escrow and escrow.status == "held":
        if payload.resolution == "refund_borrower":
            settle_escrow_hold(db, escrow, action="refund_to_payer", memo_prefix="Arbitration refund")
            dispute.refund_to_borrower = escrow.amount
            dispute.payout_to_owner = 0.0
            dispute.status = "resolved_refund"
        elif payload.resolution == "forfeit_to_owner":
            settle_escrow_hold(db, escrow, action="release_to_payee", memo_prefix="Arbitration damage forfeit")
            dispute.refund_to_borrower = 0.0
            dispute.payout_to_owner = escrow.amount
            dispute.status = "resolved_forfeit"
        else:
            settle_escrow_hold(
                db,
                escrow,
                action="split",
                refund_to_payer_amount=payload.refund_to_borrower,
                payout_to_payee_amount=payload.payout_to_owner,
                memo_prefix="Arbitration split",
            )
            dispute.refund_to_borrower = payload.refund_to_borrower
            dispute.payout_to_owner = payload.payout_to_owner
            dispute.status = "resolved_split"
    else:
        dispute.status = f"resolved_{payload.resolution}"

    dispute.resolved_by = admin.id
    dispute.resolution_notes = payload.resolution_notes
    dispute.resolved_at = utcnow()
    if booking and booking.item:
        booking.status = "returned"
        booking.item.available_stock = min(booking.item.total_stock, booking.item.available_stock + booking.quantity)

    record_audit(
        db,
        actor_id=admin.id,
        actor_role=admin.role,
        action="DISPUTE_ARBITRATED",
        resource_type="rental_dispute",
        resource_id=dispute.id,
        details={
            "resolution": payload.resolution,
            "refund_to_borrower": dispute.refund_to_borrower,
            "payout_to_owner": dispute.payout_to_owner,
        },
    )
    db.commit()
    return {
        "dispute_id": dispute.id,
        "status": dispute.status,
        "refund_to_borrower": dispute.refund_to_borrower,
        "payout_to_owner": dispute.payout_to_owner,
    }
