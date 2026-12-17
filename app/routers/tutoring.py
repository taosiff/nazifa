"""Module 3: Peer Tutoring & Academic Services (#16 - #20)."""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.models import EscrowHold, TutorProfile, TutorReview, TutorSlot, TutoringSession, User
from app.services.audit_service import record_audit
from app.services.ledger_service import create_escrow_hold, settle_escrow_hold
from app.services.trust_service import recalculate_trust_score

router = APIRouter(prefix="/api/tutoring", tags=["3. Peer Tutoring & Academic Services"])


class TutorProfileUpsert(BaseModel):
    bio: str = Field(min_length=5)
    subjects: list[str]
    course_codes: list[str]
    hourly_rate: float = Field(default=15.0, ge=0.0)


class TutorSlotCreate(BaseModel):
    day_of_week: str = Field(pattern="^(Sun|Mon|Tue|Wed|Thu|Fri|Sat)$")
    start_time: str  # HH:MM
    end_time: str    # HH:MM


class SessionBookRequest(BaseModel):
    tutor_id: int
    slot_id: Optional[int] = None
    course_code: str
    topic: str = Field(min_length=3)
    session_date: str


class SessionReviewRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    feedback: str = ""


@router.get("/tutors")
def directory_and_matching(
    subject: Optional[str] = None,
    course_code: Optional[str] = None,
    min_rating: float = 0.0,
    db: Session = Depends(get_db),
):
    """#16 Non-Material Service Directory + #17 Subject Tag & Course Code Matching Engine."""
    tutors = db.query(TutorProfile).filter(TutorProfile.is_active == True).all()  # noqa: E712
    results = []
    for t in tutors:
        subjects = json.loads(t.subjects_json or "[]")
        courses = json.loads(t.course_codes_json or "[]")
        score = 0
        if subject:
            if any(subject.lower() in s.lower() for s in subjects):
                score += 2
            else:
                continue
        if course_code:
            if any(course_code.lower() in c.lower() for c in courses):
                score += 3
            else:
                continue
        if t.avg_rating < min_rating:
            continue
        slots = db.query(TutorSlot).filter(TutorSlot.tutor_id == t.id).all()
        results.append(
            {
                "id": t.id,
                "user_id": t.user_id,
                "tutor_name": t.user.full_name if t.user else "Tutor",
                "department": t.user.department if t.user else "",
                "bio": t.bio,
                "subjects": subjects,
                "course_codes": courses,
                "hourly_rate": t.hourly_rate,
                "avg_rating": t.avg_rating,
                "total_reviews": t.total_reviews,
                "match_score": score,
                "slots": [
                    {
                        "id": s.id,
                        "day_of_week": s.day_of_week,
                        "start_time": s.start_time,
                        "end_time": s.end_time,
                        "is_booked": s.is_booked,
                    }
                    for s in slots
                ],
            }
        )
    results.sort(key=lambda x: (x["match_score"], x["avg_rating"]), reverse=True)
    return results


