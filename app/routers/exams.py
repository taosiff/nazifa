"""Module 4: Academic Operations & Examination Engine (#21 - #31)."""
from __future__ import annotations

import json
import random
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.models import Exam, ExamSession, QuestionBankItem, RegradeRequest, User, utcnow
from app.services.audit_service import record_audit
from app.services.exam_service import (
    compute_plagiarism_similarity,
    evaluate_subjective_answer,
    generate_weakness_analytics,
    grade_objective_question,
    select_questions_by_rules,
)

router = APIRouter(prefix="/api/exams", tags=["4. Academic Operations & Examination Engine"])


class QuestionCreate(BaseModel):
    course_code: str
    topic: str
    learning_outcome: str = "LO1"
    difficulty: str = Field(pattern="^(easy|medium|hard)$")
    question_type: str = Field(pattern="^(mcq|multi_select|short_answer|essay|code)$")
    prompt: str = Field(min_length=5)
    options: list[str] = Field(default_factory=list)
    correct_answer: Any = None
    rubric_keywords: list[str] = Field(default_factory=list)
    max_points: float = Field(default=10.0, gt=0)


class ExamCreate(BaseModel):
    title: str = Field(min_length=3)
    course_code: str
    duration_minutes: int = Field(default=30, ge=1, le=360)
    difficulty_quotas: dict[str, int] = Field(default_factory=dict)
    total_questions: int = Field(default=5, ge=1, le=100)
    shuffle_questions: bool = True
    shuffle_options: bool = True


class AutoSaveRequest(BaseModel):
    answers: dict[str, Any]


class AntiCheatSignalRequest(BaseModel):
    event_type: str = Field(default="tab_switch")  # tab_switch, window_blur, copy_attempt, fullscreen_exit
    details: str = ""


class InstructorOverrideRequest(BaseModel):
    score_delta: float
    reason: str = Field(min_length=3)


class RegradeRequestCreate(BaseModel):
    question_id: Optional[int] = None
    reason: str = Field(min_length=5)


class RegradeDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    adjusted_delta: float = 0.0
    instructor_notes: str = Field(min_length=3)


@router.get("/questions")
def list_questions(
    course_code: Optional[str] = None,
    difficulty: Optional[str] = None,
    learning_outcome: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """#21 Tagged Question Bank Repository by Difficulty & Learning Outcomes."""
    q = db.query(QuestionBankItem)
    if course_code:
        q = q.filter(QuestionBankItem.course_code == course_code.upper())
    if difficulty:
        q = q.filter(QuestionBankItem.difficulty == difficulty)
    if learning_outcome:
        q = q.filter(QuestionBankItem.learning_outcome == learning_outcome)
    items = q.order_by(QuestionBankItem.id.desc()).all()
    return [
        {
            "id": i.id,
            "course_code": i.course_code,
            "topic": i.topic,
            "learning_outcome": i.learning_outcome,
            "difficulty": i.difficulty,
            "question_type": i.question_type,
            "prompt": i.prompt,
            "options": json.loads(i.options_json or "[]"),
            "rubric_keywords": json.loads(i.rubric_keywords_json or "[]"),
            "max_points": i.max_points,
        }
        for i in items
    ]


@router.post("/questions", status_code=201)
def create_question(
    payload: QuestionCreate,
    user: User = Depends(require_permission("exams:create")),
    db: Session = Depends(get_db),
):
    """#21 Add tagged question to Question Bank."""
    q = QuestionBankItem(
        creator_id=user.id,
        course_code=payload.course_code.upper(),
        topic=payload.topic,
        learning_outcome=payload.learning_outcome,
        difficulty=payload.difficulty,
        question_type=payload.question_type,
        prompt=payload.prompt,
        options_json=json.dumps(payload.options),
        correct_answer_json=json.dumps(payload.correct_answer),
        rubric_keywords_json=json.dumps(payload.rubric_keywords),
        max_points=payload.max_points,
    )
    db.add(q)
    db.commit()
    return {"id": q.id, "course_code": q.course_code, "difficulty": q.difficulty, "learning_outcome": q.learning_outcome}


@router.post("/build", status_code=201)
def build_exam(
    payload: ExamCreate,
    user: User = Depends(require_permission("exams:create")),
    db: Session = Depends(get_db),
):
    """#22 Rule-Based Exam Builder with Shuffling & Randomization."""
    pool = (
        db.query(QuestionBankItem)
        .filter(QuestionBankItem.course_code == payload.course_code.upper())
        .all()
    )
    if not pool:
        raise HTTPException(status_code=400, detail=f"No questions in bank for course '{payload.course_code}'")

    rules = {
        "difficulty_quotas": payload.difficulty_quotas,
        "total_questions": payload.total_questions,
    }
    selected_ids = select_questions_by_rules(pool, rules, shuffle=payload.shuffle_questions)
    if not selected_ids:
        raise HTTPException(status_code=400, detail="Rule selection produced zero questions")

    exam = Exam(
        creator_id=user.id,
        title=payload.title,
        course_code=payload.course_code.upper(),
        duration_minutes=payload.duration_minutes,
        rules_json=json.dumps(rules),
        question_ids_json=json.dumps(selected_ids),
        shuffle_questions=payload.shuffle_questions,
        shuffle_options=payload.shuffle_options,
        is_published=True,
    )
    db.add(exam)
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="EXAM_BUILT",
        resource_type="exam",
        resource_id=exam.id,
        details={"course_code": exam.course_code, "question_count": len(selected_ids)},
    )
    db.commit()
    return {"exam_id": exam.id, "title": exam.title, "question_ids": selected_ids}


