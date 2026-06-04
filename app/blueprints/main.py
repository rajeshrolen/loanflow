"""Landing + role-aware dashboards (§4.1)."""
from datetime import date
from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required, current_user
from sqlalchemy import select, func

from app.extensions import db_session
from app.models.crm import Customer, Task
from app.models.loan import LoanApplication, DEFAULT_STAGES
from app.models.subscription import Subscription, Plan
from app.models.tenant import Tenant
from app.models.document import DocumentRequest

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return render_template("landing.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    if current_user.is_super_admin:
        return _super_admin_dashboard()
    if current_user.is_customer:
        return redirect(url_for("portal.home"))
    return _tenant_dashboard()


def _tenant_dashboard():
    tid = current_user.tenant_id

    def count(model, *conds):
        stmt = select(func.count(model.id)).where(model.tenant_id == tid, *conds)
        return db_session.execute(stmt).scalar() or 0

    total_leads = count(Customer, Customer.archived == False)  # noqa: E712
    active_loans = count(LoanApplication, LoanApplication.status == "active")
    sanctioned = count(LoanApplication, LoanApplication.sanctioned_amount.isnot(None))
    disbursed = count(LoanApplication, LoanApplication.disbursed_at.isnot(None))

    disbursed_value = db_session.execute(
        select(func.coalesce(func.sum(LoanApplication.sanctioned_amount), 0))
        .where(LoanApplication.tenant_id == tid, LoanApplication.disbursed_at.isnot(None))
    ).scalar() or 0
    expected_commission = db_session.execute(
        select(func.coalesce(func.sum(LoanApplication.commission_amount), 0))
        .where(LoanApplication.tenant_id == tid)
    ).scalar() or 0

    funnel_rows = db_session.execute(
        select(LoanApplication.current_stage_seq, func.count(LoanApplication.id))
        .where(LoanApplication.tenant_id == tid)
        .group_by(LoanApplication.current_stage_seq)
    ).all()
    stage_names = {s["seq"]: s["name"] for s in DEFAULT_STAGES}
    funnel = [{"name": stage_names.get(seq, f"Stage {seq}"), "count": c} for seq, c in sorted(funnel_rows)]

    pending_docs = count(DocumentRequest, DocumentRequest.status == "requested")
    todays_followups = db_session.execute(
        select(func.count(Task.id)).where(
            Task.tenant_id == tid, Task.done == False,  # noqa: E712
            Task.due_date <= date.today())
    ).scalar() or 0

    sub = db_session.execute(
        select(Subscription).where(Subscription.tenant_id == tid)
    ).scalar_one_or_none()

    kpis = {
        "total_leads": total_leads, "active_loans": active_loans,
        "sanctioned": sanctioned, "disbursed": disbursed,
        "disbursed_value": disbursed_value, "expected_commission": expected_commission,
        "pending_docs": pending_docs, "todays_followups": todays_followups,
    }
    return render_template("dashboard/tenant.html", kpis=kpis, funnel=funnel, sub=sub)


def _super_admin_dashboard():
    total_tenants = db_session.execute(select(func.count(Tenant.id))).scalar() or 0
    active_tenants = db_session.execute(
        select(func.count(Tenant.id)).where(Tenant.status == "active")
    ).scalar() or 0
    trials = db_session.execute(
        select(func.count(Subscription.id)).where(Subscription.status == "trial")
    ).scalar() or 0
    paying = db_session.execute(
        select(func.count(Subscription.id)).where(Subscription.status == "active")
    ).scalar() or 0

    mrr = db_session.execute(
        select(func.coalesce(func.sum(Plan.price_monthly), 0))
        .select_from(Subscription).join(Plan, Subscription.plan_id == Plan.id)
        .where(Subscription.status == "active")
    ).scalar() or 0

    recent = db_session.execute(
        select(Tenant).order_by(Tenant.created_at.desc()).limit(8)
    ).scalars().all()

    kpis = {"total_tenants": total_tenants, "active_tenants": active_tenants,
            "trials": trials, "paying": paying, "mrr": mrr}
    return render_template("dashboard/super_admin.html", kpis=kpis, recent=recent)
