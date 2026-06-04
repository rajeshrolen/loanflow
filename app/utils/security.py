"""RBAC decorators and tenant-scoping helpers (FR-1.4, FR-1.8)."""
from functools import wraps
from flask import abort
from flask_login import current_user
from sqlalchemy import select

from app.extensions import db_session


def roles_required(*roles):
    """Allow only users whose role is in `roles`."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if current_user.role not in roles:
                abort(403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def super_admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_super_admin:
            abort(403)
        return fn(*args, **kwargs)
    return wrapper


def staff_required(fn):
    """Tenant Admin or Staff only (not customer, not super admin)."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_staff:
            abort(403)
        return fn(*args, **kwargs)
    return wrapper


def tenant_admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_tenant_admin:
            abort(403)
        return fn(*args, **kwargs)
    return wrapper


def current_tenant_id():
    """The tenant scope for the current request, or None for super admin."""
    if current_user.is_authenticated:
        return current_user.tenant_id
    return None


def tenant_scoped(model_cls):
    """Return a SELECT for `model_cls` filtered to the current tenant.

    This is the single chokepoint enforcing FR-1.8 (no cross-tenant access).
    """
    stmt = select(model_cls)
    if current_user.is_super_admin:
        return stmt  # super admin may query across tenants explicitly
    tid = current_tenant_id()
    if tid is None:
        abort(403)
    return stmt.where(model_cls.tenant_id == tid)


def get_scoped_or_404(model_cls, obj_id):
    """Fetch one row by id, enforcing tenant scope; 404 if not found/visible."""
    obj = db_session.get(model_cls, obj_id)
    if obj is None:
        abort(404)
    tid = current_tenant_id()
    if not current_user.is_super_admin:
        if getattr(obj, "tenant_id", None) != tid:
            abort(404)
    return obj
