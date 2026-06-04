"""Customer Relationship Management (FR-3.x)."""
import csv
import io
import secrets
from datetime import datetime, date
from flask import Blueprint, render_template, request, redirect, url_for, flash, Response
from flask_login import login_required, current_user
from sqlalchemy import select, or_, func

from app.extensions import db_session
from app.models.crm import Customer, Activity, Task, PIPELINE_STAGES
from app.models.tenant import User, ROLE_CUSTOMER
from app.models.loan import LoanApplication
from app.services.audit import log_event
from app.services import customfields as cf
from app.services import limits
from app.services.notifications import notify
from app.services import providers
from app.utils.security import staff_required, tenant_scoped, get_scoped_or_404, current_tenant_id
from app.utils.filters import get_date_filter, apply_date, csv_response

crm_bp = Blueprint("crm", __name__)

EMPLOYMENT_TYPES = ["Salaried", "Self-Employed", "Business", "Other"]


def _staff_users():
    return db_session.execute(
        select(User).where(User.tenant_id == current_tenant_id(),
                           User.role != ROLE_CUSTOMER,
                           User.is_active_flag == True)  # noqa: E712
        .order_by(User.name)
    ).scalars().all()


def _log_activity(customer, type_, summary, body=None):
    db_session.add(Activity(
        tenant_id=customer.tenant_id, customer_id=customer.id,
        user_id=current_user.id, actor_name=current_user.name,
        type=type_, summary=summary, body=body))


@crm_bp.route("/")
@login_required
@staff_required
def index():
    q = request.args.get("q", "").strip()
    stage = request.args.get("stage", "").strip()
    show_archived = request.args.get("archived") == "1"
    sort = request.args.get("sort", "recent")
    page = max(1, int(request.args.get("page", 1)))
    per = 20

    source = request.args.get("source", "").strip()
    df = get_date_filter()

    stmt = tenant_scoped(Customer)
    if not show_archived:
        stmt = stmt.where(Customer.archived == False)  # noqa: E712
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Customer.name.like(like), Customer.mobile.like(like),
                              Customer.email.like(like), Customer.pan.like(like)))
    if stage:
        stmt = stmt.where(Customer.pipeline_stage == stage)
    if source:
        stmt = stmt.where(Customer.lead_source == source)
    stmt = apply_date(stmt, Customer.created_at, df)
    if sort == "name":
        stmt = stmt.order_by(Customer.name)
    else:
        stmt = stmt.order_by(Customer.created_at.desc())

    total = db_session.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar() or 0
    rows = db_session.execute(stmt.limit(per).offset((page - 1) * per)).scalars().all()

    # distinct lead sources for the filter dropdown
    sources = [r[0] for r in db_session.execute(
        tenant_scoped(Customer).with_only_columns(Customer.lead_source).distinct()
    ).all() if r[0]]

    lim = limits.plan_limits(current_tenant_id())
    used = limits.customer_count(current_tenant_id())
    return render_template("crm/index.html", customers=rows, q=q, stage=stage,
                           stages=PIPELINE_STAGES, show_archived=show_archived,
                           sort=sort, page=page, per=per, total=total,
                           limit=lim["max_customers"], used=used,
                           df=df, source=source, sources=sources)


@crm_bp.route("/export.csv")
@login_required
@staff_required
def export_csv():
    q = request.args.get("q", "").strip()
    stage = request.args.get("stage", "").strip()
    source = request.args.get("source", "").strip()
    show_archived = request.args.get("archived") == "1"
    df = get_date_filter()
    stmt = tenant_scoped(Customer)
    if not show_archived:
        stmt = stmt.where(Customer.archived == False)  # noqa: E712
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Customer.name.like(like), Customer.mobile.like(like),
                              Customer.email.like(like), Customer.pan.like(like)))
    if stage:
        stmt = stmt.where(Customer.pipeline_stage == stage)
    if source:
        stmt = stmt.where(Customer.lead_source == source)
    stmt = apply_date(stmt, Customer.created_at, df)
    rows = db_session.execute(stmt.order_by(Customer.created_at.desc())).scalars().all()
    header = ["Name", "Mobile", "Email", "PAN", "Employment", "Monthly Income",
              "Lead Source", "Pipeline Stage", "Created"]
    out = [[c.name, c.mobile or "", c.email or "", c.pan or "", c.employment_type or "",
            float(c.monthly_income or 0), c.lead_source or "", c.pipeline_stage,
            c.created_at.strftime("%Y-%m-%d") if c.created_at else ""] for c in rows]
    return csv_response("loanflow_customers.csv", header, out)


