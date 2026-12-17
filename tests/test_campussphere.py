"""End-to-end integration test suite covering all 7 modules (56 features) of CampusSphere."""
from __future__ import annotations

import io
import os
import tempfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from PIL import Image

# Use an isolated temp SQLite database for tests
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db.name}"

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _make_png_bytes(color: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_health_and_spa(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["features_implemented"] == 56
    assert client.get("/").status_code == 200


def test_module1_identity_rbac_trust_and_suspension(client: TestClient):
    # #1 Institutional email domain restriction rejects external gmail
    bad = client.post(
        "/api/auth/register",
        json={"full_name": "Outsider", "email": "outsider@gmail.com", "password": "password123"},
    )
    assert bad.status_code == 400

    # #1 Institutional email accepted + verification code works
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Nadia Karim",
            "email": "nadia@university.edu",
            "password": "password123",
            "role": "student",
        },
    )
    assert reg.status_code == 201
    user_id = reg.json()["user"]["id"]
    code = reg.json()["verification_code_demo"]
    user_hdrs = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ver = client.post("/api/auth/verify-email", json={"email": "nadia@university.edu", "code": code})
    assert ver.status_code == 200

    # #2 Digital ID credential submission & admin verification
    sub = client.post(
        "/api/auth/digital-id/submit",
        headers=user_hdrs,
        json={"institutional_id": "STU-9991", "id_document_ref": "id_nadia.png"},
    )
    assert sub.status_code == 200

    admin_hdrs = _login(client, "admin@university.edu", "admin123")
    rev = client.post(
        f"/api/auth/digital-id/{user_id}/review",
        headers=admin_hdrs,
        json={"decision": "verified", "notes": "ID matches registrar"},
    )
    assert rev.status_code == 200
    assert rev.json()["id_verification_status"] == "verified"

    # #3 RBAC matrix & permission enforcement
    assert client.get("/api/auth/rbac-matrix").status_code == 200
    forbidden = client.post(
        f"/api/auth/users/{user_id}/suspend",
        headers=user_hdrs,
        json={"suspend": True, "reason": "Unauthorized attempt"},
    )
    assert forbidden.status_code == 403

    # #4 Trust score & #5 Flag / Suspend / Reinstate
    t_before = client.get(f"/api/auth/users/{user_id}/trust").json()["trust_score"]
    flag = client.post(
        f"/api/auth/users/{user_id}/flag",
        headers=admin_hdrs,
        json={"reason": "Late textbook return", "severity": "low"},
    )
    assert flag.status_code == 200
    assert flag.json()["trust_score"] < t_before

    susp = client.post(
        f"/api/auth/users/{user_id}/suspend",
        headers=admin_hdrs,
        json={"suspend": True, "reason": "Temporary hold"},
    )
    assert susp.status_code == 200 and susp.json()["is_suspended"] is True
    assert client.get("/api/auth/me", headers=user_hdrs).status_code == 403

    # Reinstate
    client.post(f"/api/auth/users/{user_id}/suspend", headers=admin_hdrs, json={"suspend": False, "reason": "Cleared"})
    assert client.get("/api/auth/me", headers=user_hdrs).status_code == 200


