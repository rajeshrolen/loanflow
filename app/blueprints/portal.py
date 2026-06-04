"""Customer (borrower) self-service portal (FR-8.x)."""
from flask import Blueprint, render_template, redirect, url_for, abort
from flask_login import login_required, current_user
from sqlalchemy import select

from app.extensions import db_session
from app.models.loan import LoanApplication, StageInstance
from app.models.document import DocumentRequest
from app.models.crm import Customer

portal_bp = Blueprint("portal", __name__)


def _require_customer():
    if not current_user.is_customer or not current_user.customer_id:
        abort(403)
    return current_user.customer_id


@portal_bp.route("/")
@portal_bp.route("/home")
@login_required
def home():
    if current_user.is_staff or current_user.is_super_admin:
        return redirect(url_for("main.dashboard"))
    cid = _require_customer()
    loans = db_session.execute(
        select(LoanApplication).where(LoanApplication.customer_id == cid)
        .order_by(LoanApplication.created_at.desc())
    ).scalars().all()
    active = [l for l in loans if l.status == "active"]
    history = [l for l in loans if l.status != "active"]
    # pending doc requests across loans
    pending = db_session.execute(
        select(DocumentRequest).where(
            DocumentRequest.customer_id == cid,
            DocumentRequest.status.in_(["requested", "rejected"]))
    ).scalars().all()
    return render_template("portal/home.html", active=active, history=history, pending=pending)


@portal_bp.route("/loan/<int:lid>")
@login_required
def loan(lid):
    cid = _require_customer()
    loan = db_session.get(LoanApplication, lid)
    if not loan or loan.customer_id != cid:
        abort(404)
    # Only stages marked visible to the customer (FR-8.4, 8.9)
    visible_stages = [s for s in sorted(loan.stages, key=lambda x: x.seq) if s.visibility != "no"]
    cur = next((s for s in loan.stages if s.seq == loan.current_stage_seq), None)
    cur_visible = cur if (cur and cur.visibility != "no") else None
    doc_reqs = db_session.execute(
        select(DocumentRequest).where(DocumentRequest.loan_id == loan.id)
    ).scalars().all()
    # Shared details only if the relevant stage is visible
    show_sanction = any(s.key == "sanction" and s.visibility != "no" for s in loan.stages)
    show_disbursal = any(s.key == "disbursement" and s.visibility != "no" for s in loan.stages)
    selected_offer = next((o for o in _offers(loan.id) if o.selected), None)
    return render_template("portal/loan.html", loan=loan, visible_stages=visible_stages,
                           cur=cur_visible, doc_reqs=doc_reqs, show_sanction=show_sanction,
                           show_disbursal=show_disbursal, selected_offer=selected_offer)


def _offers(loan_id):
    from app.models.lender import Offer
    return db_session.execute(select(Offer).where(Offer.loan_id == loan_id)).scalars().all()