@crm_bp.route("/new", methods=["GET", "POST"])
@login_required
@staff_required
def new():
    tid = current_tenant_id()
    if request.method == "POST":
        if not limits.can_add_customer(tid):
            flash("Customer limit reached for your plan. Please upgrade.", "warning")
            return redirect(url_for("billing.index"))
        f = request.form
        mobile = f.get("mobile", "").strip()
        pan = f.get("pan", "").strip().upper()
        # Dedupe by mobile/PAN within tenant (FR-3.8)
        dup = None
        if mobile or pan:
            dup = db_session.execute(
                tenant_scoped(Customer).where(or_(
                    Customer.mobile == mobile if mobile else False,
                    Customer.pan == pan if pan else False))
            ).scalars().first()
        if dup and not f.get("force"):
            flash(f"A customer with this mobile/PAN already exists: {dup.name}.", "warning")
            return redirect(url_for("crm.view", cid=dup.id))

        c = Customer(
            tenant_id=tid, name=f.get("name", "").strip(),
            mobile=mobile or None, email=f.get("email", "").strip() or None,
            pan=pan or None, address=f.get("address", "").strip() or None,
            employment_type=f.get("employment_type") or None,
            employer=f.get("employer", "").strip() or None,
            lead_source=f.get("lead_source", "").strip() or None,
            tags=f.get("tags", "").strip() or None,
            pipeline_stage=f.get("pipeline_stage") or "New",
            owner_id=int(f["owner_id"]) if f.get("owner_id") else current_user.id,
        )
        if f.get("dob"):
            try:
                c.dob = datetime.strptime(f["dob"], "%Y-%m-%d").date()
            except ValueError:
                pass
        if f.get("monthly_income"):
            try:
                c.monthly_income = float(f["monthly_income"])
            except ValueError:
                pass
        db_session.add(c)
        db_session.flush()
        cf.save_values(tid, "customer", c.id, f)
        _log_activity(c, "system", "Customer created")
        db_session.commit()
        log_event("customer.create", "Customer", c.id, detail=c.name)
        flash("Customer created.", "success")
        return redirect(url_for("crm.view", cid=c.id))

    return render_template("crm/form.html", customer=None, staff=_staff_users(),
                           stages=PIPELINE_STAGES, employment_types=EMPLOYMENT_TYPES,
                           cfdefs=cf.defs_for(tid, "customer"), cfvals={})


@crm_bp.route("/<int:cid>")
@login_required
@staff_required
def view(cid):
    c = get_scoped_or_404(Customer, cid)
    loans = db_session.execute(
        select(LoanApplication).where(LoanApplication.customer_id == c.id)
        .order_by(LoanApplication.created_at.desc())
    ).scalars().all()
    tasks = db_session.execute(
        select(Task).where(Task.customer_id == c.id).order_by(Task.done, Task.due_date)
    ).scalars().all()
    from app.models.credit import CreditReport
    reports = db_session.execute(
        select(CreditReport).where(CreditReport.customer_id == c.id)
        .order_by(CreditReport.created_at.desc())
    ).scalars().all()
    tid = current_tenant_id()
    return render_template("crm/view.html", c=c, loans=loans, tasks=tasks,
                           reports=reports, staff=_staff_users(), stages=PIPELINE_STAGES,
                           cfdefs=cf.defs_for(tid, "customer"),
                           cfvals=cf.values_for(tid, "customer", c.id))


