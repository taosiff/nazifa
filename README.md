# CampusSphere — Smart Campus Logistics, Academic & Student Services Platform (IDEA 1)

A production-structured full-stack Python (**FastAPI + SQLAlchemy 2.0 + SQLite + ReportLab + QRCode + Pillow**) implementation of **IDEA 1: CampusSphere** from `Final Project Proposal (2).pdf`, covering **all 56 features across 7 integrated domain modules** with an interactive web dashboard and an automated end-to-end `pytest` verification suite.

---

## Quick Start (Windows / PowerShell)

```powershell
# 1. Activate the virtual environment
.\venv\Scripts\Activate.ps1

# 2. Run the application
python run.py
```

Then open:
- **Interactive CampusSphere Dashboard**: http://127.0.0.1:8000
- **Interactive OpenAPI / Swagger Docs**: http://127.0.0.1:8000/docs
- **Download Semester Activity PDF Report (#56)**: http://127.0.0.1:8000/api/governance/reports/semester-pdf

### Demo Accounts (Pre-Seeded)
| Role | Email | Password |
|---|---|---|
| **Admin** | `admin@university.edu` | `admin123` |
| **Faculty** | `faculty@university.edu` | `faculty123` |
| **Tutor** | `tutor@university.edu` | `tutor123` |
| **Student** | `student@university.edu` | `student123` |
| **Driver** | `driver@university.edu` | `driver123` |

---

## Architecture

```text
├── app/
│   ├── core/
│   │   ├── config.py          # App config, allowed institutional domains, constants
│   │   ├── database.py        # SQLAlchemy 2.0 engine & session lifecycle
│   │   └── security.py        # PBKDF2-SHA256 hashing, JWT auth, RBAC Permission Matrix (#1, #3)
│   ├── models/
│   │   └── models.py          # Normalized ORM models for all 7 modules (27 tables)
│   ├── services/
│   │   ├── audit_service.py       # Immutable SHA-256 hash-chained audit logger (#55)
│   │   ├── exam_service.py        # Rule builder, auto-grader, AI essay eval, plagiarism, analytics (#22, #25, #26, #29, #30)
│   │   ├── ledger_service.py      # Double-entry token ledger & automated escrow engine (#14, #48, #49, #50)
│   │   ├── pdf_service.py         # ReportLab Semester Activity PDF exporter (#56)
│   │   ├── photo_hash_service.py  # SHA-256 + 64-bit perceptual dHash pipeline (#11)
│   │   ├── qr_service.py          # Real QR-code PNG/base64 generator (#36)
│   │   ├── scheduling_service.py  # Conflict detector, auto timetable & anti-cheat seat plan (#33, #34, #35)
│   │   ├── transit_service.py     # Haversine GPS distance & stop-by-stop ETA engine (#44)
│   │   └── trust_service.py       # Dynamic reputation & trust rating engine (#4)
│   ├── routers/
│   │   ├── auth.py            # Module 1 (#1–5)
│   │   ├── rentals.py         # Module 2 (#6–15)
│   │   ├── tutoring.py        # Module 3 (#16–20)
│   │   ├── exams.py           # Module 4 (#21–31)
│   │   ├── facilities.py      # Module 5 (#32–40)
│   │   ├── transit.py         # Module 6 (#41–46)
│   │   └── governance.py      # Module 7 (#47–56)
│   ├── static/                # Interactive SPA dashboard (index.html, styles.css, app.js)
│   ├── seed.py                # Realistic multi-role campus seed data
│   └── main.py                # FastAPI application entrypoint
├── tests/
│   └── test_campussphere.py   # End-to-end pytest suite covering all 7 modules
├── requirements.txt
└── run.py
```

---

## Complete 56-Feature Traceability Matrix

| Module | Features Covered | Primary API Prefix |
|---|---|---|
| **1. User Verification & Access Control** | #1 Institutional Email Restriction & Verification, #2 Digital ID Verification Pipeline, #3 RBAC Permission Matrix, #4 Dynamic Trust & Reputation Engine, #5 Account Suspension & Flagging | `/api/auth/*` |
| **2. P2P Resource Exchange & Rental Logistics** | #6 Categorized Catalog, #7 Real-Time Stock Tracker, #8 Deposit & Daily Fee Calculator, #9 Pre-Rental Inspection, #10 Post-Rental Inspection, #11 Photo Hashing Pipeline (SHA-256 + dHash), #12 4-Digit PIN Handshake, #13 Calendar Booking, #14 Automated Escrow Deposit Hold/Release, #15 Damage & Condition Dispute Log | `/api/rentals/*` |
| **3. Peer Tutoring & Academic Services** | #16 Micro-Tutoring Directory, #17 Subject & Course Code Matching, #18 Availability Time-Slot Grid, #19 Session Booking & Confirmation, #20 Tutor Rating & Feedback | `/api/tutoring/*` |
| **4. Academic Operations & Examination Engine** | #21 Tagged Question Bank (Difficulty & LO), #22 Rule-Based Shuffled Exam Builder, #23 Timed Assessment + Auto-Save Queue, #24 Session Resume & Recovery, #25 Objective Auto-Grading & Partial Credit, #26 AI Short-Answer & Essay Evaluator, #27 Instructor Override, #28 Anti-Cheating & Tab-Switch Detection, #29 Plagiarism Similarity Checker, #30 Student Weakness Analytics, #31 Post-Exam Regrade Workflow | `/api/exams/*` |
| **5. Campus Logistics & Facility Administration** | #32 Real-Time Room/Lab Directory, #33 Double-Booking Conflict Detector, #34 Automatic Class/Exam Timetable Generator, #35 Automated Exam Seat Plan Generator, #36 QR-Code Attendance & Entrance Verification, #37 Faculty Consultation Portal, #38 Technical/AV Equipment Lending, #39 Overdue Late Fee Engine, #40 Facility Damage & Maintenance Portal | `/api/facilities/*` |
| **6. Campus Transit & Fleet Operations** | #41 Shuttle Route & Timetable Directory, #42 Real-Time GPS Map Tracker, #43 Live Occupancy Monitor, #44 Stop-by-Stop ETA Engine, #45 Driver Shift Scheduler, #46 Delay & Emergency Alert System | `/api/transit/*` |
| **7. Governance, Messaging & Analytical Reporting** | #47 Booking-Linked Direct Messaging, #48 Double-Entry Token Ledger, #49 Automated Escrow Hold/Release, #50 Admin Dispute Arbitration Panel, #51 Targeted Announcement Broadcast, #52 Community Safety & Misconduct Tool, #53 Club Proposal Approval Workflow, #54 Executive Facility Utilization Dashboard, #55 Immutable SHA-256 Audit Logger, #56 Semester Activity PDF Report Exporter | `/api/governance/*` |

---

## Running Tests

```powershell
.\venv\Scripts\pytest.exe -v
```
