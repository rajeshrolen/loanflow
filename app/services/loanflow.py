"""Loan lifecycle stage-engine helpers (FR-5.x)."""
from datetime import datetime
from sqlalchemy import select

from app.extensions import db_session
from app.models.loan import LoanApplication, StageInstance, StageDefinition, DEFAULT_STAGES


def stage_template(tenant_id, loan_type=None):
    """Return the ordered stage definitions for a tenant (type-specific first)."""
    rows = db_session.execute(
        select(StageDefinition).where(
            StageDefinition.tenant_id == tenant_id,
            StageDefinition.active == True,  # noqa: E712
        ).order_by(StageDefinition.seq)
    ).scalars().all()
    typed = [r for r in rows if r.loan_type == loan_type]
    general = [r for r in rows if r.loan_type is None]
    chosen = typed or general
    if not chosen:
        return DEFAULT_STAGES  # fallback to built-in default
    return [{"seq": r.seq, "key": r.key, "name": r.name,
             "visibility": r.visibility, "sla_hours": r.sla_hours,
             "owner_role": r.owner_role} for r in chosen]


def instantiate_stages(loan: LoanApplication):
    """Create StageInstance rows for a new loan from the tenant template."""
    template = stage_template(loan.tenant_id, loan.loan_type)
    for i, s in enumerate(template):
        inst = StageInstance(
            tenant_id=loan.tenant_id, loan_id=loan.id, seq=s["seq"], key=s["key"],
            name=s["name"], visibility=s.get("visibility", "yes"),
            sla_hours=s.get("sla_hours"),
            status="active" if i == 0 else "pending",
            started_at=datetime.utcnow() if i == 0 else None,
            owner_id=loan.owner_id,
        )
        db_session.add(inst)
    loan.current_stage_seq = template[0]["seq"] if template else 1


def current_stage(loan: LoanApplication):
    for st in loan.stages:
        if st.seq == loan.current_stage_seq:
            return st
    return loan.stages[0] if loan.stages else None


def advance_stage(loan: LoanApplication, to_seq=None):
    """Mark current stage done and activate the next (or a specific) stage."""
    stages = sorted(loan.stages, key=lambda s: s.seq)
    cur = current_stage(loan)
    if cur and cur.status != "done":
        cur.status = "done"
        cur.completed_at = datetime.utcnow()

    if to_seq is not None:
        nxt = next((s for s in stages if s.seq == to_seq), None)
    else:
        nxt = next((s for s in stages if s.seq > (cur.seq if cur else 0)), None)

    if nxt:
        nxt.status = "active"
        if not nxt.started_at:
            nxt.started_at = datetime.utcnow()
        loan.current_stage_seq = nxt.seq
        if nxt.key == "closed":
            loan.status = "closed"
    else:
        loan.status = "closed"
    return nxt


def sla_state(stage: StageInstance):
    """Return 'ok' | 'due' | 'breached' for an active stage's SLA."""
    if not stage.sla_hours or stage.status != "active" or not stage.started_at:
        return "ok"
    elapsed = (datetime.utcnow() - stage.started_at).total_seconds() / 3600
    if elapsed > stage.sla_hours:
        return "breached"
    if elapsed > stage.sla_hours * 0.75:
        return "due"
    return "ok"
