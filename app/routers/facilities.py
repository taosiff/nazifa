"""Module 5: Campus Logistics & Facility Administration (#32 - #40)."""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.models import (
    AttendanceRecord,
    AttendanceSession,
    ConsultationSlot,
    EquipmentAsset,
    EquipmentLoan,
    ExamSeatPlan,
    Facility,
    FacilityReservation,
    MaintenanceReport,
    TimetableEntry,
    User,
    utcnow,
)
from app.services.audit_service import record_audit
from app.services.qr_service import generate_qr_base64
from app.services.scheduling_service import (
    detect_reservation_conflicts,
    generate_conflict_free_timetable,
    generate_exam_seat_plan,
)

router = APIRouter(prefix="/api/facilities", tags=["5. Campus Logistics & Facility Administration"])


class FacilityReservationCreate(BaseModel):
    facility_id: int
    title: str = Field(min_length=2)
    purpose: str = "academic"
    start_time: datetime
    end_time: datetime


class TimetableCourseItem(BaseModel):
    course_code: str
    course_title: str
    instructor_name: str
    student_count: int = Field(default=30, ge=1)


class TimetableGenerateRequest(BaseModel):
    entry_type: str = Field(default="class", pattern="^(class|exam)$")
    batch_label: str = "Fall-2026"
    courses: list[TimetableCourseItem]


class SeatPlanGenerateRequest(BaseModel):
    exam_title: str
    course_code: str
    facility_id: int
    student_ids: list[str]
    anti_cheat_spacing: bool = True


class AttendanceSessionCreate(BaseModel):
    title: str
    course_code: str
    facility_id: Optional[int] = None
    valid_minutes: int = Field(default=30, ge=5, le=240)


class AttendanceCheckInRequest(BaseModel):
    qr_token: str


class ConsultationSlotCreate(BaseModel):
    day_date: str
    start_time: str
    end_time: str
    location: str = "Faculty Room 402"


class ConsultationBookRequest(BaseModel):
    topic: str = Field(min_length=3)


class EquipmentCheckoutRequest(BaseModel):
    asset_id: int
    due_days: int = Field(default=3, ge=1, le=30)


class EquipmentReturnRequest(BaseModel):
    simulated_overdue_days: Optional[int] = Field(default=None, ge=0)


class MaintenanceReportCreate(BaseModel):
    facility_id: int
    title: str = Field(min_length=3)
    description: str = Field(min_length=5)
    severity: str = Field(default="medium", pattern="^(low|medium|high|critical)$")


class MaintenanceStatusUpdate(BaseModel):
    status: str = Field(pattern="^(open|in_progress|resolved)$")


@router.get("")
def list_facilities(
    facility_type: Optional[str] = None,
    min_capacity: int = 0,
    db: Session = Depends(get_db),
):
    """#32 Auditorium, Class, & Lab Real-Time Availability Directory."""
    q = db.query(Facility)
    if facility_type:
        q = q.filter(Facility.facility_type == facility_type)
    if min_capacity > 0:
        q = q.filter(Facility.capacity >= min_capacity)
    facilities = q.order_by(Facility.code.asc()).all()
    now = utcnow()
    out = []
    for f in facilities:
        active_res = (
            db.query(FacilityReservation)
            .filter(
                FacilityReservation.facility_id == f.id,
                FacilityReservation.status == "confirmed",
                FacilityReservation.start_time <= now,
                FacilityReservation.end_time >= now,
            )
            .first()
        )
        out.append(
            {
                "id": f.id,
                "name": f.name,
                "code": f.code,
                "building": f.building,
                "facility_type": f.facility_type,
                "capacity": f.capacity,
                "rows": f.rows,
                "cols": f.cols,
                "has_projector": f.has_projector,
                "has_av": f.has_av,
                "currently_occupied": active_res is not None,
                "current_event": active_res.title if active_res else None,
            }
        )
    return out


