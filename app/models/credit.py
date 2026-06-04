"""Credit/CIBIL checks and consent (FR-4.x)."""
from datetime import datetime
from typing import Optional
from sqlalchemy import String, Integer, ForeignKey, DateTime, JSON, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import Base
from app.models.mixins import TimestampMixin


class Consent(Base):
    __tablename__ = "consents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    purpose: Mapped[str] = mapped_column(String(60), default="credit_check")
    granted_by: Mapped[Optional[str]] = mapped_column(String(120))
    ip: Mapped[Optional[str]] = mapped_column(String(60))
    detail: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class CreditReport(Base, TimestampMixin):
    __tablename__ = "credit_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    consent_id: Mapped[Optional[int]] = mapped_column(ForeignKey("consents.id"))
    bureau: Mapped[str] = mapped_column(String(30), default="CIBIL")
    score: Mapped[Optional[int]] = mapped_column(Integer)
    score_band: Mapped[Optional[str]] = mapped_column(String(20))  # Poor|Fair|Good|Excellent
    highlights: Mapped[Optional[dict]] = mapped_column(JSON)
    raw: Mapped[Optional[dict]] = mapped_column(JSON)
    pulled_by: Mapped[Optional[int]] = mapped_column(Integer)

    customer = relationship("Customer")
