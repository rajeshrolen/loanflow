"""Loan applications and the configurable stage engine (FR-5.x)."""
from datetime import datetime, date
from typing import Optional
from sqlalchemy import String, Integer, Boolean, ForeignKey, DateTime, Date, Numeric, Text, JSON, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import Base
from app.models.mixins import TimestampMixin

LOAN_TYPES = ["Home", "Personal", "Business", "LAP", "Auto", "Education", "Gold"]

# Default lifecycle (SRS §3.5). visibility: yes|partial|summary|status|action|no
DEFAULT_STAGES = [
    {"seq": 1, "key": "lead", "name": "Lead / Enquiry", "visibility": "yes", "sla_hours": 24},
    {"seq": 2, "key": "eligibility", "name": "Eligibility & Credit", "visibility": "partial", "sla_hours": 48},
    {"seq": 3, "key": "documents", "name": "Document Collection", "visibility": "action", "sla_hours": 72},
    {"seq": 4, "key": "bank_selection", "name": "Bank Selection & Rates", "visibility": "summary", "sla_hours": 48},
    {"seq": 5, "key": "submission", "name": "Application Submission", "visibility": "yes", "sla_hours": 24},
    {"seq": 6, "key": "processing", "name": "Processing / Underwriting", "visibility": "status", "sla_hours": 120},
    {"seq": 7, "key": "sanction", "name": "Sanction", "visibility": "yes", "sla_hours": 48},
    {"seq": 8, "key": "disbursement", "name": "Disbursement", "visibility": "yes", "sla_hours": 72},
    {"seq": 9, "key": "payout", "name": "Payout / Commission", "visibility": "no", "sla_hours": 168},
    {"seq": 10, "key": "closed", "name": "Closed / Rejected", "visibility": "yes", "sla_hours": None},
]


class StageDefinition(Base, TimestampMixin):
    """Per-tenant configurable stage template (FR-5.3, §6.2)."""
    __tablename__ = "stage_definitions"
    __table_args__ = (Index("ix_stagedef_tenant", "tenant_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    loan_type: Mapped[Optional[str]] = mapped_column(String(30))  # null = applies to all types
    seq: Mapped[int] = mapped_column(Integer, default=0)
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    visibility: Mapped[str] = mapped_column(String(12), default="yes")
    sla_hours: Mapped[Optional[int]] = mapped_column(Integer)
    owner_role: Mapped[Optional[str]] = mapped_column(String(30))
    mandatory_fields: Mapped[Optional[dict]] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class LoanApplication(Base, TimestampMixin):
    __tablename__ = "loan_applications"
    __table_args__ = (Index("ix_loan_tenant", "tenant_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False)
    ref_no: Mapped[str] = mapped_column(String(40))
    loan_type: Mapped[str] = mapped_column(String(30), default="Personal")
    amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    tenure_months: Mapped[Optional[int]] = mapped_column(Integer)
    purpose: Mapped[Optional[str]] = mapped_column(String(255))
    co_applicant: Mapped[Optional[str]] = mapped_column(String(120))
    owner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    current_stage_seq: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|closed|rejected

    # outcome fields (sanction/disbursement/payout)
    selected_lender_id: Mapped[Optional[int]] = mapped_column(Integer)
    sanctioned_amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    sanctioned_rate: Mapped[Optional[float]] = mapped_column(Numeric(6, 3))
    sanctioned_tenure: Mapped[Optional[int]] = mapped_column(Integer)
    disbursed_at: Mapped[Optional[date]] = mapped_column(Date)
    commission_amount: Mapped[Optional[float]] = mapped_column(Numeric(12, 2))
    outcome_reason: Mapped[Optional[str]] = mapped_column(String(255))

    customer = relationship("Customer", back_populates="loans")
    stages: Mapped[list["StageInstance"]] = relationship(
        back_populates="loan", cascade="all, delete-orphan", order_by="StageInstance.seq"
    )
    owner = relationship("User", foreign_keys=[owner_id])


class StageInstance(Base, TimestampMixin):
    __tablename__ = "stage_instances"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loan_applications.id"))
    seq: Mapped[int] = mapped_column(Integer, default=0)
    key: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(80))
    visibility: Mapped[str] = mapped_column(String(12), default="yes")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|active|done|skipped
    owner_id: Mapped[Optional[int]] = mapped_column(Integer)
    sla_hours: Mapped[Optional[int]] = mapped_column(Integer)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    data: Mapped[Optional[dict]] = mapped_column(JSON)  # stage-specific captured fields

    loan = relationship("LoanApplication", back_populates="stages")


class LoanNote(Base):
    __tablename__ = "loan_notes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loan_applications.id"))
    stage_seq: Mapped[Optional[int]] = mapped_column(Integer)
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    actor_name: Mapped[Optional[str]] = mapped_column(String(120))
    internal_only: Mapped[bool] = mapped_column(Boolean, default=True)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
