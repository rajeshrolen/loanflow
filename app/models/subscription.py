"""Subscription plans, tenant subscriptions, invoices (FR-2.x)."""
from datetime import datetime, date
from typing import Optional
from sqlalchemy import String, Integer, Boolean, ForeignKey, DateTime, Date, Numeric, JSON, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import Base
from app.models.mixins import TimestampMixin


class Plan(Base, TimestampMixin):
    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255))
    price_monthly: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    price_annual: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    trial_days: Mapped[int] = mapped_column(Integer, default=0)
    # limits
    max_users: Mapped[int] = mapped_column(Integer, default=3)
    max_customers: Mapped[int] = mapped_column(Integer, default=100)
    credit_check_quota: Mapped[int] = mapped_column(Integer, default=25)
    features: Mapped[Optional[dict]] = mapped_column(JSON)  # white_label, custom_roles, etc.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Subscription(Base, TimestampMixin):
    __tablename__ = "subscriptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    plan_id: Mapped[Optional[int]] = mapped_column(ForeignKey("plans.id"))
    status: Mapped[str] = mapped_column(String(20), default="trial")  # trial|active|past_due|cancelled
    billing_cycle: Mapped[str] = mapped_column(String(10), default="monthly")  # monthly|annual|trial
    trial_ends_at: Mapped[Optional[date]] = mapped_column(Date)
    current_period_end: Mapped[Optional[date]] = mapped_column(Date)
    credit_checks_used: Mapped[int] = mapped_column(Integer, default=0)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)

    tenant = relationship("Tenant", back_populates="subscription")
    plan = relationship("Plan")
    invoices: Mapped[list["Invoice"]] = relationship(back_populates="subscription")


class Invoice(Base, TimestampMixin):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    subscription_id: Mapped[Optional[int]] = mapped_column(ForeignKey("subscriptions.id"))
    number: Mapped[str] = mapped_column(String(40), unique=True)
    amount: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(20), default="paid")  # paid|due|failed|refunded
    period_label: Mapped[Optional[str]] = mapped_column(String(60))
    issued_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    subscription = relationship("Subscription", back_populates="invoices")