@crm_bp.route("/<int:cid>/edit", methods=["GET", "POST"])
@login_required
@staff_required
def edit(cid):
    c = get_scoped_or_404(Customer, cid)
    tid = current_tenant_id()
    if request.method == "POST":
        f = request.form
        c.name = f.get("name", "").strip()
        c.mobile = f.get("mobile", "").strip() or None
        c.email = f.get("email", "").strip() or None
        c.pan = (f.get("pan", "").strip().upper()) or None
        c.address = f.get("address", "").strip() or None
        c.employment_type = f.get("employment_type") or None
        c.employer = f.get("employer", "").strip() or None
        c.lead_source = f.get("lead_source", "").strip() or None
        c.tags = f.get("tags", "").strip() or None
        c.pipeline_stage = f.get("pipeline_stage") or c.pipeline_stage
        c.owner_id = int(f["owner_id"]) if f.get("owner_id") else c.owner_id
        c.dob = datetime.strptime(f["dob"], "%Y-%m-%d").date() if f.get("dob") else None
        c.monthly_income = float(f["monthly_income"]) if f.get("monthly_income") else None
        cf.save_values(tid, "customer", c.id, f)
        _log_activity(c, "system", "Customer details updated")
        db_session.commit()
        log_event("customer.update", "Customer", c.id)
        flash("Customer updated.", "success")
        return redirect(url_for("crm.view", cid=c.id))
    return render_template("crm/form.html", customer=c, staff=_staff_users(),
                           stages=PIPELINE_STAGES, employment_types=EMPLOYMENT_TYPES,
                           cfdefs=cf.defs_for(tid, "customer"),
                           cfvals=cf.values_for(tid, "customer", c.id))


@crm_bp.route("/<int:cid>/stage", methods=["POST"])
@login_required
@staff_required
def set_stage(cid):
    c = get_scoped_or_404(Customer, cid)
    new_stage = request.form.get("pipeline_stage")
    if new_stage in PIPELINE_STAGES:
        old = c.pipeline_stage
        c.pipeline_stage = new_stage
        _log_activity(c, "status", f"Pipeline stage: {old} -> {new_stage}")
        db_session.commit()
        flash("Stage updated.", "success")
    return redirect(url_for("crm.view", cid=cid))


@crm_bp.route("/<int:cid>/assign", methods=["POST"])
@login_required
@staff_required
def assign(cid):
    c = get_scoped_or_404(Customer, cid)
    owner_id = request.form.get("owner_id")
    if owner_id:
        c.owner_id = int(owner_id)
        owner = db_session.get(User, c.owner_id)
        _log_activity(c, "system", f"Reassigned to {owner.name if owner else owner_id}")
        db_session.commit()
        flash("Owner updated.", "success")
    return redirect(url_for("crm.view", cid=cid))


@crm_bp.route("/<int:cid>/activity", methods=["POST"])
@login_required
@staff_required
def add_activity(cid):
    c = get_scoped_or_404(Customer, cid)
    type_ = request.form.get("type", "note")
    summary = request.form.get("summary", "").strip()
    body = request.form.get("body", "").strip()
    if summary:
        _log_activity(c, type_, summary, body or None)
        db_session.commit()
        flash("Activity logged.", "success")
    return redirect(url_for("crm.view", cid=cid))


@crm_bp.route("/<int:cid>/task", methods=["POST"])
@login_required
@staff_required
def add_task(cid):
    c = get_scoped_or_404(Customer, cid)
    title = request.form.get("title", "").strip()
    if title:
        t = Task(tenant_id=c.tenant_id, customer_id=c.id, title=title,
                 notes=request.form.get("notes", "").strip() or None,
                 assigned_to=int(request.form["assigned_to"]) if request.form.get("assigned_to") else current_user.id)
        if request.form.get("due_date"):
            try:
                t.due_date = datetime.strptime(request.form["due_date"], "%Y-%m-%d").date()
            except ValueError:
                pass
        db_session.add(t)
        db_session.commit()
        flash("Follow-up task added.", "success")
    return redirect(url_for("crm.view", cid=cid))


@crm_bp.route("/task/<int:tid_>/done")
@login_required
@staff_required
def complete_task(tid_):
    t = get_scoped_or_404(Task, tid_)
    t.done = not t.done
    db_session.commit()
    return redirect(url_for("crm.view", cid=t.customer_id))