def test_module2_p2p_rentals_photo_hash_pin_escrow_and_dispute(client: TestClient):
    student_hdrs = _login(client, "student@university.edu", "student123")
    admin_hdrs = _login(client, "admin@university.edu", "admin123")

    # #6 Catalog & #8 Fee calculator
    items = client.get("/api/rentals/items").json()
    assert len(items) >= 3
    item_id = items[0]["id"]

    fee = client.post(
        "/api/rentals/calculate-fee",
        json={"item_id": item_id, "start_date": "2026-12-14", "end_date": "2026-12-21", "quantity": 1},
    )
    assert fee.status_code == 200
    assert fee.json()["multi_day_discount"] > 0

    # #13 Calendar booking + #12 PIN + #14 Escrow hold
    bk = client.post(
        "/api/rentals/bookings",
        headers=student_hdrs,
        json={"item_id": item_id, "start_date": "2026-12-14", "end_date": "2026-12-16", "quantity": 1},
    )
    assert bk.status_code == 201
    booking_id = bk.json()["booking_id"]
    pin = bk.json()["handover_pin"]

    assert client.get(f"/api/rentals/items/{item_id}/calendar").status_code == 200

    # #12 Wrong PIN rejected, correct PIN activates rental
    assert client.post(f"/api/rentals/bookings/{booking_id}/verify-pin", headers=student_hdrs, json={"pin": "0000"}).status_code == 400
    ok_pin = client.post(f"/api/rentals/bookings/{booking_id}/verify-pin", headers=student_hdrs, json={"pin": pin})
    assert ok_pin.status_code == 200 and ok_pin.json()["status"] == "active"

    # #9 Pre-rental & #10/#11 Post-rental inspection with perceptual photo hashing
    png = _make_png_bytes((40, 120, 200))
    pre = client.post(
        f"/api/rentals/bookings/{booking_id}/inspect",
        headers=student_hdrs,
        data={"stage": "pre_rental", "notes": "Mint condition"},
        files={"photo": ("pre.png", png, "image/png")},
    )
    assert pre.status_code == 200 and pre.json()["sha256_hash"]

    post = client.post(
        f"/api/rentals/bookings/{booking_id}/inspect",
        headers=student_hdrs,
        data={"stage": "post_rental", "notes": "Returned intact"},
        files={"photo": ("post.png", png, "image/png")},
    )
    assert post.status_code == 200
    assert post.json()["condition_match_score"] == 100.0

    # #14 Return & release deposit
    ret = client.post(f"/api/rentals/bookings/{booking_id}/return", headers=student_hdrs)
    assert ret.status_code == 200 and ret.json()["escrow_status"] == "refunded"

    # #15 & #50 Dispute + Admin Escrow Split Arbitration
    bk2 = client.post(
        "/api/rentals/bookings",
        headers=student_hdrs,
        json={"item_id": item_id, "start_date": "2026-12-18", "end_date": "2026-12-19", "quantity": 1},
    ).json()
    disp = client.post(
        f"/api/rentals/bookings/{bk2['booking_id']}/dispute",
        headers=student_hdrs,
        json={"reason": "Bent cover on return", "damage_assessment": "Minor crease", "claimed_deduction": 10.0},
    )
    assert disp.status_code == 201
    dep = bk2["security_deposit_held"]
    arb = client.post(
        f"/api/rentals/disputes/{disp.json()['dispute_id']}/arbitrate",
        headers=admin_hdrs,
        json={
            "resolution": "split",
            "refund_to_borrower": round(dep - 10.0, 2),
            "payout_to_owner": 10.0,
            "resolution_notes": "Fair partial deduction for crease",
        },
    )
    assert arb.status_code == 200 and arb.json()["status"] == "resolved_split"


def test_module3_peer_tutoring_matching_booking_and_rating(client: TestClient):
    student_hdrs = _login(client, "student@university.edu", "student123")
    tutor_hdrs = _login(client, "tutor@university.edu", "tutor123")

    # #16-#18 Match tutors by course code
    tutors = client.get("/api/tutoring/tutors?course_code=CSE221").json()
    assert len(tutors) >= 1
    tutor = tutors[0]
    free_slot = next(s for s in tutor["slots"] if not s["is_booked"])

    # #19 Book, confirm, complete session
    sess = client.post(
        "/api/tutoring/sessions",
        headers=student_hdrs,
        json={
            "tutor_id": tutor["id"],
            "slot_id": free_slot["id"],
            "course_code": "CSE221",
            "topic": "Dynamic Programming & Memoization",
            "session_date": "2026-12-17",
        },
    )
    assert sess.status_code == 201
    sid = sess.json()["session_id"]

    assert client.post(f"/api/tutoring/sessions/{sid}/confirm", headers=tutor_hdrs).status_code == 200
    assert client.post(f"/api/tutoring/sessions/{sid}/complete", headers=tutor_hdrs).status_code == 200

    # #20 Review & rating update
    rev = client.post(
        f"/api/tutoring/sessions/{sid}/review",
        headers=student_hdrs,
        json={"rating": 5, "feedback": "Crystal clear explanations!"},
    )
    assert rev.status_code == 201


