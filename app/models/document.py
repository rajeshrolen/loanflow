"""Document requests and stored documents (FR-6.x)."""
from datetime import datetime, date
from typing import Optional
from sqlalchemy import String, Integer, Boolean, ForeignKey, DateTime, Date, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import Base
from app.models.mixins import TimestampMixin


class DocumentRequest(Base, TimestampMixin):
    __tablename__ = "document_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    loan_id: Mapped[Optional[int]] = mapped_column(ForeignKey("loan_applications.id"))
    stage_seq: Mapped[Optional[int]] = mapped_column(Integer)
    doc_type: Mapped[str] = mapped_column(String(80), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    due_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|received|verified|rejected
    requested_by: Mapped[Optional[int]] = mapped_column(Integer)

    documents: Mapped[list["Document"]] = relationship(back_populates="request")


class Document(Base, TimestampMixin):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"))
    loan_id: Mapped[Optional[int]] = mapped_column(ForeignKey("loan_applications.id"))
    request_id: Mapped[Optional[int]] = mapped_column(ForeignKey("document_requests.id"))
    doc_type: Mapped[str] = mapped_column(String(80))
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255))
    mime: Mapped[Optional[str]] = mapped_column(String(120))
    size_bytes: Mapped[Optional[int]] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="received")  # received|verified|rejected
    remarks: Mapped[Optional[str]] = mapped_column(Text)
    uploaded_by: Mapped[Optional[int]] = mapped_column(Integer)
    uploaded_by_role: Mapped[Optional[str]] = mapped_column(String(20))

    request = relationship("DocumentRequest", back_populates="documents")
