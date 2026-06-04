"""Loan lifecycle management (FR-5.x)."""
from datetime import datetime, date
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from sqlalchemy import select, func

from app.extensions import db_session
from app.models.loan import LoanApplication, StageInstance, LoanNote, LOAN_TYPES
from app.models.crm import Customer
from app.models.tenant import User, ROLE_CUSTOMER
from app.models.document import DocumentRequest, Document
from app.models.lender import Offer
from app.services.audit import log_event
from app.services import loanflow as lf
from app.services.notifications import notify
from app.utils.security import staff_required, tenant_scoped, get_scoped_or_404, current_tenant_id
from app.utils.helpers import gen_ref
from app.utils.filters import get_date_filter, apply_date, csv_response

loans_bp = Blueprint("loans", __name__)

VISIBILITY_OPTIONS = [("yes", "Visible"), ("partial", "Partial"), ("summary", "Summary"),
                      ("status", "Status only"), ("action", "Action needed"), ("no", "Internal only")]


def _staff():
    return db_session.execute(
        select(User).where(User.tenant_id == current_tenant_id(),
                           User.role != ROLE_CUSTOMER, User.is_active_flag == True)  # noqa: E712
    ).scalars().all()


def _loans_query():
    """Build the filtered loans SELECT + the context echoed back to the template."""
    status = request.args.get("status", "active")
    ltype = request.args.get("type", "")
    owner = request.args.get("owner", "")
    q = request.args.get("q", "").strip()
    df = get_date_filter()

    stmt = tenant_scoped(LoanApplication)
    if status in ("active", "closed", "rejected"):
        stmt = stmt.where(LoanApplication.status == status)
    if ltype:
        stmt = stmt.where(LoanApplication.loan_type == ltype)
    if owner:
        stmt = stmt.where(LoanApplication.owner_id == int(owner))
    if q:
        stmt = stmt.where(LoanApplication.ref_no.like(f"%{q}%"))
    stmt = apply_date(stmt, LoanApplication.created_at, df)
    ctx = {"status": status, "ltype": ltype, "owner": owner, "q": q, "df": df}
    return stmt, ctx


@loans_bp.route("/")
@login_required
@staff_required
def index():
    stmt, ctx = _loans_query()
    loans = db_session.execute(stmt.order_by(LoanApplication.created_at.desc())).scalars().all()
    cust = {c.id: c for c in db_session.execute(tenant_scoped(Customer)).scalars().all()}

    # summary stats over the filtered set
    summary = {
        "count": len(loans),
        "amount": sum(float(l.amount or 0) for l in loans),
        "sanctioned": sum(float(l.sanctioned_amount or 0) for l in loans),
        "commission": sum(float(l.commission_amount or 0) for l in loans),
        "disbursed": sum(1 for l in loans if l.disbursed_at),
    }
    return render_template("loans/index.html", loans=loans, cust=cust,
                           loan_types=LOAN_TYPES, staff=_staff(), summary=summary, **ctx)


@loans_bp.route("/export.csv")
@login_required
@staff_required
def export_csv():
    stmt, _ = _loans_query()
    loans = db_session.execute(stmt.order_by(LoanApplication.created_at.desc())).scalars().all()
    cust = {c.id: c for c in db_session.execute(tenant_scoped(Customer)).scalars().all()}
    header = ["Ref", "Customer", "Type", "Amount", "Tenure (mo)", "Stage", "Status",
              "Sanctioned", "Disbursed On", "Commission", "Created"]
    rows = []
    for l in loans:
        rows.append([
            l.ref_no, cust[l.customer_id].name if l.customer_id in cust else "",
            l.loan_type, float(l.amount or 0), l.tenure_months or "",
            l.current_stage_seq, l.status, float(l.sanctioned_amount or 0),
            l.disbursed_at.isoformat() if l.disbursed_at else "",
            float(l.commission_amount or 0),
            l.created_at.strftime("%Y-%m-%d") if l.created_at else "",
        ])
    return csv_response("loanflow_loans.csv", header, rows)


