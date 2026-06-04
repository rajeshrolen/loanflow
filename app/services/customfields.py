"""Helpers to load/save custom field definitions and values (FR §6.3)."""
from sqlalchemy import select
from app.extensions import db_session
from app.models.custom import CustomFieldDef, CustomFieldValue


def defs_for(tenant_id, entity, include_internal=True):
    stmt = (select(CustomFieldDef)
            .where(CustomFieldDef.tenant_id == tenant_id,
                   CustomFieldDef.entity == entity,
                   CustomFieldDef.active == True)  # noqa: E712
            .order_by(CustomFieldDef.sort_order, CustomFieldDef.id))
    rows = db_session.execute(stmt).scalars().all()
    if not include_internal:
        rows = [r for r in rows if not r.internal_only]
    return rows


def values_for(tenant_id, entity, entity_id):
    rows = db_session.execute(
        select(CustomFieldValue).where(
            CustomFieldValue.tenant_id == tenant_id,
            CustomFieldValue.entity == entity,
            CustomFieldValue.entity_id == entity_id)
    ).scalars().all()
    return {r.field_id: r.value for r in rows}


def save_values(tenant_id, entity, entity_id, form):
    """Persist custom field values from a posted form (keys: cf_<field_id>)."""
    existing = {v.field_id: v for v in db_session.execute(
        select(CustomFieldValue).where(
            CustomFieldValue.tenant_id == tenant_id,
            CustomFieldValue.entity == entity,
            CustomFieldValue.entity_id == entity_id)
    ).scalars().all()}
    for d in defs_for(tenant_id, entity):
        key = f"cf_{d.id}"
        if key in form:
            val = form.get(key, "").strip()
            if d.id in existing:
                existing[d.id].value = val
            else:
                db_session.add(CustomFieldValue(
                    tenant_id=tenant_id, field_id=d.id, entity=entity,
                    entity_id=entity_id, value=val))
