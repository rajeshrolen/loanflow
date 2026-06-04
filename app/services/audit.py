"""Audit logging service (FR-1.9)."""
from flask import request, has_request_context
from flask_login import current_user

from app.extensions import db_session
from app.models.tenant import AuditLog


def log_event(action, entity_type=None, entity_id=None, detail=None, tenant_id=None, commit=True):
    actor_name = None
    user_id = None
    tid = tenant_id
    if has_request_context() and current_user.is_authenticated:
        actor_name = current_user.name
        user_id = current_user.id
        if tid is None:
            tid = current_user.tenant_id
    ip = request.remote_addr if has_request_context() else None
    entry = AuditLog(
        tenant_id=tid, user_id=user_id, actor_name=actor_name,
        action=action, entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        detail=detail, ip=ip,
    )
    db_session.add(entry)
    if commit:
        db_session.commit()
    return entry