def test_module4_examination_engine_full_lifecycle(client: TestClient):
    faculty_hdrs = _login(client, "faculty@university.edu", "faculty123")
    student_hdrs = _login(client, "student@university.edu", "student123")

    # #21 Question bank & #22 Rule-based exam build
    exams = client.get("/api/exams").json()
    assert len(exams) >= 1
    exam_id = exams[0]["id"]

    # #23 Start timed exam & #24 Resume connectivity recovery
    s1 = client.post(f"/api/exams/{exam_id}/start", headers=student_hdrs).json()
    s1_resume = client.post(f"/api/exams/{exam_id}/start", headers=student_hdrs).json()
    assert s1_resume["resumed"] is True and s1_resume["reconnect_count"] >= 1

    # Build answers for all questions
    answers = {}
    for q in s1["questions"]:
        if q["question_type"] == "mcq":
            answers[str(q["id"])] = "Layered Architecture"
        elif q["question_type"] == "multi_select":
            answers[str(q["id"])] = [
                "Role-Based Access Control (RBAC)",
                "Cryptographic Hash-Chained Audit Logs",
            ]
        else:
            answers[str(q["id"])] = (
                "A double-entry ledger records matching debit and credit entries while an escrow hold locks "
                "the security deposit until post-rental inspection or administrative dispute arbitration."
            )

    # #23 Auto-save & #28 Anti-cheat tab switch detection
    assert client.put(f"/api/exams/sessions/{s1['session_id']}/autosave", headers=student_hdrs, json={"answers": answers}).status_code == 200
    ac = client.post(
        f"/api/exams/sessions/{s1['session_id']}/anti-cheat",
        headers=student_hdrs,
        json={"event_type": "tab_switch", "details": "Test switch"},
    )
    assert ac.status_code == 200 and ac.json()["tab_switch_count"] == 1

    # #25 Objective partial credit + #26 AI subjective grading + #29 Plagiarism similarity
    sub = client.post(f"/api/exams/sessions/{s1['session_id']}/submit", headers=student_hdrs)
    assert sub.status_code == 200
    assert sub.json()["objective_score"] > 0
    assert sub.json()["subjective_score"] > 0

    # #27 Instructor override
    ov = client.post(
        f"/api/exams/sessions/{s1['session_id']}/override",
        headers=faculty_hdrs,
        json={"score_delta": 2.0, "reason": "Bonus for clear escrow terminology"},
    )
    assert ov.status_code == 200

    # #30 Student weakness analytics
    me_id = client.get("/api/auth/me", headers=student_hdrs).json()["user"]["id"]
    analytics = client.get(f"/api/exams/analytics/student/{me_id}", headers=student_hdrs)
    assert analytics.status_code == 200 and analytics.json()["graded_exams"] >= 1

    # #31 Regrade request workflow
    rg = client.post(
        f"/api/exams/sessions/{s1['session_id']}/regrade-request",
        headers=student_hdrs,
        json={"reason": "Please review partial credit on multi-select"},
    )
    assert rg.status_code == 201
    rv = client.post(
        f"/api/exams/regrade-requests/{rg.json()['request_id']}/review",
        headers=faculty_hdrs,
        json={"decision": "approved", "adjusted_delta": 1.0, "instructor_notes": "Fair point"},
    )
    assert rv.status_code == 200 and rv.json()["status"] == "approved"


