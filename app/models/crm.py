"""CRM: customers/leads, activity timeline, tasks (FR-3.x)."""
from datetime import datetime, date
from typing import Optional
from sqlalchemy import String, Integer, Boolean, ForeignKey, DateTime, Date, Numeric, Text, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import Base
from app.models.mixins import TimestampMixin

PIPELINE_STAGES = ["New", "Contacted", "Qualified", "Converted", "Lost"]


class Customer(Base, TimestampMixin):
    __tablename__ = "customers"
    __table_args__ = (
        Index("ix_customer_tenant", "tenant_id"),
        Index("ix_customer_mobile", "tenant_id", "mobile"),
        Index("ix_customer_pan", "tenant_id", "pan"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    dob: Mapped[Optional[date]] = mapped_column(Date)
    pan: Mapped[Optional[str]] = mapped_column(String(20))
    mobile: Mapped[Optional[str]] = mapped_column(String(20))
    email: Mapped[Optional[str]] = mapped_column(String(160))
    address: Mapped[Optional[str]] = mapped_column(Text)
    employment_type: Mapped[Optional[str]] = mapped_column(String(40))  # salaried|self-employed|business
    employer: Mapped[Optional[str]] = mapped_column(String(160))
    monthly_income: Mapped[Optional[float]] = mapped_column(Numeric(12, 2))

    lead_source: Mapped[Optional[str]] = mapped_column(String(60))
    tags: Mapped[Optional[str]] = mapped_column(String(255))  # comma-separated
    pipeline_stage: Mapped[str] = mapped_column(String(40), default="New")
    owner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    portal_enabled: Mapped[bool] = mapped_column(Boolean, default=False)

    owner = relationship("User", foreign_keys=[owner_id])
    activities: Mapped[list["Activity"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan", order_by="Activity.created_at.desc()"
    )
    loans = relationship("LoanApplication", back_populates="customer")


class Activity(Base):
    __tablename__ = "activities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    actor_name: Mapped[Optional[str]] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(30), default="note")  # note|call|email|status|system
    summary: Mapped[str] = mapped_column(String(255))
    body: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    customer = relationship("Customer", back_populates="activities")


class Task(Base, TimestampMixin):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"))
    assigned_to: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    due_date: Mapped[Optional[date]] = mapped_column(Date)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