@router.post("/profile", status_code=201)
def upsert_tutor_profile(
    payload: TutorProfileUpsert,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#16 Register or update peer micro-tutoring profile."""
    profile = db.query(TutorProfile).filter(TutorProfile.user_id == user.id).first()
    if not profile:
        profile = TutorProfile(user_id=user.id)
        db.add(profile)
    profile.bio = payload.bio
    profile.subjects_json = json.dumps(payload.subjects)
    profile.course_codes_json = json.dumps([c.upper() for c in payload.course_codes])
    profile.hourly_rate = payload.hourly_rate
    db.flush()
    db.commit()
    return {"tutor_id": profile.id, "hourly_rate": profile.hourly_rate}


@router.post("/slots", status_code=201)
def add_tutor_slot(
    payload: TutorSlotCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#18 Tutor Interactive Availability & Time-Slot Grid."""
    profile = db.query(TutorProfile).filter(TutorProfile.user_id == user.id).first()
    if not profile:
        raise HTTPException(status_code=400, detail="Create a tutor profile first")
    slot = TutorSlot(
        tutor_id=profile.id,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
        is_booked=False,
    )
    db.add(slot)
    db.commit()
    return {"slot_id": slot.id, "day_of_week": slot.day_of_week, "start_time": slot.start_time, "end_time": slot.end_time}


@router.post("/sessions", status_code=201)
def book_session(
    payload: SessionBookRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#19 Peer Tutoring Session Booking & Confirmation System (with Escrow)."""
    tutor = db.get(TutorProfile, payload.tutor_id)
    if not tutor:
        raise HTTPException(status_code=404, detail="Tutor not found")

    if payload.slot_id:
        slot = db.get(TutorSlot, payload.slot_id)
        if not slot or slot.tutor_id != tutor.id:
            raise HTTPException(status_code=404, detail="Time slot not found for this tutor")
        if slot.is_booked:
            raise HTTPException(status_code=409, detail="Time slot is already booked")
        slot.is_booked = True

    escrow = None
    if tutor.hourly_rate > 0 and tutor.user_id != user.id:
        escrow = create_escrow_hold(
            db,
            payer_id=user.id,
            payee_id=tutor.user_id,
            amount=tutor.hourly_rate,
            purpose=f"Tutoring session for {payload.course_code}",
            reference_type="tutoring",
        )

    session = TutoringSession(
        tutor_id=tutor.id,
        student_id=user.id,
        slot_id=payload.slot_id,
        course_code=payload.course_code.upper(),
        topic=payload.topic,
        session_date=payload.session_date,
        status="pending",
        fee_tokens=tutor.hourly_rate,
        escrow_id=escrow.id if escrow else None,
        meeting_link=f"https://meet.campussphere.edu/session-{tutor.id}-{user.id}",
    )
    db.add(session)
    db.flush()
    if escrow:
        escrow.reference_id = session.id
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="TUTORING_SESSION_BOOKED",
        resource_type="tutoring_session",
        resource_id=session.id,
        details={"tutor_id": tutor.id, "course_code": session.course_code},
    )
    db.commit()
    return {
        "session_id": session.id,
        "status": session.status,
        "fee_tokens": session.fee_tokens,
        "meeting_link": session.meeting_link,
    }


@router.get("/sessions")
def list_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    my_tutor = db.query(TutorProfile).filter(TutorProfile.user_id == user.id).first()
    q = db.query(TutoringSession).order_by(TutoringSession.id.desc())
    if user.role != "admin":
        if my_tutor:
            q = q.filter((TutoringSession.student_id == user.id) | (TutoringSession.tutor_id == my_tutor.id))
        else:
            q = q.filter(TutoringSession.student_id == user.id)
    sessions = q.all()
    return [
        {
            "id": s.id,
            "tutor_id": s.tutor_id,
            "student_id": s.student_id,
            "course_code": s.course_code,
            "topic": s.topic,
            "session_date": s.session_date,
            "status": s.status,
            "fee_tokens": s.fee_tokens,
            "meeting_link": s.meeting_link,
        }
        for s in sessions
    ]


@router.post("/sessions/{session_id}/confirm")
def confirm_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#19 Confirm a booked tutoring session."""
    session = db.get(TutoringSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.status = "confirmed"
    db.commit()
    return {"session_id": session.id, "status": session.status}


@router.post("/sessions/{session_id}/complete")
def complete_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#19 Complete tutoring session & release escrow to tutor."""
    session = db.get(TutoringSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.status = "completed"
    if session.escrow_id:
        escrow = db.get(EscrowHold, session.escrow_id)
        if escrow and escrow.status == "held":
            settle_escrow_hold(db, escrow, action="release_to_payee", memo_prefix="Tutoring payout")
    tutor = db.get(TutorProfile, session.tutor_id)
    if tutor and tutor.user:
        tutor.user.completed_transactions += 1
        recalculate_trust_score(db, tutor.user)
    db.commit()
    return {"session_id": session.id, "status": session.status}


@router.post("/sessions/{session_id}/review", status_code=201)
def review_tutor(
    session_id: int,
    payload: SessionReviewRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#20 Tutor Performance Rating & Student Feedback Module."""
    session = db.get(TutoringSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if db.query(TutorReview).filter(TutorReview.session_id == session.id).first():
        raise HTTPException(status_code=409, detail="Session already reviewed")

    review = TutorReview(
        session_id=session.id,
        tutor_id=session.tutor_id,
        student_id=user.id,
        rating=payload.rating,
        feedback=payload.feedback,
    )
    db.add(review)
    db.flush()

    reviews = db.query(TutorReview).filter(TutorReview.tutor_id == session.tutor_id).all()
    tutor = db.get(TutorProfile, session.tutor_id)
    if tutor and reviews:
        tutor.total_reviews = len(reviews)
        tutor.avg_rating = round(sum(r.rating for r in reviews) / len(reviews), 2)
    db.commit()
    return {
        "review_id": review.id,
        "tutor_id": session.tutor_id,
        "new_avg_rating": tutor.avg_rating if tutor else payload.rating,
    }
