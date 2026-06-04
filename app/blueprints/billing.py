"""Subscription & Billing (FR-2.x)."""
from datetime import date, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from sqlalchemy import select

from app.extensions import db_session
from app.models.subscription import Plan, Subscription, Invoice
from app.services.audit import log_event
from app.services import limits, providers
from app.services.notifications import notify
from app.utils.security import staff_required, tenant_admin_required, current_tenant_id
from app.utils.helpers import gen_ref

billing_bp = Blueprint("billing", __name__)


def _sub(tid):
    return db_session.execute(
        select(Subscription).where(Subscription.tenant_id == tid)
    ).scalar_one_or_none()


@billing_bp.route("/")
@login_required
@staff_required
def index():
    tid = current_tenant_id()
    sub = _sub(tid)
    plans = db_session.execute(
        select(Plan).where(Plan.is_active == True).order_by(Plan.sort_order)  # noqa: E712
    ).scalars().all()
    invoices = db_session.execute(
        select(Invoice).where(Invoice.tenant_id == tid).order_by(Invoice.issued_at.desc())
    ).scalars().all()
    lim = limits.plan_limits(tid)
    usage = {
        "customers": (limits.customer_count(tid), lim["max_customers"]),
        "users": (limits.staff_count(tid), lim["max_users"]),
        "credit": (sub.credit_checks_used if sub else 0, lim["credit_check_quota"]),
    }
    return render_template("billing/index.html", sub=sub, plans=plans,
                           invoices=invoices, usage=usage)


@billing_bp.route("/checkout/<code>", methods=["GET", "POST"])
@login_required
@tenant_admin_required
def checkout(code):
    tid = current_tenant_id()
    plan = db_session.execute(select(Plan).where(Plan.code == code)).scalar_one_or_none()
    if not plan:
        flash("Plan not found.", "danger")
        return redirect(url_for("billing.index"))

    if request.method == "POST":
        cycle = request.form.get("billing_cycle", "monthly")
        amount = float(plan.price_annual if cycle == "annual" else plan.price_monthly)
        # Mock payment (FR-2.2)
        result = providers.charge_payment(amount, description=f"{plan.name} ({cycle})")
        if result.get("status") != "succeeded":
            flash("Payment failed. Please try again.", "danger")
            return redirect(url_for("billing.checkout", code=code))

        sub = _sub(tid)
        if not sub:
            sub = Subscription(tenant_id=tid)
            db_session.add(sub)
        sub.plan_id = plan.id
        sub.status = "active"
        sub.billing_cycle = cycle
        sub.cancel_at_period_end = False
        days = 365 if cycle == "annual" else 30
        sub.current_period_end = date.today() + timedelta(days=days)
        db_session.flush()

        if amount > 0:
            inv = Invoice(tenant_id=tid, subscription_id=sub.id, number=gen_ref("INV"),
                          amount=amount, status="paid",
                          period_label=f"{plan.name} · {cycle} · until {sub.current_period_end:%d %b %Y}")
            db_session.add(inv)
        db_session.commit()
        log_event("subscription.activate", "Subscription", sub.id,
                  detail=f"{plan.name}/{cycle}", tenant_id=tid)
        notify(current_user.id, "Subscription active",
               f"You're now on the {plan.name} plan ({cycle}).",
               link=url_for("billing.index"), tenant_id=tid)
        flash(f"You're now on the {plan.name} plan. ", "success")
        return redirect(url_for("billing.index"))

    return render_template("billing/checkout.html", plan=plan)


@billing_bp.route("/cancel", methods=["POST"])
@login_required
@tenant_admin_required
def cancel():
    tid = current_tenant_id()
    sub = _sub(tid)
    if sub and sub.status == "active":
        sub.cancel_at_period_end = True
        db_session.commit()
        log_event("subscription.cancel", "Subscription", sub.id, tenant_id=tid)
        flash("Subscription will not renew at period end.", "info")
    return redirect(url_for("billing.index"))


@billing_bp.route("/resume", methods=["POST"])
@login_required
@tenant_admin_required
def resume():
    tid = current_tenant_id()
    sub = _sub(tid)
    if sub and sub.cancel_at_period_end:
        sub.cancel_at_period_end = False
        db_session.commit()
        flash("Auto-renew re-enabled.", "success")
    return redirect(url_for("billing.index"))


@billing_bp.route("/invoice/<int:iid>")
@login_required
@staff_required
def invoice(iid):
    inv = db_session.get(Invoice, iid)
    if not inv or inv.tenant_id != current_tenant_id():
        flash("Invoice not found.", "danger")
        return redirect(url_for("billing.index"))
    return render_template("billing/invoice.html", inv=inv)