def test_module5_facilities_conflict_timetable_seatplan_qr_equipment(client: TestClient):
    faculty_hdrs = _login(client, "faculty@university.edu", "faculty123")
    student_hdrs = _login(client, "student@university.edu", "student123")

    # #32 Directory & #33 Double-booking conflict detection
    facs = client.get("/api/facilities").json()
    fac_id = facs[0]["id"]
    t0 = (datetime.now(timezone.utc) + timedelta(days=5)).replace(minute=0, second=0, microsecond=0)
    t1 = t0 + timedelta(hours=2)

    r1 = client.post(
        "/api/facilities/reservations",
        headers=faculty_hdrs,
        json={"facility_id": fac_id, "title": "Seminar A", "start_time": t0.isoformat(), "end_time": t1.isoformat()},
    )
    assert r1.status_code == 201
    r_conflict = client.post(
        "/api/facilities/reservations",
        headers=faculty_hdrs,
        json={"facility_id": fac_id, "title": "Overlapping Seminar", "start_time": (t0 + timedelta(minutes=30)).isoformat(), "end_time": (t1 + timedelta(minutes=30)).isoformat()},
    )
    assert r_conflict.status_code == 409

    # #34 Automatic timetable generator
    tt = client.post(
        "/api/facilities/timetable/generate",
        headers=faculty_hdrs,
        json={
            "entry_type": "class",
            "batch_label": "Spring-2027",
            "courses": [
                {"course_code": "CSE331", "course_title": "Automata", "instructor_name": "Dr. A", "student_count": 35},
                {"course_code": "CSE370", "course_title": "Databases", "instructor_name": "Dr. A", "student_count": 40},
            ],
        },
    )
    assert tt.status_code == 201 and tt.json()["generated_count"] == 2

    # #35 Exam seat plan generator
    sp = client.post(
        "/api/facilities/seat-plans/generate",
        headers=faculty_hdrs,
        json={"exam_title": "Midterm", "course_code": "CSE470", "facility_id": fac_id, "student_ids": ["S1", "S2", "S3", "S4"], "anti_cheat_spacing": True},
    )
    assert sp.status_code == 201 and sp.json()["total_assigned"] == 4

    # #36 QR attendance generation & check-in
    qr = client.post(
        "/api/facilities/attendance/sessions",
        headers=faculty_hdrs,
        json={"title": "Lecture 10", "course_code": "CSE470", "facility_id": fac_id},
    )
    assert qr.status_code == 201 and qr.json()["qr_image_base64"].startswith("data:image/png;base64,")
    chk = client.post("/api/facilities/attendance/check-in", headers=student_hdrs, json={"qr_token": qr.json()["qr_token"]})
    assert chk.status_code == 200

    # #37 Consultation booking
    slots = client.get("/api/facilities/consultations").json()
    open_slot = next(s for s in slots if s["status"] == "open")
    assert client.post(f"/api/facilities/consultations/{open_slot['id']}/book", headers=student_hdrs, json={"topic": "Project architecture review"}).status_code == 200

    # #38 Equipment lending & #39 Overdue late fee calculation
    eq = client.get("/api/facilities/equipment").json()["assets"][0]
    loan = client.post("/api/facilities/equipment/checkout", headers=student_hdrs, json={"asset_id": eq["id"], "due_days": 2})
    assert loan.status_code == 201
    ret = client.post(f"/api/facilities/equipment/loans/{loan.json()['loan_id']}/return", headers=student_hdrs, json={"simulated_overdue_days": 5})
    assert ret.status_code == 200 and ret.json()["late_fee_calculated"] > 0

    # #40 Maintenance report
    mr = client.post(
        "/api/facilities/maintenance",
        headers=student_hdrs,
        json={"facility_id": fac_id, "title": "AC rattling", "description": "Loud fan noise in corner unit", "severity": "low"},
    )
    assert mr.status_code == 201