@router.post("/reservations", status_code=201)
def reserve_facility(
    payload: FacilityReservationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#33 Reservation Overlap & Double-Booking Conflict Detector."""
    if payload.end_time <= payload.start_time:
        raise HTTPException(status_code=400, detail="end_time must be after start_time")
    facility = db.get(Facility, payload.facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")

    conflicts = detect_reservation_conflicts(db, facility.id, payload.start_time, payload.end_time)
    if conflicts:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "Double-booking conflict detected",
                "conflicting_reservations": [
                    {
                        "id": c.id,
                        "title": c.title,
                        "start_time": c.start_time.isoformat(),
                        "end_time": c.end_time.isoformat(),
                    }
                    for c in conflicts
                ],
            },
        )

    res = FacilityReservation(
        facility_id=facility.id,
        user_id=user.id,
        title=payload.title,
        purpose=payload.purpose,
        start_time=payload.start_time,
        end_time=payload.end_time,
        status="confirmed",
    )
    db.add(res)
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="FACILITY_RESERVED",
        resource_type="facility_reservation",
        resource_id=res.id,
        details={"facility": facility.code, "title": res.title},
    )
    db.commit()
    return {"reservation_id": res.id, "facility_code": facility.code, "status": res.status}


@router.get("/reservations")
def list_reservations(db: Session = Depends(get_db)):
    rows = db.query(FacilityReservation).order_by(FacilityReservation.start_time.desc()).all()
    fac_map = {f.id: f.code for f in db.query(Facility).all()}
    return [
        {
            "id": r.id,
            "facility_id": r.facility_id,
            "facility_code": fac_map.get(r.facility_id, ""),
            "title": r.title,
            "purpose": r.purpose,
            "start_time": r.start_time.isoformat(),
            "end_time": r.end_time.isoformat(),
            "status": r.status,
        }
        for r in rows
    ]


@router.post("/timetable/generate", status_code=201)
def generate_timetable(
    payload: TimetableGenerateRequest,
    user: User = Depends(require_permission("facilities:timetable")),
    db: Session = Depends(get_db),
):
    """#34 Automatic Class & Exam Timetable Generator."""
    entries = generate_conflict_free_timetable(
        db,
        [c.model_dump() for c in payload.courses],
        entry_type=payload.entry_type,
        batch_label=payload.batch_label,
    )
    db.commit()
    fac_map = {f.id: f.code for f in db.query(Facility).all()}
    return {
        "generated_count": len(entries),
        "entries": [
            {
                "id": e.id,
                "course_code": e.course_code,
                "course_title": e.course_title,
                "instructor_name": e.instructor_name,
                "facility_code": fac_map.get(e.facility_id, ""),
                "entry_type": e.entry_type,
                "day_of_week": e.day_of_week,
                "start_time": e.start_time,
                "end_time": e.end_time,
            }
            for e in entries
        ],
    }


