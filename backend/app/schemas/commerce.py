from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PrescriptionMedicineInput(BaseModel):
    medicine_name: str = Field(min_length=1, max_length=150)
    strength: str | None = Field(default=None, max_length=50)
    dosage: str = Field(min_length=1, max_length=50)
    duration_days: int | None = Field(default=None, gt=0)
    instructions: str | None = Field(default=None, max_length=255)


class PrescriptionCreate(BaseModel):
    items: list[PrescriptionMedicineInput] = Field(min_length=1)


class PrescriptionStatusUpdate(BaseModel):
    status: Literal["pending", "preparing", "dispensed"]
    pharmacist_notes: str | None = None


class PrescriptionMedicineResponse(BaseModel):
    prescription_id: int
    consultation_id: int
    medicine_name: str
    strength: str | None
    dosage: str
    duration_days: int | None
    instructions: str | None
    status: str
    dispensed_by: int | None
    dispensed_at: datetime | None
    pharmacist_notes: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PrescriptionGroup(BaseModel):
    consultation_id: int
    appointment_id: int
    patient_id: int
    patient_name: str
    patient_phone: str | None
    doctor_id: int
    doctor_name: str
    appointment_date: date
    start_time: time
    medicines: list[PrescriptionMedicineResponse]


class InvoiceItemResponse(BaseModel):
    id: int
    description: str
    quantity: int
    unit_price: Decimal

    model_config = ConfigDict(from_attributes=True)


class InvoiceResponse(BaseModel):
    id: int
    invoice_no: str
    appointment_id: int | None
    total_amount: Decimal
    status: str
    issued_at: datetime
    due_date: date | None
    items: list[InvoiceItemResponse]


class PaymentCreate(BaseModel):
    method: Literal["cash", "card", "upi"] = "upi"


class PaymentResponse(BaseModel):
    id: int
    invoice_id: int
    amount: Decimal
    method: str
    transaction_ref: str | None
    paid_at: datetime

    model_config = ConfigDict(from_attributes=True)


class NotificationResponse(BaseModel):
    id: int
    type: str
    title: str
    message: str | None
    is_read: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BillingTotals(BaseModel):
    invoice_count: int
    total_invoiced: Decimal
    paid_total: Decimal
    due_total: Decimal


class VisitsPerWeek(BaseModel):
    week_start: date
    count: int


class DoctorLoad(BaseModel):
    doctor_id: int
    doctor_name: str
    appointments: int


class WeeklyRevenue(BaseModel):
    week_start: date
    amount: Decimal


class AppointmentStatusCount(BaseModel):
    status: str
    count: int


class AdminAnalytics(BaseModel):
    visits_per_week: list[VisitsPerWeek]
    revenue_per_week: list[WeeklyRevenue]
    revenue: Decimal
    doctor_load: list[DoctorLoad]
    new_patients: int
    new_patients_per_week: list[VisitsPerWeek]
    appointments_by_status: list[AppointmentStatusCount]


class PharmacyAnalyticsBucket(BaseModel):
    week_start: date
    created: int
    dispensed: int


class TopMedicine(BaseModel):
    medicine_name: str
    count: int


class PharmacyAnalytics(BaseModel):
    pending: int
    preparing: int
    dispensed: int
    prescriptions_per_week: list[PharmacyAnalyticsBucket]
    top_medicines: list[TopMedicine]
