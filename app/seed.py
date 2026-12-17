"""Realistic seed data for CampusSphere (IDEA 1) across all 7 modules."""
from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.models import (
    Announcement,
    ClubProposal,
    ConsultationSlot,
    DriverShift,
    EquipmentAsset,
    Exam,
    Facility,
    FacilityReservation,
    MaintenanceReport,
    QuestionBankItem,
    RentalItem,
    ShuttleRoute,
    ShuttleVehicle,
    TimetableEntry,
    TransitAlert,
    TutorProfile,
    TutorSlot,
    User,
    utcnow,
)
from app.services.audit_service import record_audit
from app.services.ledger_service import get_or_create_user_wallet
from app.services.trust_service import recalculate_trust_score


def seed_database(db: Session) -> None:
    if db.query(User).count() > 0:
        return

    # 1. Users (all 5 roles represented)
    admin = User(
        full_name="Dr. Syed MD. Habibul Bashar",
        email="admin@university.edu",
        password_hash=hash_password("admin123"),
        role="admin",
        department="Campus Administration",
        institutional_id="ADM-0001",
        email_verified=True,
        id_verification_status="verified",
        completed_transactions=12,
    )
    faculty = User(
        full_name="Prof. Nazifa Islam Mouly",
        email="faculty@university.edu",
        password_hash=hash_password("faculty123"),
        role="faculty",
        department="Computer Science",
        institutional_id="FAC-1042",
        email_verified=True,
        id_verification_status="verified",
        completed_transactions=8,
    )
    tutor_user = User(
        full_name="Farzana Rahman Prity",
        email="tutor@university.edu",
        password_hash=hash_password("tutor123"),
        role="tutor",
        department="Computer Science",
        institutional_id="STU-2101",
        email_verified=True,
        id_verification_status="verified",
        completed_transactions=15,
    )
    student = User(
        full_name="Dilsad Reza Ornob",
        email="student@university.edu",
        password_hash=hash_password("student123"),
        role="student",
        department="Computer Science",
        institutional_id="STU-2205",
        email_verified=True,
        id_verification_status="pending",
        id_document_ref="ID_CARD_STU2205.png",
        completed_transactions=4,
    )
    driver = User(
        full_name="Kamrul Hasan",
        email="driver@university.edu",
        password_hash=hash_password("driver123"),
        role="driver",
        department="Campus Fleet Operations",
        institutional_id="DRV-309",
        email_verified=True,
        id_verification_status="verified",
        completed_transactions=20,
    )
    db.add_all([admin, faculty, tutor_user, student, driver])
    db.flush()

    for u in (admin, faculty, tutor_user, student, driver):
        recalculate_trust_score(db, u)
        get_or_create_user_wallet(db, u.id, initial_grant=500.0)

    # 2. P2P Rental Items (#6, #7, #8)
    items = [
        RentalItem(
            owner_id=tutor_user.id,
            title="Introduction to Algorithms (CLRS 4th Ed.)",
            category="textbook",
            course_code="CSE221",
            description="Clean hardcover textbook with zero annotations.",
            total_stock=3,
            available_stock=3,
            daily_rate=4.0,
            security_deposit=25.0,
            condition_grade="Like New",
        ),
        RentalItem(
            owner_id=student.id,
            title="Casio fx-991EX ClassWiz Scientific Calculator",
            category="calculator",
            course_code="MAT120",
            description="Exam-approved scientific calculator with protective slide cover.",
            total_stock=2,
            available_stock=2,
            daily_rate=3.0,
            security_deposit=15.0,
            condition_grade="Excellent",
        ),
        RentalItem(
            owner_id=tutor_user.id,
            title="Arduino Uno R3 + Sensor Starter Kit",
            category="lab_gear",
            course_code="CSE360",
            description="Complete microcontroller lab kit with breadboard, ultrasonic & OLED modules.",
            total_stock=2,
            available_stock=2,
            daily_rate=8.0,
            security_deposit=40.0,
            condition_grade="Good",
        ),
        RentalItem(
            owner_id=faculty.id,
            title="USB-C Logic Analyzer (8-Channel, 24MHz)",
            category="electronics",
            course_code="EEE204",
            description="Compact digital signal analyzer for embedded systems labs.",
            total_stock=4,
            available_stock=4,
            daily_rate=6.0,
            security_deposit=30.0,
            condition_grade="Like New",
        ),
    ]
    db.add_all(items)

    # 3. Peer Tutoring Profile & Availability Slots (#16, #17, #18)
    tp = TutorProfile(
        user_id=tutor_user.id,
        bio="Dean's List CS Senior specializing in Algorithms, DBMS, and System Design. 15+ successful peer sessions.",
        subjects_json=json.dumps(["Algorithms", "Data Structures", "Database Systems", "Software Engineering"]),
        course_codes_json=json.dumps(["CSE220", "CSE221", "CSE370", "CSE470"]),
        hourly_rate=18.0,
        avg_rating=4.9,
        total_reviews=11,
    )
    db.add(tp)
    db.flush()
    db.add_all(
        [
            TutorSlot(tutor_id=tp.id, day_of_week="Sun", start_time="14:00", end_time="15:00"),
            TutorSlot(tutor_id=tp.id, day_of_week="Tue", start_time="16:00", end_time="17:00"),
            TutorSlot(tutor_id=tp.id, day_of_week="Thu", start_time="11:00", end_time="12:00"),
        ]
    )

    # 4. Question Bank & Pre-Built Exam (#21, #22)
    q1 = QuestionBankItem(
        creator_id=faculty.id,
        course_code="CSE470",
        topic="Software Architecture",
        learning_outcome="LO1",
        difficulty="easy",
        question_type="mcq",
        prompt="Which architectural pattern separates data access, business logic, and presentation into distinct layers?",
        options_json=json.dumps(["Layered Architecture", "Monolithic Script", "Busy-Wait Loop", "Flat File Store"]),
        correct_answer_json=json.dumps("Layered Architecture"),
        max_points=10.0,
    )
    q2 = QuestionBankItem(
        creator_id=faculty.id,
        course_code="CSE470",
        topic="Security & Access Control",
        learning_outcome="LO2",
        difficulty="medium",
        question_type="multi_select",
        prompt="Select ALL mechanisms that strengthen web application access control and auditability:",
        options_json=json.dumps([
            "Role-Based Access Control (RBAC)",
            "Cryptographic Hash-Chained Audit Logs",
            "Storing Plaintext Passwords",
            "JWT Expiration & Signature Verification",
        ]),
        correct_answer_json=json.dumps([
            "Role-Based Access Control (RBAC)",
            "Cryptographic Hash-Chained Audit Logs",
            "JWT Expiration & Signature Verification",
        ]),
        max_points=15.0,
    )
    q3 = QuestionBankItem(
        creator_id=faculty.id,
        course_code="CSE470",
        topic="Distributed Transactions & Escrow",
        learning_outcome="LO3",
        difficulty="hard",
        question_type="short_answer",
        prompt="Explain how a double-entry ledger combined with an escrow hold protects peer-to-peer campus rentals against fraud or damage disputes.",
        options_json="[]",
        correct_answer_json=json.dumps(
            "Double-entry accounting ensures every debit has a matching credit so tokens are never created or lost. "
            "An escrow hold locks the borrower's security deposit in a neutral pool until return inspection passes, "
            "enabling automated release or administrative arbitration during damage disputes."
        ),
        rubric_keywords_json=json.dumps(["debit", "credit", "escrow", "deposit", "inspection", "arbitration", "dispute"]),
        max_points=25.0,
    )
    db.add_all([q1, q2, q3])
    db.flush()

    exam = Exam(
        creator_id=faculty.id,
        title="CSE470 Midterm: Smart Campus Software Engineering",
        course_code="CSE470",
        duration_minutes=30,
        rules_json=json.dumps({"difficulty_quotas": {"easy": 1, "medium": 1, "hard": 1}}),
        question_ids_json=json.dumps([q1.id, q2.id, q3.id]),
        shuffle_questions=True,
        shuffle_options=True,
        is_published=True,
    )
    db.add(exam)

    # 5. Facilities, Reservations, Consultations, Equipment, Maintenance (#32-#40)
    f1 = Facility(name="Main Auditorium", code="AUD-01", building="Academic Block A", facility_type="auditorium", capacity=200, rows=10, cols=20, has_projector=True, has_av=True)
    f2 = Facility(name="Software Engineering Lab", code="LAB-402", building="Innovation Tower", facility_type="lab", capacity=36, rows=6, cols=6, has_projector=True, has_av=True)
    f3 = Facility(name="Smart Classroom 305", code="CLS-305", building="Academic Block B", facility_type="classroom", capacity=48, rows=6, cols=8, has_projector=True, has_av=False)
    f4 = Facility(name="Robotics & IoT Lab", code="LAB-210", building="Engineering Annex", facility_type="lab", capacity=24, rows=4, cols=6, has_projector=True, has_av=True)
    db.add_all([f1, f2, f3, f4])
    db.flush()

    now = utcnow()
    db.add_all(
        [
            FacilityReservation(
                facility_id=f1.id,
                user_id=faculty.id,
                title="Annual Smart Campus Hackathon Kickoff",
                purpose="event",
                start_time=now + timedelta(hours=2),
                end_time=now + timedelta(hours=4),
                status="confirmed",
            ),
            FacilityReservation(
                facility_id=f2.id,
                user_id=faculty.id,
                title="CSE470 Sprint Review Workshop",
                purpose="academic",
                start_time=now + timedelta(days=1, hours=1),
                end_time=now + timedelta(days=1, hours=3),
                status="confirmed",
            ),
            TimetableEntry(
                course_code="CSE470",
                course_title="Software Engineering",
                instructor_name="Prof. Nazifa Islam Mouly",
                facility_id=f3.id,
                entry_type="class",
                day_of_week="Sun",
                start_time="10:15",
                end_time="11:45",
                student_count=42,
            ),
            ConsultationSlot(
                faculty_id=faculty.id,
                day_date="2026-12-15",
                start_time="11:00",
                end_time="11:30",
                location="Room 7B-14",
                status="open",
            ),
            ConsultationSlot(
                faculty_id=faculty.id,
                day_date="2026-12-16",
                start_time="14:30",
                end_time="15:00",
                location="Room 7B-14",
                status="open",
            ),
            EquipmentAsset(name="Epson 4K Laser Projector", asset_tag="AV-PROJ-01", category="av", total_qty=3, available_qty=3, daily_late_fee=10.0),
            EquipmentAsset(name="Sony Alpha Mirrorless Camera Kit", asset_tag="AV-CAM-07", category="camera", total_qty=2, available_qty=2, daily_late_fee=12.0),
            EquipmentAsset(name="Shure Wireless Lapel Mic Set", asset_tag="AV-MIC-12", category="audio", total_qty=5, available_qty=5, daily_late_fee=5.0),
            MaintenanceReport(
                facility_id=f3.id,
                reporter_id=student.id,
                title="HDMI wall port loose on podium",
                description="Projector flickers when laptops connect via the podium HDMI cable.",
                severity="medium",
                status="open",
            ),
        ]
    )

    # 6. Campus Transit & Fleet Operations (#41-#46)
    r1 = ShuttleRoute(
        name="North Campus Express Loop",
        code="SH-NORTH",
        stops_json=json.dumps([
            {"name": "Main Gate Plaza", "lat": 23.7808, "lng": 90.4071},
            {"name": "Central Library", "lat": 23.7832, "lng": 90.4095},
            {"name": "Innovation Tower", "lat": 23.7860, "lng": 90.4122},
            {"name": "North Student Dorms", "lat": 23.7895, "lng": 90.4148},
        ]),
        timetable_json=json.dumps(["08:00", "08:30", "09:00", "10:00", "12:00", "14:00", "16:30", "18:00"]),
    )
    r2 = ShuttleRoute(
        name="South Metro & Stadium Connector",
        code="SH-SOUTH",
        stops_json=json.dumps([
            {"name": "Main Gate Plaza", "lat": 23.7808, "lng": 90.4071},
            {"name": "Medical Center", "lat": 23.7775, "lng": 90.4050},
            {"name": "Sports Complex", "lat": 23.7740, "lng": 90.4020},
            {"name": "Metro Rail Station", "lat": 23.7705, "lng": 90.3990},
        ]),
        timetable_json=json.dumps(["07:45", "08:15", "09:15", "11:15", "13:15", "15:15", "17:30"]),
    )
    db.add_all([r1, r2])
    db.flush()

    v1 = ShuttleVehicle(
        plate_number="DHAKA-CS-101",
        route_id=r1.id,
        capacity=40,
        current_occupancy=24,
        current_lat=23.7819,
        current_lng=90.4083,
        speed_kmh=24.0,
        next_stop_index=1,
        status="on_route",
    )
    v2 = ShuttleVehicle(
        plate_number="DHAKA-CS-204",
        route_id=r2.id,
        capacity=35,
        current_occupancy=31,
        current_lat=23.7760,
        current_lng=90.4038,
        speed_kmh=18.0,
        next_stop_index=2,
        status="delayed",
    )
    db.add_all([v1, v2])
    db.flush()

    db.add_all(
        [
            DriverShift(
                driver_id=driver.id,
                vehicle_id=v1.id,
                route_id=r1.id,
                shift_date="2026-12-13",
                start_time="08:00",
                end_time="16:00",
                status="active",
            ),
            TransitAlert(
                route_id=r2.id,
                vehicle_id=v2.id,
                created_by=driver.id,
                alert_type="delay",
                severity="warning",
                message="Heavy traffic near Sports Complex roundabout — expect 6 min delay.",
                delay_minutes=6,
                is_active=True,
            ),
        ]
    )

    # 7. Governance, Announcements & Club Proposals (#51, #53, #55)
    db.add_all(
        [
            Announcement(
                author_id=admin.id,
                title="Welcome to CampusSphere Fall 2026 Digital Campus",
                body="All students receive 500 CampusTokens for P2P textbook rentals and micro-tutoring. Verify your Digital ID for Platinum Trust Tier.",
                target_role="all",
                target_department="all",
                priority="high",
            ),
            Announcement(
                author_id=faculty.id,
                title="CSE470 Midterm Online Assessment Window Open",
                body="The timed assessment includes auto-save recovery and anti-cheat tab monitoring. Please ensure stable connectivity.",
                target_role="student",
                target_department="Computer Science",
                priority="urgent",
            ),
            ClubProposal(
                proposer_id=student.id,
                club_name="Robotics & AI Society",
                event_title="Autonomous Drone & Edge-AI Showcase",
                description="Inter-university robotics demo featuring live telemetry and student hardware booths.",
                proposed_date="2026-12-22",
                budget_requested=1200.0,
                expected_attendees=180,
                status="pending",
            ),
        ]
    )

    record_audit(
        db,
        actor_id=admin.id,
        actor_role="admin",
        action="SYSTEM_INITIALIZED",
        resource_type="platform",
        resource_id="CampusSphere-v1",
        details={"modules": 7, "features_enabled": 56},
    )
    db.commit()
