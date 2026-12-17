"""Dynamic User Trust & Reputation Rating Engine (#4)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.models import User


def recalculate_trust_score(db: Session, user: User) -> float:
    """
    Compute dynamic trust score (0 - 100) from:
    - Base institutional standing: 60.0
    - Verified email: +8.0
    - Verified Digital ID credential: +12.0
    - Completed transactions: +2.0 each (capped at +20.0)
    - Disputes involved: -8.0 each
    - Active administrative flags: -7.0 each
    - Suspension penalty: -25.0
    """
    score = 60.0
    if user.email_verified:
        score += 8.0
    if user.id_verification_status == "verified":
        score += 12.0
    score += min(20.0, user.completed_transactions * 2.0)
    score -= user.dispute_count * 8.0
    score -= user.flag_count * 7.0
    if user.is_suspended:
        score -= 25.0
    user.trust_score = round(max(0.0, min(100.0, score)), 2)
    db.flush()
    return user.trust_score
