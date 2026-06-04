"""Super Admin console (FR-10.x) — Phase 1 baseline; expanded in Phase 5."""
from flask import Blueprint, render_template, redirect, url_for, flash, request, session
from flask_login import login_required, login_user, current_user
from sqlalchemy import select

from app.extensions import db_session
from app.models.tenant import Tenant, AuditLog, User, ROLE_TENANT_ADMIN
from app.models.subscription import Subscription, Plan
from app.models.lender import Lender, LenderProduct
from app.services.audit import log_event
from app.utils.security import super_admin_required
from app.utils.filters import get_date_filter, apply_date, csv_response

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/tenants")
@login_required
@super_admin_required
def tenants():
    rows = db_session.execute(
        select(Tenant).order_by(Tenant.created_at.desc())
    ).scalars().all()
    subs = {s.tenant_id: s for s in db_session.execute(select(Subscription)).scalars().all()}
    return render_template("admin/tenants.html", tenants=rows, subs=subs)


@admin_bp.route("/tenants/<int:tid>/status/<action>")
@login_required
@super_admin_required
def tenant_status(tid, action):
    t = db_session.get(Tenant, tid)
    if not t:
        flash("Tenant not found.", "danger")
        return redirect(url_for("admin.tenants"))
    if action in ("suspend", "activate", "delete"):
        t.status = {"suspend": "suspended", "activate": "active", "delete": "deleted"}[action]
        db_session.commit()
        log_event(f"tenant.{action}", "Tenant", tid, tenant_id=tid)
        flash(f"Tenant '{t.business_name}' {t.status}.", "success")
    return redirect(url_for("admin.tenants"))


@admin_bp.route("/plans")
@login_required
@super_admin_required
def plans():
    rows = db_session.execute(select(Plan).order_by(Plan.sort_order)).scalars().all()
    return render_template("admin/plans.html", plans=rows)


@admin_bp.route("/plans/new", methods=["GET", "POST"])
@admin_bp.route("/plans/<int:pid>/edit", methods=["GET", "POST"])
@login_required
@super_admin_required
def plan_edit(pid=None):
    plan = db_session.get(Plan, pid) if pid else None
    if request.method == "POST":
        f = request.form
        if not plan:
            code = f.get("code", "").strip().lower()
            if not code:
                flash("Plan code is required.", "danger")
                return render_template("admin/plan_form.html", plan=None)
            if db_session.execute(select(Plan).where(Plan.code == code)).scalar_one_or_none():
                flash(f"A plan with code '{code}' already exists.", "warning")
                return render_template("admin/plan_form.html", plan=None)
            plan = Plan(code=code)
            db_session.add(plan)
        plan.name = f.get("name", "").strip()
        plan.description = f.get("description", "").strip() or None
        plan.price_monthly = float(f.get("price_monthly") or 0)
        plan.price_annual = float(f.get("price_annual") or 0)
        plan.trial_days = int(f.get("trial_days") or 0)
        plan.max_users = int(f.get("max_users") or 1)
        plan.max_customers = int(f.get("max_customers") or 50)
        plan.credit_check_quota = int(f.get("credit_check_quota") or 10)
        plan.sort_order = int(f.get("sort_order") or 0)
        plan.is_active = f.get("is_active") == "1"
        plan.features = {"white_label": f.get("white_label") == "1",
                         "custom_roles": f.get("custom_roles") == "1"}
        db_session.commit()
        log_event("plan.save", "Plan", plan.id, detail=plan.name)
        flash("Plan saved.", "success")
        return redirect(url_for("admin.plans"))
    return render_template("admin/plan_form.html", plan=plan)


@admin_bp.route("/plans/<int:pid>/retire")
@login_required
@super_admin_required
def plan_retire(pid):
    p = db_session.get(Plan, pid)
    if p:
        p.is_active = not p.is_active
        db_session.commit()
        log_event("plan.retire" if not p.is_active else "plan.activate", "Plan", p.id)
        flash(f"Plan {'retired' if not p.is_active else 'activated'}.", "info")
    return redirect(url_for("admin.plans"))


@admin_bp.route("/impersonate/<int:tid>")
@login_required
@super_admin_required
def impersonate(tid):
    """Log in as a tenant admin for support (FR-10.7). Auditable."""
    admin = db_session.execute(
        select(User).where(User.tenant_id == tid, User.role == ROLE_TENANT_ADMIN,
                           User.is_active_flag == True)  # noqa: E712
    ).scalars().first()
    if not admin:
        flash("No active tenant admin to impersonate.", "warning")
        return redirect(url_for("admin.tenants"))
    log_event("tenant.impersonate", "Tenant", tid, detail=admin.email, tenant_id=tid)
    session["impersonator"] = current_user.id
    login_user(admin)
    flash(f"You are now impersonating {admin.name}. Sign out to return.", "warning")
    return redirect(url_for("main.dashboard"))


@admin_bp.route("/audit")
@login_required
@super_admin_required
def audit():
    df = get_date_filter()
    action = request.args.get("action", "").strip()
    stmt = apply_date(select(AuditLog), AuditLog.created_at, df)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    rows = db_session.execute(
        stmt.order_by(AuditLog.created_at.desc()).limit(500)
    ).scalars().all()
    prefixes = sorted({(r.action.split(".")[0] if r.action else "") for r in
                       db_session.execute(select(AuditLog).limit(2000)).scalars().all()})
    return render_template("admin/audit.html", rows=rows, df=df, action=action,
                           prefixes=[p for p in prefixes if p])


@admin_bp.route("/audit.csv")
@login_required
@super_admin_required
def audit_csv():
    df = get_date_filter()
    action = request.args.get("action", "").strip()
    stmt = apply_date(select(AuditLog), AuditLog.created_at, df)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    rows = db_session.execute(stmt.order_by(AuditLog.created_at.desc()).limit(5000)).scalars().all()
    header = ["When", "Tenant", "Actor", "Action", "Entity", "Entity ID", "Detail", "IP"]
    out = [[r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            r.tenant_id or "", r.actor_name or "system", r.action,
            r.entity_type or "", r.entity_id or "", r.detail or "", r.ip or ""]
           for r in rows]
    return csv_response("loanflow_audit.csv", header, out)