@loans_bp.route("/new", methods=["GET", "POST"])
@login_required
@staff_required
def new():
    tid = current_tenant_id()
    customers = db_session.execute(
        tenant_scoped(Customer).where(Customer.archived == False).order_by(Customer.name)  # noqa: E712
    ).scalars().all()
    pre_cid = request.args.get("customer_id", type=int)
    if request.method == "POST":
        f = request.form
        cid = int(f["customer_id"])
        cust = get_scoped_or_404(Customer, cid)
        loan = LoanApplication(
            tenant_id=tid, customer_id=cust.id, ref_no=gen_ref("LN"),
            loan_type=f.get("loan_type", "Personal"),
            amount=float(f["amount"]) if f.get("amount") else None,
            tenure_months=int(f["tenure_months"]) if f.get("tenure_months") else None,
            purpose=f.get("purpose", "").strip() or None,
            co_applicant=f.get("co_applicant", "").strip() or None,
            owner_id=int(f["owner_id"]) if f.get("owner_id") else current_user.id,
        )
        db_session.add(loan)
        db_session.flush()
        lf.instantiate_stages(loan)
        db_session.commit()
        log_event("loan.create", "LoanApplication", loan.id, detail=loan.ref_no)
        flash("Loan application created.", "success")
        return redirect(url_for("loans.view", lid=loan.id))
    return render_template("loans/form.html", customers=customers, loan_types=LOAN_TYPES,
                           staff=_staff(), pre_cid=pre_cid)


@loans_bp.route("/<int:lid>")
@login_required
@staff_required
def view(lid):
    loan = get_scoped_or_404(LoanApplication, lid)
    cust = db_session.get(Customer, loan.customer_id)
    notes = db_session.execute(
        select(LoanNote).where(LoanNote.loan_id == loan.id).order_by(LoanNote.created_at.desc())
    ).scalars().all()
    doc_reqs = db_session.execute(
        select(DocumentRequest).where(DocumentRequest.loan_id == loan.id)
    ).scalars().all()
    offers = db_session.execute(
        select(Offer).where(Offer.loan_id == loan.id).order_by(Offer.interest_rate)
    ).scalars().all()
    stages = sorted(loan.stages, key=lambda s: s.seq)
    sla = {s.id: lf.sla_state(s) for s in stages}
    return render_template("loans/view.html", loan=loan, cust=cust, stages=stages,
                           notes=notes, doc_reqs=doc_reqs, offers=offers, sla=sla,
                           visibility_options=VISIBILITY_OPTIONS, staff=_staff())


@loans_bp.route("/<int:lid>/stage/<int:seq>/save", methods=["POST"])
@login_required
@staff_required
def save_stage(lid, seq):
    loan = get_scoped_or_404(LoanApplication, lid)
    stage = next((s for s in loan.stages if s.seq == seq), None)
    if not stage:
        flash("Stage not found.", "danger")
        return redirect(url_for("loans.view", lid=lid))
    # capture stage-specific fields (free-form key/value from form)
    data = dict(stage.data or {})
    for k, v in request.form.items():
        if k.startswith("f_"):
            data[k[2:]] = v.strip()
    stage.data = data
    if request.form.get("visibility"):
        stage.visibility = request.form["visibility"]
    if request.form.get("owner_id"):
        stage.owner_id = int(request.form["owner_id"])
    db_session.add(LoanNote(tenant_id=loan.tenant_id, loan_id=loan.id, stage_seq=seq,
                            user_id=current_user.id, actor_name=current_user.name,
                            internal_only=True, body=f"Updated stage '{stage.name}'."))
    db_session.commit()
    log_event("loan.stage_save", "LoanApplication", loan.id, detail=stage.name)
    flash(f"Stage '{stage.name}' saved.", "success")
    return redirect(url_for("loans.view", lid=lid))


