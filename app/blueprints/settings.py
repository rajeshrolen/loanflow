"""Tenant settings & customization (§6.x, FR-1.5)."""
import secrets
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from sqlalchemy import select, func

from app.extensions import db_session
from app.models.tenant import (Tenant, User, ROLE_TENANT_ADMIN, ROLE_STAFF, ROLE_CUSTOMER)
from app.models.loan import StageDefinition, LOAN_TYPES
from app.models.custom import CustomFieldDef
from app.services.audit import log_event
from app.services import limits, providers
from app.utils.security import tenant_admin_required, current_tenant_id

settings_bp = Blueprint("settings", __name__)


@settings_bp.route("/")
@login_required
@tenant_admin_required
def index():
    return redirect(url_for("settings.branding"))


# ---------- Branding (§6.1) ----------
@settings_bp.route("/branding", methods=["GET", "POST"])
@login_required
@tenant_admin_required
def branding():
    t = db_session.get(Tenant, current_tenant_id())
    if request.method == "POST":
        t.business_name = request.form.get("business_name", t.business_name).strip()
        t.brand_primary = request.form.get("brand_primary", t.brand_primary)
        t.brand_accent = request.form.get("brand_accent", t.brand_accent)
        t.logo_url = request.form.get("logo_url", "").strip() or None
        db_session.commit()
        log_event("settings.branding", "Tenant", t.id)
        flash("Branding updated.", "success")
        return redirect(url_for("settings.branding"))
    return render_template("settings/branding.html", t=t, tab="branding")


# ---------- Team / users (FR-1.5) ----------
@settings_bp.route("/team", methods=["GET", "POST"])
@login_required
@tenant_admin_required
def team():
    tid = current_tenant_id()
    if request.method == "POST":
        if not limits.can_add_user(tid):
            flash("User limit reached for your plan. Please upgrade.", "warning")
            return redirect(url_for("billing.index"))
        email = request.form.get("email", "").strip().lower()
        name = request.form.get("name", "").strip()
        role = request.form.get("role", ROLE_STAFF)
        if role not in (ROLE_TENANT_ADMIN, ROLE_STAFF):
            role = ROLE_STAFF
        if not email or not name:
            flash("Name and email are required.", "danger")
            return redirect(url_for("settings.team"))
        dup = db_session.execute(
            select(User).where(User.tenant_id == tid, User.email == email)
        ).scalar_one_or_none()
        if dup:
            flash("A user with this email already exists.", "warning")
            return redirect(url_for("settings.team"))
        temp = secrets.token_urlsafe(8)
        u = User(tenant_id=tid, name=name, email=email, role=role,
                 is_active_flag=True, email_verified=True, mobile_verified=True)
        u.set_password(temp)
        db_session.add(u)
        db_session.commit()
        log_event("user.invite", "User", u.id, detail=f"{email}/{role}")
        providers.send_email(email, "You've been invited to LoanFlow",
                             f"Hello {name},\n\nLogin: {email}\nTemp password: {temp}")
        flash(f"Invited {name}. Temp password (also emailed): {temp}", "success")
        return redirect(url_for("settings.team"))

    members = db_session.execute(
        select(User).where(User.tenant_id == tid, User.role != ROLE_CUSTOMER)
        .order_by(User.role, User.name)
    ).scalars().all()
    return render_template("settings/team.html", members=members, tab="team",
                           limit=limits.plan_limits(tid)["max_users"],
                           used=limits.staff_count(tid))


@settings_bp.route("/team/<int:uid>/<action>")
@login_required
@tenant_admin_required
def team_action(uid, action):
    u = db_session.get(User, uid)
    if not u or u.tenant_id != current_tenant_id() or u.role == ROLE_CUSTOMER:
        flash("User not found.", "danger")
        return redirect(url_for("settings.team"))
    if u.id == current_user.id:
        flash("You can't change your own account here.", "warning")
        return redirect(url_for("settings.team"))
    if action == "deactivate":
        u.is_active_flag = False
    elif action == "activate":
        u.is_active_flag = True
    elif action == "make_admin":
        u.role = ROLE_TENANT_ADMIN
    elif action == "make_staff":
        u.role = ROLE_STAFF
    db_session.commit()
    log_event(f"user.{action}", "User", u.id)
    flash("Team updated.", "success")
    return redirect(url_for("settings.team"))