@crm_bp.route("/<int:cid>/archive")
@login_required
@staff_required
def archive(cid):
    c = get_scoped_or_404(Customer, cid)
    c.archived = not c.archived
    db_session.commit()
    log_event("customer.archive" if c.archived else "customer.unarchive", "Customer", c.id)
    flash("Customer archived." if c.archived else "Customer restored.", "info")
    return redirect(url_for("crm.view", cid=cid))


@crm_bp.route("/<int:cid>/portal", methods=["POST"])
@login_required
@staff_required
def provision_portal(cid):
    """Provision borrower portal access for a customer (FR-8.1)."""
    c = get_scoped_or_404(Customer, cid)
    if not c.email:
        flash("Add an email to the customer before enabling portal access.", "warning")
        return redirect(url_for("crm.view", cid=cid))
    existing = db_session.execute(
        select(User).where(User.customer_id == c.id, User.role == ROLE_CUSTOMER)
    ).scalars().first()
    temp = secrets.token_urlsafe(8)
    if existing:
        existing.set_password(temp)
        existing.is_active_flag = True
        user = existing
        action = "reset"
    else:
        # email must be unique within tenant; reuse customer email
        user = User(tenant_id=c.tenant_id, customer_id=c.id, name=c.name,
                    email=c.email, mobile=c.mobile, role=ROLE_CUSTOMER,
                    is_active_flag=True, email_verified=True, mobile_verified=True)
        user.set_password(temp)
        db_session.add(user)
        action = "create"
    c.portal_enabled = True
    db_session.commit()
    log_event(f"portal.{action}", "Customer", c.id, detail=c.email)
    # send invite (console/email)
    providers.send_email(
        c.email, "Your LoanFlow portal access",
        f"Hello {c.name},\n\nYour borrower portal is ready.\n"
        f"Login: {c.email}\nTemporary password: {temp}\n\n"
        f"Sign in and track your loan status anytime.")
    flash(f"Portal access {'reset' if action=='reset' else 'created'}. "
          f"Temp password (also emailed): {temp}", "success")
    return redirect(url_for("crm.view", cid=cid))


@crm_bp.route("/import", methods=["GET", "POST"])
@login_required
@staff_required
def import_csv():
    tid = current_tenant_id()
    if request.method == "POST":
        file = request.files.get("file")
        if not file:
            flash("Please choose a CSV file.", "danger")
            return redirect(url_for("crm.import_csv"))
        stream = io.StringIO(file.stream.read().decode("utf-8-sig"))
        reader = csv.DictReader(stream)
        created, skipped = 0, 0
        for row in reader:
            name = (row.get("name") or row.get("Name") or "").strip()
            if not name:
                continue
            if not limits.can_add_customer(tid):
                flash("Customer limit reached during import.", "warning")
                break
            mobile = (row.get("mobile") or row.get("Mobile") or "").strip()
            pan = (row.get("pan") or row.get("PAN") or "").strip().upper()
            dup = None
            if mobile or pan:
                dup = db_session.execute(
                    tenant_scoped(Customer).where(or_(
                        Customer.mobile == mobile if mobile else False,
                        Customer.pan == pan if pan else False))
                ).scalars().first()
            if dup:
                skipped += 1
                continue
            c = Customer(tenant_id=tid, name=name, mobile=mobile or None,
                         email=(row.get("email") or row.get("Email") or "").strip() or None,
                         pan=pan or None, owner_id=current_user.id,
                         lead_source=(row.get("lead_source") or "Import").strip() or "Import",
                         pipeline_stage="New")
            db_session.add(c)
            created += 1
        db_session.commit()
        log_event("customer.import", detail=f"created={created} skipped={skipped}")
        flash(f"Import complete: {created} created, {skipped} duplicates skipped.", "success")
        return redirect(url_for("crm.index"))
    return render_template("crm/import.html")


@crm_bp.route("/sample.csv")
@login_required
@staff_required
def sample_csv():
    out = "name,mobile,email,pan,lead_source\nRavi Kumar,9876543210,ravi@example.com,ABCDE1234F,Referral\n"
    return Response(out, mimetype="text/csv",
                    headers={"Content-Disposition": "attachment;filename=loanflow_customers_sample.csv"})
