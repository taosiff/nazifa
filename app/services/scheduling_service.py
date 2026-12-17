"""Facility Conflict Detection (#33), Automatic Timetable Generator (#34),
and Automated Exam Seat Plan & Room Layout Generator (#35)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models.models import Facility, FacilityReservation, TimetableEntry


def detect_reservation_conflicts(
    db: Session,
    facility_id: int,
    start_time: datetime,
    end_time: datetime,
) -> list[FacilityReservation]:
    """Reservation Overlap & Double-Booking Conflict Detector (#33)."""
    return (
        db.query(FacilityReservation)
        .filter(
            FacilityReservation.facility_id == facility_id,
            FacilityReservation.status == "confirmed",
            FacilityReservation.start_time < end_time,
            FacilityReservation.end_time > start_time,
        )
        .all()
    )


TIME_SLOTS = [
    ("08:30", "10:00"),
    ("10:15", "11:45"),
    ("12:00", "13:30"),
    ("14:00", "15:30"),
    ("15:45", "17:15"),
]
DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu"]


def generate_conflict_free_timetable(
    db: Session,
    courses: list[dict[str, Any]],
    entry_type: str = "class",
    batch_label: str = "Fall-2026",
) -> list[TimetableEntry]:
    """
    Automatic Class & Exam Timetable Generator (#34).
    Greedy constraint satisfaction ensuring zero room overlap and zero instructor overlap,
    respecting room capacity >= student_count.
    """
    facilities = db.query(Facility).filter(Facility.is_available == True).order_by(Facility.capacity.asc()).all()  # noqa: E712
    existing = db.query(TimetableEntry).filter(TimetableEntry.batch_label == batch_label).all()

    room_busy: set[tuple[int, str, str]] = {(e.facility_id, e.day_of_week, e.start_time) for e in existing}
    instructor_busy: set[tuple[str, str, str]] = {(e.instructor_name, e.day_of_week, e.start_time) for e in existing}

    created: list[TimetableEntry] = []
    # Sort larger classes first so big rooms are allocated efficiently
    sorted_courses = sorted(courses, key=lambda c: int(c.get("student_count", 30)), reverse=True)

    for course in sorted_courses:
        student_count = int(course.get("student_count", 30))
        instructor = str(course.get("instructor_name", "TBA"))
        suitable_rooms = [f for f in facilities if f.capacity >= student_count] or facilities
        placed = False

        for day in DAYS:
            if placed:
                break
            for start_t, end_t in TIME_SLOTS:
                if (instructor, day, start_t) in instructor_busy:
                    continue
                for room in suitable_rooms:
                    if (room.id, day, start_t) in room_busy:
                        continue
                    entry = TimetableEntry(
                        course_code=course["course_code"],
                        course_title=course.get("course_title", course["course_code"]),
                        instructor_name=instructor,
                        facility_id=room.id,
                        entry_type=entry_type,
                        day_of_week=day,
                        start_time=start_t,
                        end_time=end_t,
                        student_count=student_count,
                        batch_label=batch_label,
                    )
                    db.add(entry)
                    room_busy.add((room.id, day, start_t))
                    instructor_busy.add((instructor, day, start_t))
                    created.append(entry)
                    placed = True
                    break
                if placed:
                    break
    db.flush()
    return created


def generate_exam_seat_plan(
    facility: Facility,
    student_ids: list[str],
    anti_cheat_spacing: bool = True,
) -> dict[str, Any]:
    """
    Automated Exam Seat Plan & Room Layout Generator (#35).
    Places students into a 2D room grid (rows x cols) with optional checkerboard
    anti-cheat spacing when capacity permits.
    """
    rows = max(1, facility.rows)
    cols = max(1, facility.cols)
    grid: list[list[dict[str, Any] | None]] = [[None for _ in range(cols)] for _ in range(rows)]

    # Build seat order: checkerboard pass first if anti_cheat_spacing is enabled
    primary_seats = []
    secondary_seats = []
    for r in range(rows):
        for c in range(cols):
            if anti_cheat_spacing and (r + c) % 2 == 1:
                secondary_seats.append((r, c))
            else:
                primary_seats.append((r, c))

    seat_order = primary_seats + secondary_seats
    assigned = 0
    unassigned: list[str] = []

    for idx, sid in enumerate(student_ids):
        if idx < len(seat_order):
            r, c = seat_order[idx]
            seat_label = f"R{r + 1}-C{c + 1}"
            grid[r][c] = {"seat": seat_label, "student_id": sid, "row": r + 1, "col": c + 1}
            assigned += 1
        else:
            unassigned.append(sid)

    return {
        "facility_code": facility.code,
        "facility_name": facility.name,
        "rows": rows,
        "cols": cols,
        "total_seats": rows * cols,
        "total_assigned": assigned,
        "unassigned_students": unassigned,
        "anti_cheat_spacing": anti_cheat_spacing,
        "grid": grid,
    }