@router.get("/timetable")
def list_timetable(entry_type: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(TimetableEntry)
    if entry_type:
        q = q.filter(TimetableEntry.entry_type == entry_type)
    fac_map = {f.id: f.code for f in db.query(Facility).all()}
    return [
        {
            "id": e.id,
            "course_code": e.course_code,
            "course_title": e.course_title,
            "instructor_name": e.instructor_name,
            "facility_code": fac_map.get(e.facility_id, ""),
            "entry_type": e.entry_type,
            "day_of_week": e.day_of_week,
            "start_time": e.start_time,
            "end_time": e.end_time,
            "student_count": e.student_count,
        }
        for e in q.all()
    ]


@router.post("/seat-plans/generate", status_code=201)
def create_seat_plan(
    payload: SeatPlanGenerateRequest,
    user: User = Depends(require_permission("facilities:seatplan")),
    db: Session = Depends(get_db),
):
    """#35 Automated Exam Seat Plan & Room Layout Generator."""
    facility = db.get(Facility, payload.facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    layout = generate_exam_seat_plan(facility, payload.student_ids, payload.anti_cheat_spacing)
    plan = ExamSeatPlan(
        exam_title=payload.exam_title,
        course_code=payload.course_code.upper(),
        facility_id=facility.id,
        generated_by=user.id,
        seating_grid_json=json.dumps(layout),
        total_assigned=layout["total_assigned"],
    )
    db.add(plan)
    db.commit()
    return {"plan_id": plan.id, **layout}


@router.get("/seat-plans")
def list_seat_plans(db: Session = Depends(get_db)):
    plans = db.query(ExamSeatPlan).order_by(ExamSeatPlan.id.desc()).all()
    return [
        {
            "id": p.id,
            "exam_title": p.exam_title,
            "course_code": p.course_code,
            "total_assigned": p.total_assigned,
            "layout": json.loads(p.seating_grid_json or "{}"),
        }
        for p in plans
    ]


@router.post("/attendance/sessions", status_code=201)
def create_attendance_session(
    payload: AttendanceSessionCreate,
    user: User = Depends(require_permission("facilities:attendance")),
    db: Session = Depends(get_db),
):
    """#36 QR-Code Based Attendance & Entrance Verification System (Generate QR)."""
    token = f"CSQR-{secrets.token_hex(8).upper()}"
    sess = AttendanceSession(
        title=payload.title,
        course_code=payload.course_code.upper(),
        facility_id=payload.facility_id,
        host_id=user.id,
        qr_token=token,
        expires_at=utcnow() + timedelta(minutes=payload.valid_minutes),
    )
    db.add(sess)
    db.commit()
    return {
        "session_id": sess.id,
        "title": sess.title,
        "qr_token": sess.qr_token,
        "expires_at": sess.expires_at.isoformat(),
        "qr_image_base64": generate_qr_base64(sess.qr_token),
    }


@router.post("/attendance/check-in")
def check_in_attendance(
    payload: AttendanceCheckInRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#36 QR-Code Based Attendance & Entrance Verification System (Verify & Check-in)."""
    sess = db.query(AttendanceSession).filter(AttendanceSession.qr_token == payload.qr_token).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Invalid QR token")
    exp = sess.expires_at.replace(tzinfo=timezone.utc) if sess.expires_at.tzinfo is None else sess.expires_at
    if utcnow() > exp:
        raise HTTPException(status_code=400, detail="QR attendance token has expired")
    dup = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.session_id == sess.id, AttendanceRecord.user_id == user.id)
        .first()
    )
    if dup:
        return {"message": "Already checked in", "session_id": sess.id, "checked_in_at": dup.checked_in_at.isoformat()}
    rec = AttendanceRecord(session_id=sess.id, user_id=user.id, verification_method="qr_code")
    db.add(rec)
    db.commit()
    return {"message": "Attendance verified via QR", "session_id": sess.id, "title": sess.title}


@router.get("/consultations")
def list_consultations(db: Session = Depends(get_db)):
    """#37 Faculty & Advisor Consultation Scheduling Portal."""
    slots = db.query(ConsultationSlot).order_by(ConsultationSlot.day_date.asc(), ConsultationSlot.start_time.asc()).all()
    user_map = {u.id: u.full_name for u in db.query(User).all()}
    return [
        {
            "id": s.id,
            "faculty_id": s.faculty_id,
            "faculty_name": user_map.get(s.faculty_id, "Faculty"),
            "day_date": s.day_date,
            "start_time": s.start_time,
            "end_time": s.end_time,
            "location": s.location,
            "booked_by": s.booked_by,
            "student_name": user_map.get(s.booked_by) if s.booked_by else None,
            "topic": s.topic,
            "status": s.status,
        }
        for s in slots
    ]


@router.post("/consultations", status_code=201)
def create_consultation_slot(
    payload: ConsultationSlotCreate,
    user: User = Depends(require_permission("facilities:consultation_host")),
    db: Session = Depends(get_db),
):
    slot = ConsultationSlot(
        faculty_id=user.id,
        day_date=payload.day_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
        location=payload.location,
        status="open",
    )
    db.add(slot)
    db.commit()
    return {"slot_id": slot.id, "status": slot.status}


@router.post("/consultations/{slot_id}/book")
def book_consultation(
    slot_id: int,
    payload: ConsultationBookRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    slot = db.get(ConsultationSlot, slot_id)
    if not slot:
        raise HTTPException(status_code=404, detail="Consultation slot not found")
    if slot.status != "open":
        raise HTTPException(status_code=409, detail="Consultation slot is no longer open")
    slot.booked_by = user.id
    slot.topic = payload.topic
    slot.status = "booked"
    db.commit()
    return {"slot_id": slot.id, "status": slot.status, "topic": slot.topic}


@router.get("/equipment")
def list_equipment(db: Session = Depends(get_db)):
    """#38 Technical Equipment & AV Asset Lending Logger."""
    assets = db.query(EquipmentAsset).all()
    loans = db.query(EquipmentLoan).order_by(EquipmentLoan.id.desc()).limit(25).all()
    return {
        "assets": [
            {
                "id": a.id,
                "name": a.name,
                "asset_tag": a.asset_tag,
                "category": a.category,
                "total_qty": a.total_qty,
                "available_qty": a.available_qty,
                "daily_late_fee": a.daily_late_fee,
                "condition_status": a.condition_status,
            }
            for a in assets
        ],
        "loans": [
            {
                "id": l.id,
                "asset_id": l.asset_id,
                "borrower_id": l.borrower_id,
                "checked_out_at": l.checked_out_at.isoformat(),
                "due_at": l.due_at.isoformat(),
                "returned_at": l.returned_at.isoformat() if l.returned_at else None,
                "overdue_days": l.overdue_days,
                "late_fee_calculated": l.late_fee_calculated,
                "status": l.status,
            }
            for l in loans
        ],
    }


@router.post("/equipment/checkout", status_code=201)
def checkout_equipment(
    payload: EquipmentCheckoutRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#38 Check out Technical/AV Equipment."""
    asset = db.get(EquipmentAsset, payload.asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Equipment asset not found")
    if asset.available_qty < 1:
        raise HTTPException(status_code=409, detail="Equipment currently out of stock")
    asset.available_qty -= 1
    loan = EquipmentLoan(
        asset_id=asset.id,
        borrower_id=user.id,
        due_at=utcnow() + timedelta(days=payload.due_days),
        status="checked_out",
    )
    db.add(loan)
    db.commit()
    return {"loan_id": loan.id, "asset_tag": asset.asset_tag, "due_at": loan.due_at.isoformat()}


@router.post("/equipment/loans/{loan_id}/return")
def return_equipment(
    loan_id: int,
    payload: EquipmentReturnRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#39 Overdue Asset Penalty & Late Fee Calculation Engine."""
    loan = db.get(EquipmentLoan, loan_id)
    if not loan:
        raise HTTPException(status_code=404, detail="Equipment loan not found")
    if loan.status == "returned":
        raise HTTPException(status_code=400, detail="Loan already returned")

    asset = db.get(EquipmentAsset, loan.asset_id)
    now = utcnow()
    due = loan.due_at.replace(tzinfo=timezone.utc) if loan.due_at.tzinfo is None else loan.due_at
    if payload.simulated_overdue_days is not None:
        overdue_days = payload.simulated_overdue_days
    else:
        overdue_days = max(0, (now - due).days)

    daily_rate = asset.daily_late_fee if asset else 5.0
    # Progressive late fee: standard rate for days 1-3, 1.5x thereafter
    if overdue_days <= 3:
        late_fee = round(overdue_days * daily_rate, 2)
    else:
        late_fee = round(3 * daily_rate + (overdue_days - 3) * daily_rate * 1.5, 2)

    loan.returned_at = now
    loan.overdue_days = overdue_days
    loan.late_fee_calculated = late_fee
    loan.status = "returned"
    if asset:
        asset.available_qty = min(asset.total_qty, asset.available_qty + 1)

    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="EQUIPMENT_RETURNED",
        resource_type="equipment_loan",
        resource_id=loan.id,
        details={"overdue_days": overdue_days, "late_fee": late_fee},
    )
    db.commit()
    return {
        "loan_id": loan.id,
        "overdue_days": overdue_days,
        "late_fee_calculated": late_fee,
        "status": loan.status,
    }


@router.get("/maintenance")
def list_maintenance_reports(db: Session = Depends(get_db)):
    """#40 Campus Facility Damage & Maintenance Reporting Portal."""
    reports = db.query(MaintenanceReport).order_by(MaintenanceReport.id.desc()).all()
    fac_map = {f.id: f.name for f in db.query(Facility).all()}
    return [
        {
            "id": r.id,
            "facility_id": r.facility_id,
            "facility_name": fac_map.get(r.facility_id, ""),
            "title": r.title,
            "description": r.description,
            "severity": r.severity,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in reports
    ]


@router.post("/maintenance", status_code=201)
def create_maintenance_report(
    payload: MaintenanceReportCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    facility = db.get(Facility, payload.facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    report = MaintenanceReport(
        facility_id=facility.id,
        reporter_id=user.id,
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        status="open",
    )
    db.add(report)
    db.commit()
    return {"report_id": report.id, "status": report.status}


@router.patch("/maintenance/{report_id}")
def update_maintenance_status(
    report_id: int,
    payload: MaintenanceStatusUpdate,
    user: User = Depends(require_permission("facilities:manage")),
    db: Session = Depends(get_db),
):
    report = db.get(MaintenanceReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    report.status = payload.status
    if payload.status == "resolved":
        report.resolved_at = utcnow()
    db.commit()
    return {"report_id": report.id, "status": report.status}
