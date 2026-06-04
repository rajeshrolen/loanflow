"""Credit / CIBIL checks (FR-4.x)."""
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user

from app.extensions import db_session
from app.models.crm import Customer
from app.models.credit import Consent, CreditReport
from app.services.audit import log_event
from app.services import providers, limits
from app.utils.security import staff_required, get_scoped_or_404, current_tenant_id
from app.utils.helpers import score_band, mask_pan

credit_bp = Blueprint("credit", __name__)


@credit_bp.route("/customer/<int:cid>/new", methods=["GET", "POST"])
@credit_bp.route("/new/<int:cid>", methods=["GET", "POST"])
@login_required
@staff_required
def new(cid):
    c = get_scoped_or_404(Customer, cid)
    tid = current_tenant_id()
    left = limits.credit_quota_left(tid)
    if request.method == "POST":
        if not request.form.get("consent"):
            flash("Borrower consent is required before a credit pull.", "danger")
            return redirect(url_for("credit.new", cid=cid))
        if left <= 0:
            flash("Credit-check quota exhausted for your plan. Please upgrade.", "warning")
            return redirect(url_for("billing.index"))
        pan = (request.form.get("pan") or c.pan or "").strip().upper()
        if not pan:
            flash("PAN is required for a credit check.", "danger")
            return redirect(url_for("credit.new", cid=cid))

        # Record consent (FR-4.2, 5.6)
        consent = Consent(tenant_id=tid, customer_id=c.id, purpose="credit_check",
                          granted_by=current_user.name, ip=request.remote_addr,
                          detail=request.form.get("purpose", "Loan eligibility"))
        db_session.add(consent)
        db_session.flush()

        # Pull report (mock) and store
        data = providers.pull_credit_report(pan, c.dob, c.name)
        report = CreditReport(
            tenant_id=tid, customer_id=c.id, consent_id=consent.id,
            bureau=data.get("bureau", "CIBIL"), score=data.get("score"),
            score_band=score_band(data.get("score")), highlights=data.get("highlights"),
            raw=data, pulled_by=current_user.id)
        db_session.add(report)
        limits.consume_credit_check(tid)
        if not c.pan and pan:
            c.pan = pan
        db_session.commit()
        log_event("credit.pull", "Customer", c.id, detail=f"score={report.score}")
        flash("Credit report retrieved.", "success")
        return redirect(url_for("credit.report", rid=report.id))

    return render_template("credit/new.html", c=c, left=left, masked=mask_pan(c.pan))


@credit_bp.route("/report/<int:rid>")
@login_required
@staff_required
def report(rid):
    r = get_scoped_or_404(CreditReport, rid)
    c = db_session.get(Customer, r.customer_id)
    # eligibility hints (FR-4.4)
    hints = _eligibility_hints(r, c)
    return render_template("credit/report.html", r=r, c=c, hints=hints)


def _eligibility_hints(report, customer):
    hints = []
    s = report.score or 0
    if s >= 750:
        hints.append(("good", "Strong score — likely eligible for best rates."))
    elif s >= 650:
        hints.append(("warn", "Fair score — eligible with most lenders, rates may be higher."))
    else:
        hints.append(("bad", "Low score — limited options; consider a co-applicant."))
    h = report.highlights or {}
    if h.get("overdue_accounts", 0) > 0:
        hints.append(("bad", f"{h['overdue_accounts']} overdue account(s) may hurt approval."))
    if h.get("credit_utilization_pct", 0) > 50:
        hints.append(("warn", f"High credit utilization ({h['credit_utilization_pct']}%)."))
    if customer and customer.monthly_income:
        hints.append(("good", f"Indicative max EMI (~50% of income): ₹{int(float(customer.monthly_income)*0.5):,}"))
    return hints
