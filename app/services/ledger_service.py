"""Double-Entry Token & Ledger Engine (#48) + Automated Escrow Protocol (#14, #49, #50)."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import DEFAULT_INITIAL_TOKENS
from app.models.models import EscrowHold, LedgerAccount, LedgerEntry, utcnow


def get_or_create_system_account(db: Session, code: str, account_type: str, initial_balance: float = 0.0) -> LedgerAccount:
    acc = db.query(LedgerAccount).filter(LedgerAccount.account_code == code).first()
    if not acc:
        acc = LedgerAccount(
            user_id=None,
            account_code=code,
            account_type=account_type,
            balance=initial_balance,
        )
        db.add(acc)
        db.flush()
    return acc


def get_or_create_user_wallet(db: Session, user_id: int, initial_grant: float = DEFAULT_INITIAL_TOKENS) -> LedgerAccount:
    acc = db.query(LedgerAccount).filter(LedgerAccount.user_id == user_id).first()
    if acc:
        return acc
    treasury = get_or_create_system_account(db, "CAMPUS_TREASURY", "treasury", 1_000_000.0)
    acc = LedgerAccount(
        user_id=user_id,
        account_code=f"WALLET_USER_{user_id}",
        account_type="user_wallet",
        balance=0.0,
    )
    db.add(acc)
    db.flush()
    if initial_grant > 0:
        post_double_entry(
            db,
            debit_account=treasury,
            credit_account=acc,
            amount=initial_grant,
            memo="Initial CampusSphere semester token grant",
            reference_type="onboarding",
            reference_id=user_id,
            allow_negative_debit=True,
        )
    return acc


def post_double_entry(
    db: Session,
    *,
    debit_account: LedgerAccount,
    credit_account: LedgerAccount,
    amount: float,
    memo: str,
    reference_type: Optional[str] = None,
    reference_id: Optional[int] = None,
    allow_negative_debit: bool = False,
) -> LedgerEntry:
    amount = round(float(amount), 2)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Transfer amount must be positive")
    if not allow_negative_debit and debit_account.balance < amount:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient token balance ({debit_account.balance:.2f} < {amount:.2f})",
        )
    debit_account.balance = round(debit_account.balance - amount, 2)
    debit_account.updated_at = utcnow()
    credit_account.balance = round(credit_account.balance + amount, 2)
    credit_account.updated_at = utcnow()

    entry = LedgerEntry(
        transaction_ref=f"TXN-{uuid.uuid4().hex[:12].upper()}",
        debit_account_id=debit_account.id,
        credit_account_id=credit_account.id,
        amount=amount,
        memo=memo,
        reference_type=reference_type,
        reference_id=reference_id,
    )
    db.add(entry)
    db.flush()
    return entry


def create_escrow_hold(
    db: Session,
    *,
    payer_id: int,
    payee_id: int,
    amount: float,
    purpose: str,
    reference_type: str,
    reference_id: Optional[int] = None,
) -> EscrowHold:
    payer_wallet = get_or_create_user_wallet(db, payer_id)
    escrow_pool = get_or_create_system_account(db, "ESCROW_POOL", "escrow", 0.0)

    hold = EscrowHold(
        payer_id=payer_id,
        payee_id=payee_id,
        amount=round(float(amount), 2),
        purpose=purpose,
        reference_type=reference_type,
        reference_id=reference_id,
        status="held",
    )
    db.add(hold)
    db.flush()

    post_double_entry(
        db,
        debit_account=payer_wallet,
        credit_account=escrow_pool,
        amount=hold.amount,
        memo=f"Escrow hold #{hold.id}: {purpose}",
        reference_type="escrow_hold",
        reference_id=hold.id,
    )
    return hold


def settle_escrow_hold(
    db: Session,
    escrow: EscrowHold,
    *,
    action: str,  # release_to_payee | refund_to_payer | split
    refund_to_payer_amount: float = 0.0,
    payout_to_payee_amount: float = 0.0,
    memo_prefix: str = "Escrow settlement",
) -> EscrowHold:
    if escrow.status != "held":
        raise HTTPException(status_code=400, detail=f"Escrow #{escrow.id} is already '{escrow.status}'")
    escrow_pool = get_or_create_system_account(db, "ESCROW_POOL", "escrow", 0.0)
    payer_wallet = get_or_create_user_wallet(db, escrow.payer_id)
    payee_wallet = get_or_create_user_wallet(db, escrow.payee_id)

    if action == "release_to_payee":
        post_double_entry(
            db,
            debit_account=escrow_pool,
            credit_account=payee_wallet,
            amount=escrow.amount,
            memo=f"{memo_prefix} #{escrow.id} released to payee",
            reference_type="escrow_release",
            reference_id=escrow.id,
        )
        escrow.status = "released"
    elif action == "refund_to_payer":
        post_double_entry(
            db,
            debit_account=escrow_pool,
            credit_account=payer_wallet,
            amount=escrow.amount,
            memo=f"{memo_prefix} #{escrow.id} refunded to payer",
            reference_type="escrow_refund",
            reference_id=escrow.id,
        )
        escrow.status = "refunded"
    elif action == "split":
        refund_amt = round(float(refund_to_payer_amount), 2)
        payout_amt = round(float(payout_to_payee_amount), 2)
        if round(refund_amt + payout_amt, 2) != round(escrow.amount, 2):
            raise HTTPException(
                status_code=400,
                detail=f"Split amounts ({refund_amt} + {payout_amt}) must equal escrow amount ({escrow.amount})",
            )
        if refund_amt > 0:
            post_double_entry(
                db,
                debit_account=escrow_pool,
                credit_account=payer_wallet,
                amount=refund_amt,
                memo=f"{memo_prefix} #{escrow.id} partial refund to payer",
                reference_type="escrow_split",
                reference_id=escrow.id,
            )
        if payout_amt > 0:
            post_double_entry(
                db,
                debit_account=escrow_pool,
                credit_account=payee_wallet,
                amount=payout_amt,
                memo=f"{memo_prefix} #{escrow.id} partial payout to payee",
                reference_type="escrow_split",
                reference_id=escrow.id,
            )
        escrow.status = "split_arbitrated"
    else:
        raise HTTPException(status_code=400, detail=f"Unknown escrow settlement action '{action}'")

    escrow.settled_at = utcnow()
    db.flush()
    return escrow
