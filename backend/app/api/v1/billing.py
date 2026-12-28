from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import require_role
from app.database.connection import get_db
from app.models.commerce import Invoice, InvoiceItem, Payment
from app.models.profiles import PatientProfile
from app.models.user import User
from app.schemas.commerce import (
    BillingTotals,
    InvoiceResponse,
    InvoiceItemResponse,
    PaymentCreate,
    PaymentResponse,
)


router = APIRouter(tags=["Billing"])


def _patient_profile(db: Session, user: User) -> PatientProfile:
    patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


def _invoice_response(db: Session, invoice: Invoice) -> dict:
    items = db.scalars(
        select(InvoiceItem)
        .where(InvoiceItem.invoice_id == invoice.id)
        .order_by(InvoiceItem.id)
    ).all()
    return {
        "id": invoice.id,
        "invoice_no": invoice.invoice_no,
        "appointment_id": invoice.appointment_id,
        "total_amount": invoice.total_amount,
        "status": invoice.status,
        "issued_at": invoice.issued_at,
        "due_date": invoice.due_date,
        "items": items,
    }


@router.get("/invoices", response_model=list[InvoiceResponse])
def my_invoices(
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = _patient_profile(db, user)
    invoices = db.scalars(
        select(Invoice)
        .where(Invoice.patient_id == patient.id)
        .order_by(Invoice.issued_at.desc(), Invoice.id.desc())
    ).all()
    return [_invoice_response(db, invoice) for invoice in invoices]


@router.post(
    "/invoices/{invoice_id}/pay",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
)
def pay_invoice(
    invoice_id: int,
    payload: PaymentCreate,
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = _patient_profile(db, user)
    invoice = db.scalar(
        select(Invoice)
        .where(
            Invoice.id == invoice_id,
            Invoice.patient_id == patient.id,
        )
        .with_for_update()
    )
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice.status != "due":
        raise HTTPException(status_code=409, detail="Invoice is not due")
    if invoice.total_amount <= Decimal("0"):
        raise HTTPException(status_code=409, detail="Invoice has no payable balance")

    now = datetime.now()
    payment = Payment(
        invoice_id=invoice.id,
        amount=invoice.total_amount,
        method=payload.method,
        transaction_ref=f"MOCK-{uuid4().hex}",
        paid_at=now,
        created_at=now,
    )
    invoice.status = "paid"
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


@router.get("/admin/billing/totals", response_model=BillingTotals)
def billing_totals(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    invoice_count = db.scalar(select(func.count(Invoice.id))) or 0
    total_invoiced = db.scalar(
        select(func.coalesce(func.sum(Invoice.total_amount), 0))
    ) or Decimal("0")
    paid_total = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0))
    ) or Decimal("0")
    due_total = db.scalar(
        select(func.coalesce(func.sum(Invoice.total_amount), 0))
        .where(Invoice.status == "due")
    ) or Decimal("0")
    return {
        "invoice_count": invoice_count,
        "total_invoiced": total_invoiced,
        "paid_total": paid_total,
        "due_total": due_total,
    }