@loans_bp.route("/<int:lid>/advance", methods=["POST"])
@login_required
@staff_required
def advance(lid):
    loan = get_scoped_or_404(LoanApplication, lid)
    to_seq = request.form.get("to_seq", type=int)
    nxt = lf.advance_stage(loan, to_seq=to_seq)
    db_session.add(LoanNote(tenant_id=loan.tenant_id, loan_id=loan.id,
                            stage_seq=loan.current_stage_seq, user_id=current_user.id,
                            actor_name=current_user.name, internal_only=False,
                            body=f"Advanced to '{nxt.name}'." if nxt else "Loan closed."))
    db_session.commit()
    log_event("loan.advance", "LoanApplication", loan.id,
              detail=nxt.name if nxt else "closed")
    # notify customer if a portal account exists and stage is visible
    _notify_customer_stage(loan)
    flash("Stage advanced." if nxt else "Loan marked closed.", "success")
    return redirect(url_for("loans.view", lid=lid))


@loans_bp.route("/<int:lid>/note", methods=["POST"])
@login_required
@staff_required
def add_note(lid):
    loan = get_scoped_or_404(LoanApplication, lid)
    body = request.form.get("body", "").strip()
    if body:
        db_session.add(LoanNote(
            tenant_id=loan.tenant_id, loan_id=loan.id, stage_seq=loan.current_stage_seq,
            user_id=current_user.id, actor_name=current_user.name,
            internal_only=(request.form.get("internal_only") == "1"), body=body))
        db_session.commit()
        flash("Note added.", "success")
    return redirect(url_for("loans.view", lid=lid))


@loans_bp.route("/<int:lid>/outcome", methods=["POST"])
@login_required
@staff_required
def outcome(lid):
    """Record sanction / disbursement / payout / closure (FR-5, stages 7-10)."""
    loan = get_scoped_or_404(LoanApplication, lid)
    f = request.form
    kind = f.get("kind")
    if kind == "sanction":
        loan.sanctioned_amount = float(f["sanctioned_amount"]) if f.get("sanctioned_amount") else None
        loan.sanctioned_rate = float(f["sanctioned_rate"]) if f.get("sanctioned_rate") else None
        loan.sanctioned_tenure = int(f["sanctioned_tenure"]) if f.get("sanctioned_tenure") else None
        log_event("loan.sanction", "LoanApplication", loan.id)
        flash("Sanction recorded.", "success")
    elif kind == "disbursement":
        if f.get("disbursed_at"):
            loan.disbursed_at = datetime.strptime(f["disbursed_at"], "%Y-%m-%d").date()
        log_event("loan.disburse", "LoanApplication", loan.id)
        flash("Disbursement recorded.", "success")
    elif kind == "payout":
        loan.commission_amount = float(f["commission_amount"]) if f.get("commission_amount") else None
        log_event("loan.payout", "LoanApplication", loan.id)
        flash("Commission recorded.", "success")
    elif kind == "close":
        loan.status = f.get("status", "closed")
        loan.outcome_reason = f.get("outcome_reason", "").strip() or None
        log_event("loan.close", "LoanApplication", loan.id, detail=loan.status)
        flash("Loan outcome recorded.", "success")
    db_session.commit()
    _notify_customer_stage(loan)
    return redirect(url_for("loans.view", lid=lid))


def _notify_customer_stage(loan):
    """Notify a linked customer portal user when their loan's visible status changes."""
    cust = db_session.get(Customer, loan.customer_id)
    if not cust:
        return
    user = db_session.execute(
        select(User).where(User.customer_id == cust.id, User.role == ROLE_CUSTOMER)
    ).scalars().first()
    if not user:
        return
    cur = lf.current_stage(loan)
    if cur and cur.visibility != "no":
        notify(user.id, "Loan update",
               f"Your {loan.loan_type} loan is now at: {cur.name}.",
               link=url_for("portal.loan", lid=loan.id), tenant_id=loan.tenant_id,
               channels=("in_app",))
