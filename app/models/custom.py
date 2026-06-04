"""Custom field definitions and values (FR §6.3)."""
from typing import Optional
from sqlalchemy import String, Integer, Boolean, Text, JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import Base
from app.models.mixins import TimestampMixin


class CustomFieldDef(Base, TimestampMixin):
    __tablename__ = "custom_field_defs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    entity: Mapped[str] = mapped_column(String(20))  # customer|loan|stage
    key: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(80))
    field_type: Mapped[str] = mapped_column(String(20), default="text")  # text|number|date|dropdown|file
    options: Mapped[Optional[dict]] = mapped_column(JSON)  # for dropdown
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    internal_only: Mapped[bool] = mapped_column(Boolean, default=False)
    customer_visible: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class CustomFieldValue(Base, TimestampMixin):
    __tablename__ = "custom_field_values"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, nullable=False)
    field_id: Mapped[int] = mapped_column(Integer, nullable=False)
    entity: Mapped[str] = mapped_column(String(20))
    entity_id: Mapped[int] = mapped_column(Integer)
    value: Mapped[Optional[str]] = mapped_column(Text)
