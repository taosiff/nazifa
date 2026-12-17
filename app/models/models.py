"""Complete SQLAlchemy ORM schema for CampusSphere (all 56 features across 7 modules)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ============================================================================
# MODULE 1: User Verification & Access Control (#1 - #5)
# ============================================================================
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(160), unique=True, index=True, nullable=False)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(32), default="student", nullable=False)  # admin, faculty, tutor, student, driver
    department = Column(String(80), default="Computer Science", nullable=False)
    institutional_id = Column(String(64), unique=True, index=True, nullable=True)

    # #1 Account verification
    email_verified = Column(Boolean, default=False, nullable=False)
    email_verification_code = Column(String(32), nullable=True)

    # #2 Student & Faculty Digital ID Credential Verification Pipeline
    id_verification_status = Column(String(32), default="unsubmitted", nullable=False)
    id_document_ref = Column(String(255), nullable=True)
    id_reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    # #4 Dynamic User Trust & Reputation Rating Engine
    trust_score = Column(Float, default=75.0, nullable=False)
    completed_transactions = Column(Integer, default=0, nullable=False)
    dispute_count = Column(Integer, default=0, nullable=False)

    # #5 Administrative Account Suspension & Flagging System
    is_suspended = Column(Boolean, default=False, nullable=False)
    suspension_reason = Column(Text, nullable=True)
    flag_count = Column(Integer, default=0, nullable=False)

    created_at = Column(DateTime, default=utcnow, nullable=False)


class UserFlag(Base):
    __tablename__ = "user_flags"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    flagged_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    reason = Column(Text, nullable=False)
    severity = Column(String(24), default="medium", nullable=False)
    resolved = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ============================================================================
# MODULE 2: Peer-to-Peer Resource Exchange & Rental Logistics (#6 - #15)
# ============================================================================
class RentalItem(Base):
    __tablename__ = "rental_items"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    category = Column(String(48), nullable=False)  # textbook, electronics, lab_gear, calculator, sports, other
    course_code = Column(String(32), nullable=True)
    description = Column(Text, default="", nullable=False)
    total_stock = Column(Integer, default=1, nullable=False)
    available_stock = Column(Integer, default=1, nullable=False)
    daily_rate = Column(Float, default=5.0, nullable=False)
    security_deposit = Column(Float, default=20.0, nullable=False)
    condition_grade = Column(String(32), default="Good", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    owner = relationship("User", foreign_keys=[owner_id])


class RentalBooking(Base):
    __tablename__ = "rental_bookings"

    id = Column(Integer, primary_key=True, index=True)
    item_id = Column(Integer, ForeignKey("rental_items.id"), nullable=False, index=True)
    borrower_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    start_date = Column(String(20), nullable=False)  # YYYY-MM-DD
    end_date = Column(String(20), nullable=False)    # YYYY-MM-DD
    quantity = Column(Integer, default=1, nullable=False)
    daily_fee_total = Column(Float, nullable=False)
    security_deposit_amount = Column(Float, nullable=False)
    total_payable = Column(Float, nullable=False)
    status = Column(String(32), default="reserved", nullable=False)  # reserved, active, returned, disputed, cancelled
    handover_pin = Column(String(4), nullable=False)  # #12 4-Digit PIN Handshake
    pin_verified_at = Column(DateTime, nullable=True)
    escrow_id = Column(Integer, ForeignKey("escrow_holds.id"), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    item = relationship("RentalItem")
    borrower = relationship("User", foreign_keys=[borrower_id])


class RentalInspection(Base):
    __tablename__ = "rental_inspections"

    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("rental_bookings.id"), nullable=False, index=True)
    stage = Column(String(24), nullable=False)  # pre_rental, post_rental
    inspector_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    checklist_json = Column(Text, default="{}", nullable=False)
    notes = Column(Text, default="", nullable=False)
    photo_filename = Column(String(255), nullable=True)
    sha256_hash = Column(String(64), nullable=True)
    perceptual_hash = Column(String(64), nullable=True)
    hash_distance_from_pre = Column(Integer, nullable=True)
    condition_match_score = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class RentalDispute(Base):
    __tablename__ = "rental_disputes"

    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("rental_bookings.id"), nullable=False, index=True)
    raised_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    reason = Column(Text, nullable=False)
    damage_assessment = Column(Text, default="", nullable=False)
    claimed_deduction = Column(Float, default=0.0, nullable=False)
    status = Column(String(32), default="open", nullable=False)  # open, resolved_refund, resolved_forfeit, resolved_split
    resolution_notes = Column(Text, nullable=True)
    resolved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    refund_to_borrower = Column(Float, default=0.0, nullable=False)
    payout_to_owner = Column(Float, default=0.0, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    resolved_at = Column(DateTime, nullable=True)


# ============================================================================
# MODULE 3: Peer Tutoring & Academic Services (#16 - #20)
# ============================================================================
class TutorProfile(Base):
    __tablename__ = "tutor_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    bio = Column(Text, default="", nullable=False)
    subjects_json = Column(Text, default="[]", nullable=False)
    course_codes_json = Column(Text, default="[]", nullable=False)
    hourly_rate = Column(Float, default=15.0, nullable=False)
    avg_rating = Column(Float, default=5.0, nullable=False)
    total_reviews = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    user = relationship("User")


class TutorSlot(Base):
    __tablename__ = "tutor_slots"

    id = Column(Integer, primary_key=True, index=True)
    tutor_id = Column(Integer, ForeignKey("tutor_profiles.id"), nullable=False, index=True)
    day_of_week = Column(String(16), nullable=False)  # Mon, Tue, Wed, Thu, Fri, Sat, Sun
    start_time = Column(String(10), nullable=False)   # HH:MM
    end_time = Column(String(10), nullable=False)     # HH:MM
    is_booked = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TutoringSession(Base):
    __tablename__ = "tutoring_sessions"

    id = Column(Integer, primary_key=True, index=True)
    tutor_id = Column(Integer, ForeignKey("tutor_profiles.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    slot_id = Column(Integer, ForeignKey("tutor_slots.id"), nullable=True)
    course_code = Column(String(32), nullable=False)
    topic = Column(String(200), nullable=False)
    session_date = Column(String(20), nullable=False)
    status = Column(String(24), default="pending", nullable=False)  # pending, confirmed, completed, cancelled
    fee_tokens = Column(Float, default=15.0, nullable=False)
    escrow_id = Column(Integer, ForeignKey("escrow_holds.id"), nullable=True)
    meeting_link = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TutorReview(Base):
    __tablename__ = "tutor_reviews"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("tutoring_sessions.id"), unique=True, nullable=False)
    tutor_id = Column(Integer, ForeignKey("tutor_profiles.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    rating = Column(Integer, nullable=False)
    feedback = Column(Text, default="", nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ============================================================================
# MODULE 4: Academic Operations & Examination Engine (#21 - #31)
# ============================================================================
class QuestionBankItem(Base):
    __tablename__ = "question_bank"

    id = Column(Integer, primary_key=True, index=True)
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    course_code = Column(String(32), index=True, nullable=False)
    topic = Column(String(120), nullable=False)
    learning_outcome = Column(String(64), nullable=False)  # e.g., LO1, LO2
    difficulty = Column(String(16), nullable=False)        # easy, medium, hard
    question_type = Column(String(24), nullable=False)     # mcq, multi_select, short_answer, essay, code
    prompt = Column(Text, nullable=False)
    options_json = Column(Text, default="[]", nullable=False)
    correct_answer_json = Column(Text, default="null", nullable=False)
    rubric_keywords_json = Column(Text, default="[]", nullable=False)
    max_points = Column(Float, default=10.0, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class Exam(Base):
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True, index=True)
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(180), nullable=False)
    course_code = Column(String(32), index=True, nullable=False)
    duration_minutes = Column(Integer, default=45, nullable=False)
    rules_json = Column(Text, default="{}", nullable=False)
    question_ids_json = Column(Text, default="[]", nullable=False)
    shuffle_questions = Column(Boolean, default=True, nullable=False)
    shuffle_options = Column(Boolean, default=True, nullable=False)
    is_published = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class ExamSession(Base):
    __tablename__ = "exam_sessions"

    id = Column(Integer, primary_key=True, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    question_order_json = Column(Text, default="[]", nullable=False)
    answers_json = Column(Text, default="{}", nullable=False)
    grading_breakdown_json = Column(Text, default="{}", nullable=False)
    started_at = Column(DateTime, default=utcnow, nullable=False)
    last_saved_at = Column(DateTime, default=utcnow, nullable=False)
    submitted_at = Column(DateTime, nullable=True)
    reconnect_count = Column(Integer, default=0, nullable=False)
    status = Column(String(24), default="in_progress", nullable=False)  # in_progress, submitted, graded
    tab_switch_count = Column(Integer, default=0, nullable=False)
    anti_cheat_events_json = Column(Text, default="[]", nullable=False)
    integrity_risk_score = Column(Float, default=0.0, nullable=False)
    objective_score = Column(Float, default=0.0, nullable=False)
    subjective_score = Column(Float, default=0.0, nullable=False)
    instructor_override_delta = Column(Float, default=0.0, nullable=False)
    override_reason = Column(Text, nullable=True)
    final_score = Column(Float, default=0.0, nullable=False)
    max_score = Column(Float, default=0.0, nullable=False)
    similarity_score = Column(Float, default=0.0, nullable=False)
    similarity_matches_json = Column(Text, default="[]", nullable=False)


class RegradeRequest(Base):
    __tablename__ = "regrade_requests"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("exam_sessions.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    question_id = Column(Integer, ForeignKey("question_bank.id"), nullable=True)
    reason = Column(Text, nullable=False)
    status = Column(String(24), default="pending", nullable=False)  # pending, approved, rejected
    instructor_notes = Column(Text, nullable=True)
    adjusted_delta = Column(Float, default=0.0, nullable=False)
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    reviewed_at = Column(DateTime, nullable=True)


# ============================================================================
# MODULE 5: Campus Logistics & Facility Administration (#32 - #40)
# ============================================================================
class Facility(Base):
    __tablename__ = "facilities"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    code = Column(String(32), unique=True, nullable=False)
    building = Column(String(80), nullable=False)
    facility_type = Column(String(32), nullable=False)  # auditorium, classroom, lab, seminar
    capacity = Column(Integer, default=40, nullable=False)
    rows = Column(Integer, default=5, nullable=False)
    cols = Column(Integer, default=8, nullable=False)
    has_projector = Column(Boolean, default=True, nullable=False)
    has_av = Column(Boolean, default=True, nullable=False)
    is_available = Column(Boolean, default=True, nullable=False)


class FacilityReservation(Base):
    __tablename__ = "facility_reservations"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(180), nullable=False)
    purpose = Column(String(80), default="academic", nullable=False)
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    status = Column(String(24), default="confirmed", nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TimetableEntry(Base):
    __tablename__ = "timetable_entries"

    id = Column(Integer, primary_key=True, index=True)
    course_code = Column(String(32), nullable=False)
    course_title = Column(String(160), nullable=False)
    instructor_name = Column(String(120), nullable=False)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False)
    entry_type = Column(String(16), default="class", nullable=False)  # class, exam
    day_of_week = Column(String(16), nullable=False)
    start_time = Column(String(10), nullable=False)
    end_time = Column(String(10), nullable=False)
    student_count = Column(Integer, default=30, nullable=False)
    batch_label = Column(String(64), default="Fall-2026", nullable=False)


class ExamSeatPlan(Base):
    __tablename__ = "exam_seat_plans"

    id = Column(Integer, primary_key=True, index=True)
    exam_title = Column(String(180), nullable=False)
    course_code = Column(String(32), nullable=False)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False)
    generated_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    seating_grid_json = Column(Text, default="[]", nullable=False)
    total_assigned = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class AttendanceSession(Base):
    __tablename__ = "attendance_sessions"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(180), nullable=False)
    course_code = Column(String(32), nullable=False)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=True)
    host_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    qr_token = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("attendance_sessions.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    checked_in_at = Column(DateTime, default=utcnow, nullable=False)
    verification_method = Column(String(32), default="qr_code", nullable=False)


class ConsultationSlot(Base):
    __tablename__ = "consultation_slots"

    id = Column(Integer, primary_key=True, index=True)
    faculty_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    day_date = Column(String(20), nullable=False)
    start_time = Column(String(10), nullable=False)
    end_time = Column(String(10), nullable=False)
    location = Column(String(120), default="Faculty Room 402", nullable=False)
    booked_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    topic = Column(String(200), nullable=True)
    status = Column(String(24), default="open", nullable=False)  # open, booked, completed, cancelled


class EquipmentAsset(Base):
    __tablename__ = "equipment_assets"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(140), nullable=False)
    asset_tag = Column(String(48), unique=True, nullable=False)
    category = Column(String(48), nullable=False)  # av, lab, robotics, camera, audio
    total_qty = Column(Integer, default=1, nullable=False)
    available_qty = Column(Integer, default=1, nullable=False)
    daily_late_fee = Column(Float, default=5.0, nullable=False)
    condition_status = Column(String(32), default="operational", nullable=False)


class EquipmentLoan(Base):
    __tablename__ = "equipment_loans"

    id = Column(Integer, primary_key=True, index=True)
    asset_id = Column(Integer, ForeignKey("equipment_assets.id"), nullable=False, index=True)
    borrower_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    checked_out_at = Column(DateTime, default=utcnow, nullable=False)
    due_at = Column(DateTime, nullable=False)
    returned_at = Column(DateTime, nullable=True)
    overdue_days = Column(Integer, default=0, nullable=False)
    late_fee_calculated = Column(Float, default=0.0, nullable=False)
    status = Column(String(24), default="checked_out", nullable=False)  # checked_out, returned, overdue


class MaintenanceReport(Base):
    __tablename__ = "maintenance_reports"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(180), nullable=False)
    description = Column(Text, nullable=False)
    severity = Column(String(24), default="medium", nullable=False)  # low, medium, high, critical
    status = Column(String(24), default="open", nullable=False)      # open, in_progress, resolved
    created_at = Column(DateTime, default=utcnow, nullable=False)
    resolved_at = Column(DateTime, nullable=True)


# ============================================================================
# MODULE 6: Campus Transit & Fleet Operations (#41 - #46)
# ============================================================================
class ShuttleRoute(Base):
    __tablename__ = "shuttle_routes"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    code = Column(String(24), unique=True, nullable=False)
    stops_json = Column(Text, default="[]", nullable=False)
    timetable_json = Column(Text, default="[]", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)


class ShuttleVehicle(Base):
    __tablename__ = "shuttle_vehicles"

    id = Column(Integer, primary_key=True, index=True)
    plate_number = Column(String(32), unique=True, nullable=False)
    route_id = Column(Integer, ForeignKey("shuttle_routes.id"), nullable=False)
    capacity = Column(Integer, default=40, nullable=False)
    current_occupancy = Column(Integer, default=0, nullable=False)
    current_lat = Column(Float, default=23.7808, nullable=False)
    current_lng = Column(Float, default=90.4071, nullable=False)
    speed_kmh = Column(Float, default=25.0, nullable=False)
    next_stop_index = Column(Integer, default=0, nullable=False)
    status = Column(String(24), default="on_route", nullable=False)  # on_route, delayed, idle, emergency
    last_updated = Column(DateTime, default=utcnow, nullable=False)


class DriverShift(Base):
    __tablename__ = "driver_shifts"

    id = Column(Integer, primary_key=True, index=True)
    driver_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    vehicle_id = Column(Integer, ForeignKey("shuttle_vehicles.id"), nullable=False)
    route_id = Column(Integer, ForeignKey("shuttle_routes.id"), nullable=False)
    shift_date = Column(String(20), nullable=False)
    start_time = Column(String(10), nullable=False)
    end_time = Column(String(10), nullable=False)
    status = Column(String(24), default="scheduled", nullable=False)  # scheduled, active, completed


class TransitAlert(Base):
    __tablename__ = "transit_alerts"

    id = Column(Integer, primary_key=True, index=True)
    route_id = Column(Integer, ForeignKey("shuttle_routes.id"), nullable=True)
    vehicle_id = Column(Integer, ForeignKey("shuttle_vehicles.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    alert_type = Column(String(32), default="delay", nullable=False)  # delay, breakdown, emergency, reroute
    severity = Column(String(24), default="warning", nullable=False)  # info, warning, critical
    message = Column(Text, nullable=False)
    delay_minutes = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ============================================================================
# MODULE 7: Governance, Messaging & Analytical Reporting (#47 - #56)
# ============================================================================
class TransactionMessage(Base):
    __tablename__ = "transaction_messages"

    id = Column(Integer, primary_key=True, index=True)
    booking_type = Column(String(32), nullable=False, index=True)  # rental, tutoring, facility, dispute
    booking_id = Column(Integer, nullable=False, index=True)
    sender_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    recipient_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=True)
    account_code = Column(String(64), unique=True, nullable=False)
    account_type = Column(String(32), nullable=False)  # user_wallet, escrow, treasury, fee_revenue
    balance = Column(Float, default=0.0, nullable=False)
    updated_at = Column(DateTime, default=utcnow, nullable=False)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id = Column(Integer, primary_key=True, index=True)
    transaction_ref = Column(String(64), index=True, nullable=False)
    debit_account_id = Column(Integer, ForeignKey("ledger_accounts.id"), nullable=False)
    credit_account_id = Column(Integer, ForeignKey("ledger_accounts.id"), nullable=False)
    amount = Column(Float, nullable=False)
    memo = Column(String(255), nullable=False)
    reference_type = Column(String(48), nullable=True)
    reference_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class EscrowHold(Base):
    __tablename__ = "escrow_holds"

    id = Column(Integer, primary_key=True, index=True)
    payer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    payee_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    amount = Column(Float, nullable=False)
    purpose = Column(String(160), nullable=False)
    reference_type = Column(String(48), nullable=False)  # rental, tutoring
    reference_id = Column(Integer, nullable=True)
    status = Column(String(32), default="held", nullable=False)  # held, released, refunded, split_arbitrated
    created_at = Column(DateTime, default=utcnow, nullable=False)
    settled_at = Column(DateTime, nullable=True)


class Announcement(Base):
    __tablename__ = "announcements"

    id = Column(Integer, primary_key=True, index=True)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(180), nullable=False)
    body = Column(Text, nullable=False)
    target_role = Column(String(32), default="all", nullable=False)
    target_department = Column(String(80), default="all", nullable=False)
    priority = Column(String(24), default="normal", nullable=False)  # normal, high, urgent
    created_at = Column(DateTime, default=utcnow, nullable=False)


class SafetyReport(Base):
    __tablename__ = "safety_reports"

    id = Column(Integer, primary_key=True, index=True)
    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_anonymous = Column(Boolean, default=False, nullable=False)
    category = Column(String(48), nullable=False)
    location = Column(String(160), nullable=False)
    description = Column(Text, nullable=False)
    status = Column(String(24), default="open", nullable=False)  # open, investigating, resolved
    admin_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class ClubProposal(Base):
    __tablename__ = "club_proposals"

    id = Column(Integer, primary_key=True, index=True)
    proposer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    club_name = Column(String(120), nullable=False)
    event_title = Column(String(180), nullable=False)
    description = Column(Text, nullable=False)
    proposed_date = Column(String(20), nullable=False)
    budget_requested = Column(Float, default=0.0, nullable=False)
    expected_attendees = Column(Integer, default=50, nullable=False)
    status = Column(String(32), default="pending", nullable=False)  # pending, approved, rejected, revision_requested
    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    review_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    actor_role = Column(String(32), default="system", nullable=False)
    action = Column(String(80), nullable=False)
    resource_type = Column(String(64), nullable=False)
    resource_id = Column(String(64), nullable=True)
    details_json = Column(Text, default="{}", nullable=False)
    prev_hash = Column(String(64), nullable=False)
    entry_hash = Column(String(64), nullable=False, unique=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