def test_module6_transit_gps_occupancy_eta_shifts_alerts(client: TestClient):
    driver_hdrs = _login(client, "driver@university.edu", "driver123")
    admin_hdrs = _login(client, "admin@university.edu", "admin123")

    # #41 Routes & #42-#44 Vehicles with GPS, occupancy, and ETA
    routes = client.get("/api/transit/routes").json()
    vehicles = client.get("/api/transit/vehicles").json()
    assert len(routes) >= 2 and len(vehicles) >= 2
    assert len(vehicles[0]["stop_etas"]) >= 3

    # Update GPS telemetry & occupancy
    tel = client.post(
        f"/api/transit/vehicles/{vehicles[0]['id']}/telemetry",
        headers=driver_hdrs,
        json={"lat": 23.7840, "lng": 90.4100, "speed_kmh": 28.0, "current_occupancy": 29, "next_stop_index": 2, "status": "on_route"},
    )
    assert tel.status_code == 200 and tel.json()["current_occupancy"] == 29

    # #45 Driver shift assignment & #46 Emergency/delay alert
    driver_id = client.get("/api/auth/me", headers=driver_hdrs).json()["user"]["id"]
    sh = client.post(
        "/api/transit/shifts",
        headers=admin_hdrs,
        json={"driver_id": driver_id, "vehicle_id": vehicles[0]["id"], "route_id": routes[0]["id"], "shift_date": "2026-12-14", "start_time": "08:00", "end_time": "16:00"},
    )
    assert sh.status_code == 201

    al = client.post(
        "/api/transit/alerts",
        headers=driver_hdrs,
        json={"route_id": routes[0]["id"], "vehicle_id": vehicles[0]["id"], "alert_type": "delay", "severity": "warning", "message": "Gate construction traffic", "delay_minutes": 5},
    )
    assert al.status_code == 201


def test_module7_governance_messaging_ledger_audit_and_pdf(client: TestClient):
    admin_hdrs = _login(client, "admin@university.edu", "admin123")
    student_hdrs = _login(client, "student@university.edu", "student123")

    # #47 Booking-linked messaging
    msg = client.post(
        "/api/governance/messages",
        headers=student_hdrs,
        json={"booking_type": "rental", "booking_id": 1, "content": "Meeting at Central Library lobby at 3pm."},
    )
    assert msg.status_code == 201

    # #48 Double-entry ledger & transfer
    admin_id = client.get("/api/auth/me", headers=admin_hdrs).json()["user"]["id"]
    tx = client.post(
        "/api/governance/ledger/transfer",
        headers=student_hdrs,
        json={"to_user_id": admin_id, "amount": 5.0, "memo": "Club event ticket"},
    )
    assert tx.status_code == 201

    # #51 Announcements, #52 Anonymous safety report, #53 Club proposal approval
    ann = client.post(
        "/api/governance/announcements",
        headers=admin_hdrs,
        json={"title": "Exam Week Library Hours", "body": "Library open 24/7 during finals.", "target_role": "all", "priority": "high"},
    )
    assert ann.status_code == 201

    sr = client.post(
        "/api/governance/safety-reports",
        headers=student_hdrs,
        json={"is_anonymous": True, "category": "hazard", "location": "Block B Stairwell", "description": "Flickering hallway light"},
    )
    assert sr.status_code == 201 and sr.json()["is_anonymous"] is True

    prop = client.post(
        "/api/governance/club-proposals",
        headers=student_hdrs,
        json={"club_name": "CyberSec Club", "event_title": "Campus CTF 2026", "description": "Capture the flag tournament", "proposed_date": "2026-12-28", "budget_requested": 400.0, "expected_attendees": 100},
    )
    assert prop.status_code == 201
    rev = client.post(
        f"/api/governance/club-proposals/{prop.json()['proposal_id']}/review",
        headers=admin_hdrs,
        json={"decision": "approved", "review_notes": "Approved with lab access"},
    )
    assert rev.status_code == 200 and rev.json()["status"] == "approved"

    # #54 Executive analytics & #55 Immutable SHA-256 audit chain integrity
    exec_stats = client.get("/api/governance/analytics/executive")
    assert exec_stats.status_code == 200 and exec_stats.json()["kpis"]["audit_chain_valid"] is True

    audit = client.get("/api/governance/audit-logs", headers=admin_hdrs)
    assert audit.status_code == 200 and audit.json()["chain_integrity"]["valid"] is True

    # #56 Semester Activity PDF Summary Report Exporter
    pdf = client.get("/api/governance/reports/semester-pdf?semester=Fall%202026")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content[:4] == b"%PDF"
