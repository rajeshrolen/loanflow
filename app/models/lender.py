"""Lender catalog, products, offers, commission slabs (FR-7.x)."""
from typing import Optional
from sqlalchemy import String, Integer, Boolean, ForeignKey, Numeric, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import Base
from app.models.mixins import TimestampMixin


class Lender(Base, TimestampMixin):
    __tablename__ = "lenders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer)  # null = global catalog
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    logo_url: Mapped[Optional[str]] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    products: Mapped[list["LenderProduct"]] = relationship(back_populates="lender")


class LenderProduct(Base, TimestampMixin):
    __tablename__ = "lender_products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer)
    lender_id: Mapped[int] = mapped_column(ForeignKey("lenders.id"))
    loan_type: Mapped[str] = mapped_column(String(30), default="Personal")
    name: Mapped[str] = mapped_column(String(120))
    interest_rate: Mapped[Optional[float]] = mapped_column(Numeric(6, 3))  # annual %
    processing_fee_pct: Mapped[Optional[float]] = mapped_column(Numeric(5, 3))
    min_tenure: Mapped[Optional[int]] = mapped_column(Integer)
    max_tenure: Mapped[Optional[int]] = mapped_column(Integer)
    min_amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    max_amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    eligibility_notes: Mapped[Optional[str]] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    lender = relationship("Lender", back_populates="products")


class Offer(Base, TimestampMixin):
    __tablename__ = "offers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loan_applications.id"))
    lender_id: Mapped[Optional[int]] = mapped_column(Integer)
    lender_name: Mapped[str] = mapped_column(String(120))
    product_name: Mapped[Optional[str]] = mapped_column(String(120))
    interest_rate: Mapped[Optional[float]] = mapped_column(Numeric(6, 3))
    processing_fee_pct: Mapped[Optional[float]] = mapped_column(Numeric(5, 3))
    tenure_months: Mapped[Optional[int]] = mapped_column(Integer)
    amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    emi: Mapped[Optional[float]] = mapped_column(Numeric(12, 2))
    total_cost: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    shortlisted: Mapped[bool] = mapped_column(Boolean, default=False)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)


class CommissionSlab(Base, TimestampMixin):
    __tablename__ = "commission_slabs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    lender_id: Mapped[Optional[int]] = mapped_column(Integer)
    loan_type: Mapped[Optional[str]] = mapped_column(String(30))
    rate_pct: Mapped[Optional[float]] = mapped_column(Numeric(6, 3))
    notes: Mapped[Optional[str]] = mapped_column(Text)
