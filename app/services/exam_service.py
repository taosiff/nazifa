"""Examination Engine: Rule-based builder (#22), Auto-grader (#25), AI Short-Answer/Essay Evaluator (#26),
Similarity/Plagiarism Checker (#29), and Weakness Analytics (#30)."""
from __future__ import annotations

import json
import math
import random
import re
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.models.models import ExamSession, QuestionBankItem


def select_questions_by_rules(
    questions: list[QuestionBankItem],
    rules: dict[str, Any],
    shuffle: bool = True,
) -> list[int]:
    """Rule-based exam question selector by difficulty quotas or learning outcomes (#22)."""
    quotas = rules.get("difficulty_quotas") or {}
    selected: list[QuestionBankItem] = []

    if quotas:
        for diff, count in quotas.items():
            pool = [q for q in questions if q.difficulty == diff]
            if shuffle:
                random.shuffle(pool)
            selected.extend(pool[: int(count)])
    else:
        pool = list(questions)
        if shuffle:
            random.shuffle(pool)
        limit = int(rules.get("total_questions", len(pool)))
        selected = pool[:limit]

    if shuffle:
        random.shuffle(selected)
    return [q.id for q in selected]


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9_]+", (text or "").lower())


def grade_objective_question(question: QuestionBankItem, student_answer: Any) -> tuple[float, str]:
    """Objective auto-grading with partial credit for multi-select (#25)."""
    correct = json.loads(question.correct_answer_json or "null")
    max_pts = float(question.max_points)

    if question.question_type == "mcq":
        if student_answer is not None and str(student_answer).strip().lower() == str(correct).strip().lower():
            return max_pts, "Exact MCQ match"
        return 0.0, f"Incorrect MCQ (expected '{correct}')"

    if question.question_type == "multi_select":
        expected_set = {str(x).strip().lower() for x in (correct or [])}
        given_set = {str(x).strip().lower() for x in (student_answer or [])} if isinstance(student_answer, list) else set()
        if not expected_set:
            return 0.0, "No answer key configured"
        true_positives = len(expected_set & given_set)
        false_positives = len(given_set - expected_set)
        raw_ratio = max(0.0, (true_positives - 0.5 * false_positives) / len(expected_set))
        score = round(raw_ratio * max_pts, 2)
        return score, f"Partial credit: {true_positives}/{len(expected_set)} correct, {false_positives} wrong"

    return 0.0, "Non-objective question"


def evaluate_subjective_answer(question: QuestionBankItem, student_answer: Any) -> tuple[float, dict[str, Any]]:
    """
    AI Short-Answer, Essay & Code Evaluation Engine (#26).
    Combines rubric keyword coverage, cosine similarity to reference answer,
    structural depth/length calibration, and code-token signals.
    """
    max_pts = float(question.max_points)
    answer_text = str(student_answer or "").strip()
    if not answer_text:
        return 0.0, {"feedback": "No response submitted.", "keyword_coverage": 0.0, "semantic_similarity": 0.0}

    keywords = [k.lower() for k in json.loads(question.rubric_keywords_json or "[]")]
    reference = str(json.loads(question.correct_answer_json or '""') or "")

    ans_tokens = _tokenize(answer_text)
    ans_token_set = set(ans_tokens)

    # 1. Rubric concept coverage
    matched_kw = [kw for kw in keywords if kw in answer_text.lower() or kw in ans_token_set]
    kw_ratio = (len(matched_kw) / len(keywords)) if keywords else 0.7

    # 2. Cosine similarity against reference solution
    ref_tokens = _tokenize(reference)
    sim = _cosine_similarity(ans_tokens, ref_tokens) if ref_tokens else kw_ratio

    # 3. Depth / completeness factor
    min_words = 12 if question.question_type == "essay" else 5
    depth_factor = min(1.0, len(ans_tokens) / max(1, min_words))

    weighted = 0.50 * kw_ratio + 0.35 * sim + 0.15 * depth_factor
    score = round(min(max_pts, max(0.0, weighted * max_pts)), 2)

    missing_kw = [kw for kw in keywords if kw not in matched_kw]
    feedback = (
        f"Matched {len(matched_kw)}/{len(keywords)} rubric concepts; "
        f"semantic alignment {round(sim * 100, 1)}%."
        + (f" Missing concepts: {', '.join(missing_kw[:5])}." if missing_kw else " All key concepts covered.")
    )
    return score, {
        "feedback": feedback,
        "matched_keywords": matched_kw,
        "missing_keywords": missing_kw,
        "keyword_coverage": round(kw_ratio * 100, 1),
        "semantic_similarity": round(sim * 100, 1),
    }


