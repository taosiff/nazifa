"""Semester Activity PDF Summary Report Exporter (#56) using ReportLab."""
from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.models import (
    AuditLog,
    ClubProposal,
    EquipmentLoan,
    EscrowHold,
    ExamSession,
    Facility,
    FacilityReservation,
    LedgerEntry,
    MaintenanceReport,
    RentalBooking,
    SafetyReport,
    ShuttleVehicle,
    TutoringSession,
    User,
)
from app.services.audit_service import verify_audit_chain


def build_semester_summary_pdf(db: Session, semester_label: str = "Fall 2026") -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
        title=f"CampusSphere Semester Activity Report - {semester_label}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "CSTitle",
        parent=styles["Heading1"],
        fontSize=19,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=6,
    )
    subtitle_style = ParagraphStyle(
        "CSSub",
        parent=styles["Normal"],
        fontSize=10,
        textColor=colors.HexColor("#475569"),
        spaceAfter=14,
    )
    h2_style = ParagraphStyle(
        "CSH2",
        parent=styles["Heading2"],
        fontSize=13,
        textColor=colors.HexColor("#1D4ED8"),
        spaceBefore=12,
        spaceAfter=6,
    )

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    chain_check = verify_audit_chain(db)

    # Aggregate KPIs across all 7 modules
    metrics: list[list[Any]] = [
        ["Domain Module", "Key Metric", "Count / Value"],
        ["1. User Verification & Access", "Total Registered Users / Verified IDs", f"{db.query(User).count()} / {db.query(User).filter(User.id_verification_status == 'verified').count()}"],
        ["2. P2P Resource Rentals", "Total Rental Bookings", str(db.query(RentalBooking).count())],
        ["3. Peer Tutoring Services", "Total Tutoring Sessions", str(db.query(TutoringSession).count())],
        ["4. Academic Examination Engine", "Exam Sessions Completed", str(db.query(ExamSession).count())],
        ["5. Facility & Asset Logistics", "Facilities / Reservations / Equipment Loans", f"{db.query(Facility).count()} / {db.query(FacilityReservation).count()} / {db.query(EquipmentLoan).count()}"],
        ["5. Facility Maintenance", "Maintenance Reports Logged", str(db.query(MaintenanceReport).count())],
        ["6. Campus Transit & Fleet", "Active Shuttle Vehicles", str(db.query(ShuttleVehicle).count())],
        ["7. Token Ledger & Escrow", "Double-Entry Postings / Escrow Holds", f"{db.query(LedgerEntry).count()} / {db.query(EscrowHold).count()}"],
        ["7. Governance & Safety", "Club Proposals / Safety Reports", f"{db.query(ClubProposal).count()} / {db.query(SafetyReport).count()}"],
        ["7. Immutable Audit Trail", "Audit Log Entries / Chain Integrity", f"{db.query(AuditLog).count()} / {'VERIFIED' if chain_check['valid'] else 'TAMPERED'}"],
    ]

    story = [
        Paragraph("CampusSphere — Executive Semester Activity Report", title_style),
        Paragraph(f"Semester: {semester_label} &nbsp;|&nbsp; Generated: {now_str} &nbsp;|&nbsp; Audit Chain: {'VALID' if chain_check['valid'] else 'ALERT'}", subtitle_style),
        Paragraph("1. Platform-Wide Operational Summary", h2_style),
    ]

    table = Table(metrics, colWidths=[5.2 * cm, 7.3 * cm, 4.7 * cm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F8FAFC"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 14))

    # Recent Immutable Audit Events
    story.append(Paragraph("2. Recent Immutable Administrative Audit Entries", h2_style))
    recent_logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(10).all()
    log_rows = [["ID", "Actor Role", "Action", "Resource", "SHA-256 Digest (Prefix)"]]
    for log in recent_logs:
        log_rows.append(
            [
                str(log.id),
                log.actor_role,
                log.action,
                f"{log.resource_type}:{log.resource_id or '-'}",
                log.entry_hash[:18] + "...",
            ]
        )
    if len(log_rows) == 1:
        log_rows.append(["-", "-", "No audit events recorded yet", "-", "-"])

    log_table = Table(log_rows, colWidths=[1.3 * cm, 2.5 * cm, 4.8 * cm, 4.2 * cm, 4.4 * cm])
    log_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F1F5F9"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(log_table)

    doc.build(story)
    return buf.getvalue()
