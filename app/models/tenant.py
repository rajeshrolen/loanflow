"""Tenancy, users, RBAC, audit, and OTP models."""
from datetime import datetime
from typing import Optional
from sqlalchemy import String, Integer, Boolean, ForeignKey, DateTime, Text, JSON, UniqueConstraint, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from app.extensions import Base
from app.models.mixins import TimestampMixin

# Built-in role keys
ROLE_SUPER_ADMIN = "super_admin"
ROLE_TENANT_ADMIN = "tenant_admin"
ROLE_STAFF = "staff"
ROLE_CUSTOMER = "customer"


class Tenant(Base, TimestampMixin):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_name: Mapped[str] = mapped_column(String(180), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    owner_name: Mapped[Optional[str]] = mapped_column(String(120))
    contact_email: Mapped[str] = mapped_column(String(160), nullable=False)
    contact_mobile: Mapped[Optional[str]] = mapped_column(String(20))
    gst: Mapped[Optional[str]] = mapped_column(String(20))
    pan: Mapped[Optional[str]] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|suspended|deleted

    # Branding (Phase 5 expands; defaults provided now)
    logo_url: Mapped[Optional[str]] = mapped_column(String(255))
    brand_primary: Mapped[str] = mapped_column(String(9), default="#2563eb")
    brand_accent: Mapped[str] = mapped_column(String(9), default="#0ea5e9")

    settings: Mapped[Optional[dict]] = mapped_column(JSON)  # mfa_required, etc.

    users: Mapped[list["User"]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan",
        foreign_keys="User.tenant_id",
    )
    subscription = relationship("Subscription", back_populates="tenant", uselist=False)


class User(Base, TimestampMixin, UserMixin):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_user_tenant_email"),
        Index("ix_user_email", "email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tenants.id"), nullable=True)  # null for super admin
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), nullable=False)
    mobile: Mapped[Optional[str]] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False, default=ROLE_STAFF)
    is_active_flag: Mapped[bool] = mapped_column(Boolean, default=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    mobile_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    # For customer-role users: link to their Customer record
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"))

    tenant: Mapped[Optional[Tenant]] = relationship(
        back_populates="users", foreign_keys=[tenant_id]
    )

    # --- auth helpers ---
    # NOTE: pbkdf2:sha256 is used explicitly because some Python builds
    # (e.g. Apple CommandLineTools 3.9) ship without hashlib.scrypt, which is
    # Werkzeug's default. pbkdf2 is always available in the stdlib.
    def set_password(self, raw: str):
        self.password_hash = generate_password_hash(raw, method="pbkdf2:sha256")

    def check_password(self, raw: str) -> bool:
        return check_password_hash(self.password_hash, raw)

    # Flask-Login: account active state
    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return self.is_active_flag and self.status_ok

    @property
    def status_ok(self) -> bool:
        if self.tenant is not None:
            return self.tenant.status == "active"
        return True

    @property
    def is_super_admin(self) -> bool:
        return self.role == ROLE_SUPER_ADMIN

    @property
    def is_tenant_admin(self) -> bool:
        return self.role == ROLE_TENANT_ADMIN

    @property
    def is_staff(self) -> bool:
        return self.role in (ROLE_TENANT_ADMIN, ROLE_STAFF)

    @property
    def is_customer(self) -> bool:
        return self.role == ROLE_CUSTOMER


class OtpToken(Base):
    """Short-lived OTP codes for email/mobile verification & MFA."""
    __tablename__ = "otp_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    identifier: Mapped[str] = mapped_column(String(160), nullable=False)  # email or mobile
    channel: Mapped[str] = mapped_column(String(12), nullable=False)  # email|sms
    purpose: Mapped[str] = mapped_column(String(24), nullable=False)  # verify|mfa|reset
    code: Mapped[str] = mapped_column(String(10), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AuditLog(Base):
    """Security-relevant and business audit events (FR-1.9, FR-5.8, FR-10.6)."""
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer)  # null = platform-level
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    actor_name: Mapped[Optional[str]] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[Optional[str]] = mapped_column(String(60))
    entity_id: Mapped[Optional[str]] = mapped_column(String(60))
    detail: Mapped[Optional[str]] = mapped_column(Text)
    ip: Mapped[Optional[str]] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# --- Optional custom RBAC scaffolding (Phase 5 surfaces UI; tables exist now) ---
class Role(Base, TimestampMixin):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_role_tenant_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer)  # null = built-in/global
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(160))


class RolePermission(Base):
    __tablename__ = "role_permissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"))
    permission_id: Mapped[int] = mapped_column(ForeignKey("permissions.id"))