@router.get("")
def list_exams(db: Session = Depends(get_db)):
    exams = db.query(Exam).order_by(Exam.id.desc()).all()
    return [
        {
            "id": e.id,
            "title": e.title,
            "course_code": e.course_code,
            "duration_minutes": e.duration_minutes,
            "question_count": len(json.loads(e.question_ids_json or "[]")),
            "shuffle_questions": e.shuffle_questions,
            "is_published": e.is_published,
        }
        for e in exams
    ]


@router.post("/{exam_id}/start")
def start_or_resume_exam(
    exam_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#23 Timed Online Assessment Engine + #24 Session Resume & Connectivity Recovery Module."""
    exam = db.get(Exam, exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    existing = (
        db.query(ExamSession)
        .filter(
            ExamSession.exam_id == exam.id,
            ExamSession.student_id == user.id,
            ExamSession.status == "in_progress",
        )
        .first()
    )
    resumed = False
    if existing:
        session = existing
        session.reconnect_count += 1
        resumed = True
    else:
        q_ids = list(json.loads(exam.question_ids_json or "[]"))
        if exam.shuffle_questions:
            random.shuffle(q_ids)
        session = ExamSession(
            exam_id=exam.id,
            student_id=user.id,
            question_order_json=json.dumps(q_ids),
            answers_json="{}",
            status="in_progress",
        )
        db.add(session)
        db.flush()

    q_ids = json.loads(session.question_order_json or "[]")
    q_map = {q.id: q for q in db.query(QuestionBankItem).filter(QuestionBankItem.id.in_(q_ids)).all()}
    rendered_questions = []
    for qid in q_ids:
        q = q_map.get(qid)
        if not q:
            continue
        opts = list(json.loads(q.options_json or "[]"))
        if exam.shuffle_options and opts:
            random.Random(session.id * 1000 + q.id).shuffle(opts)
        rendered_questions.append(
            {
                "id": q.id,
                "topic": q.topic,
                "learning_outcome": q.learning_outcome,
                "difficulty": q.difficulty,
                "question_type": q.question_type,
                "prompt": q.prompt,
                "options": opts,
                "max_points": q.max_points,
            }
        )

    elapsed_sec = int((utcnow() - session.started_at.replace(tzinfo=utcnow().tzinfo)).total_seconds())
    remaining_sec = max(0, exam.duration_minutes * 60 - elapsed_sec)
    db.commit()
    return {
        "session_id": session.id,
        "exam_id": exam.id,
        "title": exam.title,
        "resumed": resumed,
        "reconnect_count": session.reconnect_count,
        "remaining_seconds": remaining_sec,
        "saved_answers": json.loads(session.answers_json or "{}"),
        "tab_switch_count": session.tab_switch_count,
        "questions": rendered_questions,
    }


@router.put("/sessions/{session_id}/autosave")
def autosave_answers(
    session_id: int,
    payload: AutoSaveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#23 Auto-Save Queue for Timed Online Assessment."""
    session = db.get(ExamSession, session_id)
    if not session or session.student_id != user.id:
        raise HTTPException(status_code=404, detail="Exam session not found")
    if session.status != "in_progress":
        raise HTTPException(status_code=400, detail="Session already submitted")
    current = json.loads(session.answers_json or "{}")
    current.update(payload.answers)
    session.answers_json = json.dumps(current)
    session.last_saved_at = utcnow()
    db.commit()
    return {"session_id": session.id, "saved_count": len(current), "last_saved_at": session.last_saved_at.isoformat()}


@router.post("/sessions/{session_id}/anti-cheat")
def log_anti_cheat_signal(
    session_id: int,
    payload: AntiCheatSignalRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#28 Anti-Cheating Signal & Tab-Switching Detection System."""
    session = db.get(ExamSession, session_id)
    if not session or session.student_id != user.id:
        raise HTTPException(status_code=404, detail="Exam session not found")
    events = json.loads(session.anti_cheat_events_json or "[]")
    events.append(
        {
            "event_type": payload.event_type,
            "details": payload.details,
            "timestamp": utcnow().isoformat(),
        }
    )
    session.anti_cheat_events_json = json.dumps(events)
    if payload.event_type in ("tab_switch", "window_blur", "fullscreen_exit"):
        session.tab_switch_count += 1
    session.integrity_risk_score = min(100.0, round(len(events) * 15.0 + session.tab_switch_count * 10.0, 1))
    db.commit()
    return {
        "session_id": session.id,
        "tab_switch_count": session.tab_switch_count,
        "integrity_risk_score": session.integrity_risk_score,
        "flagged": session.integrity_risk_score >= 45.0,
    }


@router.post("/sessions/{session_id}/submit")
def submit_exam(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#25 Objective Auto-Grading, #26 AI Short-Answer/Essay Evaluation, #29 Plagiarism Similarity Check."""
    session = db.get(ExamSession, session_id)
    if not session or (session.student_id != user.id and user.role not in ("admin", "faculty")):
        raise HTTPException(status_code=404, detail="Exam session not found")
    if session.status == "graded":
        raise HTTPException(status_code=400, detail="Session already graded")

    q_ids = json.loads(session.question_order_json or "[]")
    answers = json.loads(session.answers_json or "{}")
    q_map = {q.id: q for q in db.query(QuestionBankItem).filter(QuestionBankItem.id.in_(q_ids)).all()}

    obj_total = 0.0
    subj_total = 0.0
    max_total = 0.0
    breakdown: dict[str, Any] = {}

    for qid in q_ids:
        q = q_map.get(qid)
        if not q:
            continue
        max_total += float(q.max_points)
        ans = answers.get(str(qid))
        if q.question_type in ("mcq", "multi_select"):
            earned, feedback = grade_objective_question(q, ans)
            obj_total += earned
            meta = {"feedback": feedback}
        else:
            earned, meta = evaluate_subjective_answer(q, ans)
            subj_total += earned

        breakdown[str(qid)] = {
            "question_id": q.id,
            "question_type": q.question_type,
            "topic": q.topic,
            "learning_outcome": q.learning_outcome,
            "difficulty": q.difficulty,
            "earned": earned,
            "max_points": q.max_points,
            **meta,
        }

    session.objective_score = round(obj_total, 2)
    session.subjective_score = round(subj_total, 2)
    session.max_score = round(max_total, 2)
    session.final_score = round(obj_total + subj_total + session.instructor_override_delta, 2)
    session.grading_breakdown_json = json.dumps(breakdown)
    session.submitted_at = utcnow()
    session.status = "graded"
    db.flush()

    sim_score, sim_matches = compute_plagiarism_similarity(db, session)
    session.similarity_score = sim_score
    session.similarity_matches_json = json.dumps(sim_matches)
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="EXAM_SUBMITTED_AND_GRADED",
        resource_type="exam_session",
        resource_id=session.id,
        details={"final_score": session.final_score, "max_score": session.max_score, "similarity": sim_score},
    )
    db.commit()
    return {
        "session_id": session.id,
        "objective_score": session.objective_score,
        "subjective_score": session.subjective_score,
        "final_score": session.final_score,
        "max_score": session.max_score,
        "percentage": round((session.final_score / session.max_score) * 100.0, 1) if session.max_score else 0.0,
        "similarity_score": session.similarity_score,
        "similarity_matches": sim_matches,
        "integrity_risk_score": session.integrity_risk_score,
        "breakdown": breakdown,
    }


@router.get("/sessions")
def list_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(ExamSession).order_by(ExamSession.id.desc())
    if user.role not in ("admin", "faculty"):
        q = q.filter(ExamSession.student_id == user.id)
    sessions = q.all()
    return [
        {
            "id": s.id,
            "exam_id": s.exam_id,
            "student_id": s.student_id,
            "status": s.status,
            "objective_score": s.objective_score,
            "subjective_score": s.subjective_score,
            "instructor_override_delta": s.instructor_override_delta,
            "final_score": s.final_score,
            "max_score": s.max_score,
            "tab_switch_count": s.tab_switch_count,
            "integrity_risk_score": s.integrity_risk_score,
            "similarity_score": s.similarity_score,
            "similarity_matches": json.loads(s.similarity_matches_json or "[]"),
        }
        for s in sessions
    ]


@router.post("/sessions/{session_id}/override")
def instructor_override(
    session_id: int,
    payload: InstructorOverrideRequest,
    instructor: User = Depends(require_permission("exams:override")),
    db: Session = Depends(get_db),
):
    """#27 Instructor Override & Score Adjustment Interface."""
    session = db.get(ExamSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Exam session not found")
    session.instructor_override_delta = round(session.instructor_override_delta + payload.score_delta, 2)
    session.override_reason = payload.reason
    session.final_score = round(
        max(0.0, min(session.max_score, session.objective_score + session.subjective_score + session.instructor_override_delta)),
        2,
    )
    record_audit(
        db,
        actor_id=instructor.id,
        actor_role=instructor.role,
        action="EXAM_SCORE_OVERRIDDEN",
        resource_type="exam_session",
        resource_id=session.id,
        details={"delta": payload.score_delta, "new_final": session.final_score, "reason": payload.reason},
    )
    db.commit()
    return {
        "session_id": session.id,
        "instructor_override_delta": session.instructor_override_delta,
        "final_score": session.final_score,
        "override_reason": session.override_reason,
    }


@router.get("/analytics/student/{student_id}")
def student_weakness_analytics(
    student_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#30 Automated Student Weakness & Performance Analytics Generator."""
    return generate_weakness_analytics(db, student_id)


@router.post("/sessions/{session_id}/regrade-request", status_code=201)
def create_regrade_request(
    session_id: int,
    payload: RegradeRequestCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """#31 Post-Exam Re-Evaluation & Regrading Request Workflow (Submit)."""
    session = db.get(ExamSession, session_id)
    if not session or session.student_id != user.id:
        raise HTTPException(status_code=404, detail="Exam session not found")
    req = RegradeRequest(
        session_id=session.id,
        student_id=user.id,
        question_id=payload.question_id,
        reason=payload.reason,
        status="pending",
    )
    db.add(req)
    db.commit()
    return {"request_id": req.id, "status": req.status}


@router.get("/regrade-requests")
def list_regrade_requests(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(RegradeRequest).order_by(RegradeRequest.id.desc())
    if user.role not in ("admin", "faculty"):
        q = q.filter(RegradeRequest.student_id == user.id)
    return [
        {
            "id": r.id,
            "session_id": r.session_id,
            "student_id": r.student_id,
            "question_id": r.question_id,
            "reason": r.reason,
            "status": r.status,
            "instructor_notes": r.instructor_notes,
            "adjusted_delta": r.adjusted_delta,
        }
        for r in q.all()
    ]


@router.post("/regrade-requests/{request_id}/review")
def review_regrade_request(
    request_id: int,
    payload: RegradeDecisionRequest,
    instructor: User = Depends(require_permission("exams:override")),
    db: Session = Depends(get_db),
):
    """#31 Post-Exam Re-Evaluation & Regrading Request Workflow (Approve/Reject)."""
    req = db.get(RegradeRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Regrade request not found")
    req.status = payload.decision
    req.instructor_notes = payload.instructor_notes
    req.adjusted_delta = payload.adjusted_delta if payload.decision == "approved" else 0.0
    req.reviewed_by = instructor.id
    req.reviewed_at = utcnow()

    if payload.decision == "approved" and payload.adjusted_delta != 0:
        session = db.get(ExamSession, req.session_id)
        if session:
            session.instructor_override_delta = round(session.instructor_override_delta + payload.adjusted_delta, 2)
            session.final_score = round(
                max(0.0, min(session.max_score, session.objective_score + session.subjective_score + session.instructor_override_delta)),
                2,
            )
    record_audit(
        db,
        actor_id=instructor.id,
        actor_role=instructor.role,
        action="REGRADE_REQUEST_REVIEWED",
        resource_type="regrade_request",
        resource_id=req.id,
        details={"decision": payload.decision, "delta": req.adjusted_delta},
    )
    db.commit()
    return {"request_id": req.id, "status": req.status, "adjusted_delta": req.adjusted_delta}