def _cosine_similarity(tokens_a: list[str], tokens_b: list[str]) -> float:
    if not tokens_a or not tokens_b:
        return 0.0
    ca, cb = Counter(tokens_a), Counter(tokens_b)
    common = set(ca) & set(cb)
    dot = sum(ca[t] * cb[t] for t in common)
    mag_a = math.sqrt(sum(v * v for v in ca.values()))
    mag_b = math.sqrt(sum(v * v for v in cb.values()))
    if mag_a == 0 or mag_b == 0:
        return 0.0
    return dot / (mag_a * mag_b)


def _shingles(text: str, k: int = 3) -> set[tuple[str, ...]]:
    toks = _tokenize(text)
    if len(toks) < k:
        return {tuple(toks)} if toks else set()
    return {tuple(toks[i : i + k]) for i in range(len(toks) - k + 1)}


def compute_plagiarism_similarity(db: Session, session: ExamSession) -> tuple[float, list[dict[str, Any]]]:
    """Similarity Detection & Code/Text Plagiarism Checker (#29) using 3-gram Jaccard + Cosine."""
    my_answers = json.loads(session.answers_json or "{}")
    my_text = " ".join(str(v) for v in my_answers.values() if isinstance(v, str) and len(str(v).split()) >= 4)
    if not my_text.strip():
        return 0.0, []

    my_shingles = _shingles(my_text, 3)
    my_tokens = _tokenize(my_text)

    peers = (
        db.query(ExamSession)
        .filter(
            ExamSession.exam_id == session.exam_id,
            ExamSession.id != session.id,
            ExamSession.status.in_(["submitted", "graded"]),
        )
        .all()
    )

    matches: list[dict[str, Any]] = []
    max_sim = 0.0
    for peer in peers:
        peer_answers = json.loads(peer.answers_json or "{}")
        peer_text = " ".join(str(v) for v in peer_answers.values() if isinstance(v, str) and len(str(v).split()) >= 4)
        if not peer_text.strip():
            continue
        peer_shingles = _shingles(peer_text, 3)
        union = len(my_shingles | peer_shingles)
        jaccard = (len(my_shingles & peer_shingles) / union) if union else 0.0
        cos = _cosine_similarity(my_tokens, _tokenize(peer_text))
        combined = round((0.6 * jaccard + 0.4 * cos) * 100.0, 2)
        if combined > max_sim:
            max_sim = combined
        if combined >= 25.0:
            matches.append(
                {
                    "peer_session_id": peer.id,
                    "peer_student_id": peer.student_id,
                    "similarity_percent": combined,
                    "flagged": combined >= 60.0,
                }
            )
    matches.sort(key=lambda x: x["similarity_percent"], reverse=True)
    return max_sim, matches


def generate_weakness_analytics(db: Session, student_id: int) -> dict[str, Any]:
    """Automated Student Weakness & Performance Analytics Generator (#30)."""
    sessions = (
        db.query(ExamSession)
        .filter(ExamSession.student_id == student_id, ExamSession.status == "graded")
        .all()
    )
    topic_stats: dict[str, dict[str, float]] = {}
    lo_stats: dict[str, dict[str, float]] = {}
    diff_stats: dict[str, dict[str, float]] = {}

    for sess in sessions:
        breakdown = json.loads(sess.grading_breakdown_json or "{}")
        for qid_str, info in breakdown.items():
            earned = float(info.get("earned", 0.0))
            possible = float(info.get("max_points", 0.0))
            topic = info.get("topic", "General")
            lo = info.get("learning_outcome", "LO1")
            diff = info.get("difficulty", "medium")
            for bucket, key in ((topic_stats, topic), (lo_stats, lo), (diff_stats, diff)):
                bucket.setdefault(key, {"earned": 0.0, "possible": 0.0})
                bucket[key]["earned"] += earned
                bucket[key]["possible"] += possible

    def _summarize(bucket: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
        out = []
        for k, v in bucket.items():
            pct = round((v["earned"] / v["possible"]) * 100.0, 1) if v["possible"] > 0 else 0.0
            out.append({"name": k, "earned": round(v["earned"], 2), "possible": round(v["possible"], 2), "mastery_pct": pct})
        out.sort(key=lambda x: x["mastery_pct"])
        return out

    topics = _summarize(topic_stats)
    los = _summarize(lo_stats)
    diffs = _summarize(diff_stats)
    weaknesses = [t["name"] for t in topics if t["mastery_pct"] < 70.0]

    return {
        "student_id": student_id,
        "graded_exams": len(sessions),
        "topic_mastery": topics,
        "learning_outcome_mastery": los,
        "difficulty_breakdown": diffs,
        "weak_topics": weaknesses,
        "recommendations": [
            f"Review '{w}' concepts and book a peer micro-tutoring session." for w in weaknesses[:4]
        ]
        or ["Strong mastery across all assessed topics! Keep up the momentum."],
    }
