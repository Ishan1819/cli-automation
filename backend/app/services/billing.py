from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.commerce import Invoice, InvoiceItem
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment
from app.models.consultation import Consultation
from app.services.notifications import create_notification


def create_consultation_invoice(
    db: Session,
    consultation: Consultation,
    appointment: Appointment,
) -> Invoice:
    existing = db.scalar(
        select(Invoice).where(Invoice.appointment_id == appointment.id)
    )
    if existing:
        return existing

    doctor = db.get(DoctorProfile, consultation.doctor_id)
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor profile not found")
    patient = db.get(PatientProfile, consultation.patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")

    now = datetime.now()
    due_date = date.today() + timedelta(days=7)
    invoice_no = f"INV-{appointment.id}"
    invoice = Invoice(
        invoice_no=invoice_no,
        patient_id=consultation.patient_id,
        appointment_id=appointment.id,
        total_amount=doctor.consultation_fee,
        status="due",
        issued_at=now,
        due_date=due_date,
        created_at=now,
    )
    db.add(invoice)
    db.flush()
    db.add(InvoiceItem(
        invoice_id=invoice.id,
        description="Consultation",
        quantity=1,
        unit_price=doctor.consultation_fee,
        created_at=now,
    ))
    create_notification(
        db,
        patient.user_id,
        "billing",
        "Invoice due",
        f"Invoice {invoice_no} is due by {due_date.isoformat()}.",
    )
    db.flush()
    return invoice