# ---------- Workflow stages (§6.2) ----------
@settings_bp.route("/workflow", methods=["GET", "POST"])
@login_required
@tenant_admin_required
def workflow():
    tid = current_tenant_id()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name:
            maxseq = db_session.execute(
                select(func.coalesce(func.max(StageDefinition.seq), 0))
                .where(StageDefinition.tenant_id == tid, StageDefinition.loan_type.is_(None))
            ).scalar() or 0
            db_session.add(StageDefinition(
                tenant_id=tid, loan_type=None, seq=maxseq + 1,
                key=name.lower().replace(" ", "_")[:40], name=name,
                visibility=request.form.get("visibility", "yes"),
                sla_hours=int(request.form["sla_hours"]) if request.form.get("sla_hours") else None,
                active=True))
            db_session.commit()
            flash("Stage added.", "success")
        return redirect(url_for("settings.workflow"))
    stages = db_session.execute(
        select(StageDefinition).where(StageDefinition.tenant_id == tid,
                                      StageDefinition.loan_type.is_(None))
        .order_by(StageDefinition.seq)
    ).scalars().all()
    return render_template("settings/workflow.html", stages=stages, tab="workflow")


@settings_bp.route("/workflow/<int:sid>/save", methods=["POST"])
@login_required
@tenant_admin_required
def workflow_save(sid):
    s = db_session.get(StageDefinition, sid)
    if not s or s.tenant_id != current_tenant_id():
        flash("Stage not found.", "danger")
        return redirect(url_for("settings.workflow"))
    s.name = request.form.get("name", s.name).strip()
    s.visibility = request.form.get("visibility", s.visibility)
    s.sla_hours = int(request.form["sla_hours"]) if request.form.get("sla_hours") else None
    s.seq = int(request.form["seq"]) if request.form.get("seq") else s.seq
    db_session.commit()
    flash("Stage updated.", "success")
    return redirect(url_for("settings.workflow"))


@settings_bp.route("/workflow/<int:sid>/delete")
@login_required
@tenant_admin_required
def workflow_delete(sid):
    s = db_session.get(StageDefinition, sid)
    if s and s.tenant_id == current_tenant_id():
        db_session.delete(s)
        db_session.commit()
        flash("Stage removed.", "info")
    return redirect(url_for("settings.workflow"))


# ---------- Custom fields (§6.3) ----------
@settings_bp.route("/fields", methods=["GET", "POST"])
@login_required
@tenant_admin_required
def fields():
    tid = current_tenant_id()
    if request.method == "POST":
        label = request.form.get("label", "").strip()
        if label:
            choices = [c.strip() for c in request.form.get("choices", "").split(",") if c.strip()]
            db_session.add(CustomFieldDef(
                tenant_id=tid, entity=request.form.get("entity", "customer"),
                key=label.lower().replace(" ", "_")[:40], label=label,
                field_type=request.form.get("field_type", "text"),
                options={"choices": choices} if choices else None,
                required=request.form.get("required") == "1",
                internal_only=request.form.get("internal_only") == "1",
                customer_visible=request.form.get("customer_visible") == "1",
                active=True))
            db_session.commit()
            flash("Custom field added.", "success")
        return redirect(url_for("settings.fields"))
    defs = db_session.execute(
        select(CustomFieldDef).where(CustomFieldDef.tenant_id == tid)
        .order_by(CustomFieldDef.entity, CustomFieldDef.sort_order)
    ).scalars().all()
    return render_template("settings/fields.html", defs=defs, tab="fields")


@settings_bp.route("/fields/<int:fid>/delete")
@login_required
@tenant_admin_required
def fields_delete(fid):
    d = db_session.get(CustomFieldDef, fid)
    if d and d.tenant_id == current_tenant_id():
        d.active = False
        db_session.commit()
        flash("Field removed.", "info")
    return redirect(url_for("settings.fields"))


# ---------- Security (FR-1.7) ----------
@settings_bp.route("/security", methods=["GET", "POST"])
@login_required
@tenant_admin_required
def security():
    t = db_session.get(Tenant, current_tenant_id())
    if request.method == "POST":
        s = dict(t.settings or {})
        s["mfa_required"] = request.form.get("mfa_required") == "1"
        t.settings = s
        db_session.commit()
        log_event("settings.security", "Tenant", t.id)
        flash("Security settings updated.", "success")
        return redirect(url_for("settings.security"))
    return render_template("settings/security.html", t=t, tab="security")
