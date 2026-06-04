"""Reporting & analytics (SRS §7.3).

A suite of reports useful to a DSA running their loan business:
  - Overview        : headline KPIs, trend, funnel, by-type, leaderboard
  - Disbursement    : disbursed loans detail + monthly trend
  - Commission      : earned vs expected, by lender and by loan type
  - Pipeline        : stage funnel, conversion, aging / stuck loans
  - Lead Sources    : which sources convert best (marketing ROI)
  - Staff           : per-agent productivity and earnings

Every report supports the shared date-range filter and CSV export; most add
loan-type and owner filters where meaningful.
"""
from datetime import datetime, date
from collections import defaultdict
from flask import Blueprint, render_template, request
from flask_login import login_required
from sqlalchemy import select, func

from app.extensions import db_session
from app.models.loan import LoanApplication, DEFAULT_STAGES, LOAN_TYPES
from app.models.crm import Customer, PIPELINE_STAGES
from app.models.lender import Offer
from app.models.tenant import User, ROLE_CUSTOMER
from app.utils.security import staff_required, tenant_scoped, current_tenant_id
from app.utils.filters import get_date_filter, apply_date, csv_response

reports_bp = Blueprint("reports", __name__)

# Reports surfaced in the tab bar: (endpoint, label)
REPORT_TABS = [
    ("reports.index", "Overview"),
    ("reports.disbursement", "Disbursement"),
    ("reports.commission", "Commission"),
    ("reports.pipeline", "Pipeline"),
    ("reports.sources", "Lead Sources"),
    ("reports.staff", "Staff"),
]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _staff_map():
    return {u.id: u.name for u in db_session.execute(
        select(User).where(User.tenant_id == current_tenant_id(),
                           User.role != ROLE_CUSTOMER)
    ).scalars().all()}


def _staff_list():
    return db_session.execute(
        select(User).where(User.tenant_id == current_tenant_id(),
                           User.role != ROLE_CUSTOMER, User.is_active_flag == True)  # noqa: E712
        .order_by(User.name)
    ).scalars().all()


def _common_filters():
    """Read date + type + owner filters shared by most reports."""
    return {
        "df": get_date_filter("30d"),
        "ltype": request.args.get("type", ""),
        "owner": request.args.get("owner", ""),
    }


def _loans(df, ltype="", owner="", date_col=None):
    """Filtered loans. date_col defaults to created_at; pass disbursed_at for
    money reports that should be bucketed by when cash actually moved."""
    col = date_col if date_col is not None else LoanApplication.created_at
    stmt = apply_date(tenant_scoped(LoanApplication), col, df)
    if ltype:
        stmt = stmt.where(LoanApplication.loan_type == ltype)
    if owner:
        stmt = stmt.where(LoanApplication.owner_id == int(owner))
    return db_session.execute(stmt).scalars().all()


def _selected_lender_names(loan_ids):
    """Map loan_id -> selected offer's lender name (for money attribution)."""
    if not loan_ids:
        return {}
    rows = db_session.execute(
        select(Offer.loan_id, Offer.lender_name)
        .where(Offer.loan_id.in_(loan_ids), Offer.selected == True)  # noqa: E712
    ).all()
    return {lid: name for lid, name in rows}


def _ctx(report, extra):
    base = {"report": report, "tabs": REPORT_TABS, "loan_types": LOAN_TYPES,
            "staff_options": _staff_list()}
    base.update(extra)
    return base


# ---------------------------------------------------------------------------
# 1) Overview
# ---------------------------------------------------------------------------
@reports_bp.route("/")
@login_required
@staff_required
def index():
    f = _common_filters()
    loans = _loans(f["df"], f["ltype"], f["owner"])
    staff = _staff_map()

    fin = {
        "total_loans": len(loans),
        "requested": sum(float(l.amount or 0) for l in loans),
        "sanctioned": sum(float(l.sanctioned_amount or 0) for l in loans),
        "disbursed_value": sum(float(l.sanctioned_amount or 0) for l in loans if l.disbursed_at),
        "disbursed_count": sum(1 for l in loans if l.disbursed_at),
        "commission_earned": sum(float(l.commission_amount or 0) for l in loans if l.disbursed_at),
        "commission_expected": sum(float(l.commission_amount or 0) for l in loans),
    }
    fin["conversion"] = round(100 * fin["disbursed_count"] / fin["total_loans"], 1) if fin["total_loans"] else 0

    stage_names = {s["seq"]: s["name"] for s in DEFAULT_STAGES}
    fc = defaultdict(int)
    for l in loans:
        fc[l.current_stage_seq] += 1
    funnel = [{"name": stage_names.get(seq, f"Stage {seq}"), "count": fc[seq]} for seq in sorted(fc)]

    by_type = defaultdict(lambda: {"count": 0, "amount": 0.0})
    for l in loans:
        by_type[l.loan_type]["count"] += 1
        by_type[l.loan_type]["amount"] += float(l.amount or 0)
    type_rows = sorted(({"type": k, **v} for k, v in by_type.items()),
                       key=lambda r: r["amount"], reverse=True)

    monthly = defaultdict(float)
    for l in loans:
        if l.disbursed_at:
            monthly[l.disbursed_at.strftime("%Y-%m")] += float(l.sanctioned_amount or 0)
    trend = [{"month": k, "value": monthly[k]} for k in sorted(monthly)]

    perf = defaultdict(lambda: {"loans": 0, "disbursed": 0, "commission": 0.0})
    for l in loans:
        p = perf[l.owner_id]
        p["loans"] += 1
        if l.disbursed_at:
            p["disbursed"] += 1
            p["commission"] += float(l.commission_amount or 0)
    leaderboard = sorted(({"name": staff.get(oid, "Unassigned"), **v} for oid, v in perf.items()),
                         key=lambda r: r["commission"], reverse=True)

    return render_template("reports/overview.html", **_ctx("overview", dict(
        **f, fin=fin, funnel=funnel, type_rows=type_rows, trend=trend, leaderboard=leaderboard)))


# ---------------------------------------------------------------------------
# 2) Disbursement report
# ---------------------------------------------------------------------------
@reports_bp.route("/disbursement")
@login_required
@staff_required
def disbursement():
    f = _common_filters()
    # bucket by when disbursed
    loans = [l for l in _loans(f["df"], f["ltype"], f["owner"],
                               date_col=LoanApplication.disbursed_at) if l.disbursed_at]
    staff = _staff_map()
    lender_names = _selected_lender_names([l.id for l in loans])
    cust = {c.id: c for c in db_session.execute(tenant_scoped(Customer)).scalars().all()}

    monthly = defaultdict(lambda: {"count": 0, "value": 0.0})
    for l in loans:
        k = l.disbursed_at.strftime("%Y-%m")
        monthly[k]["count"] += 1
        monthly[k]["value"] += float(l.sanctioned_amount or 0)
    trend = [{"month": k, **monthly[k]} for k in sorted(monthly)]

    rows = sorted(loans, key=lambda l: l.disbursed_at, reverse=True)
    totals = {
        "count": len(loans),
        "value": sum(float(l.sanctioned_amount or 0) for l in loans),
        "avg": (sum(float(l.sanctioned_amount or 0) for l in loans) / len(loans)) if loans else 0,
        "commission": sum(float(l.commission_amount or 0) for l in loans),
    }
    return render_template("reports/disbursement.html", **_ctx("disbursement", dict(
        **f, rows=rows, trend=trend, totals=totals, staff=staff,
        lender_names=lender_names, cust=cust)))


@reports_bp.route("/disbursement.csv")
@login_required
@staff_required
def disbursement_csv():
    f = _common_filters()
    loans = [l for l in _loans(f["df"], f["ltype"], f["owner"],
                               date_col=LoanApplication.disbursed_at) if l.disbursed_at]
    staff = _staff_map()
    lender_names = _selected_lender_names([l.id for l in loans])
    cust = {c.id: c for c in db_session.execute(tenant_scoped(Customer)).scalars().all()}
    header = ["Disbursed On", "Ref", "Customer", "Type", "Lender", "Sanctioned",
              "Rate", "Tenure", "Commission", "Owner"]
    rows = [[l.disbursed_at.isoformat(), l.ref_no,
             cust[l.customer_id].name if l.customer_id in cust else "", l.loan_type,
             lender_names.get(l.id, ""), float(l.sanctioned_amount or 0),
             float(l.sanctioned_rate or 0), l.sanctioned_tenure or "",
             float(l.commission_amount or 0), staff.get(l.owner_id, "")]
            for l in sorted(loans, key=lambda x: x.disbursed_at, reverse=True)]
    return csv_response("loanflow_disbursement.csv", header, rows)


# ---------------------------------------------------------------------------
# 3) Commission report
# ---------------------------------------------------------------------------
@reports_bp.route("/commission")
@login_required
@staff_required
def commission():
    f = _common_filters()
    loans = _loans(f["df"], f["ltype"], f["owner"])
    lender_names = _selected_lender_names([l.id for l in loans])

    by_lender = defaultdict(lambda: {"earned": 0.0, "expected": 0.0, "count": 0})
    by_type = defaultdict(lambda: {"earned": 0.0, "expected": 0.0, "count": 0})
    for l in loans:
        comm = float(l.commission_amount or 0)
        earned = comm if l.disbursed_at else 0.0
        ln = lender_names.get(l.id) or "—"
        by_lender[ln]["expected"] += comm
        by_lender[ln]["earned"] += earned
        by_lender[ln]["count"] += 1
        by_type[l.loan_type]["expected"] += comm
        by_type[l.loan_type]["earned"] += earned
        by_type[l.loan_type]["count"] += 1

    lender_rows = sorted(({"name": k, **v} for k, v in by_lender.items()),
                         key=lambda r: r["earned"], reverse=True)
    type_rows = sorted(({"name": k, **v} for k, v in by_type.items()),
                       key=lambda r: r["earned"], reverse=True)
    totals = {
        "earned": sum(r["earned"] for r in lender_rows),
        "expected": sum(r["expected"] for r in lender_rows),
    }
    totals["pending"] = totals["expected"] - totals["earned"]
    return render_template("reports/commission.html", **_ctx("commission", dict(
        **f, lender_rows=lender_rows, type_rows=type_rows, totals=totals)))


@reports_bp.route("/commission.csv")
@login_required
@staff_required
def commission_csv():
    f = _common_filters()
    loans = _loans(f["df"], f["ltype"], f["owner"])
    lender_names = _selected_lender_names([l.id for l in loans])
    by_lender = defaultdict(lambda: {"earned": 0.0, "expected": 0.0, "count": 0})
    for l in loans:
        comm = float(l.commission_amount or 0)
        ln = lender_names.get(l.id) or "—"
        by_lender[ln]["expected"] += comm
        by_lender[ln]["earned"] += comm if l.disbursed_at else 0.0
        by_lender[ln]["count"] += 1
    header = ["Lender", "Loans", "Commission Earned", "Commission Expected", "Pending"]
    rows = [[k, v["count"], v["earned"], v["expected"], v["expected"] - v["earned"]]
            for k, v in sorted(by_lender.items(), key=lambda kv: kv[1]["earned"], reverse=True)]
    return csv_response("loanflow_commission.csv", header, rows)


# ---------------------------------------------------------------------------
# 4) Pipeline report (funnel, conversion, aging)
# ---------------------------------------------------------------------------
@reports_bp.route("/pipeline")
@login_required
@staff_required
def pipeline():
    f = _common_filters()
    loans = _loans(f["df"], f["ltype"], f["owner"])
    stage_names = {s["seq"]: s["name"] for s in DEFAULT_STAGES}

    fc = defaultdict(int)
    for l in loans:
        fc[l.current_stage_seq] += 1
    total = len(loans)
    funnel = []
    for s in DEFAULT_STAGES:
        cnt = fc.get(s["seq"], 0)
        funnel.append({"name": s["name"], "count": cnt,
                       "pct": round(100 * cnt / total, 1) if total else 0})

    # status split
    status = defaultdict(int)
    for l in loans:
        status[l.status] += 1

    # aging: active loans by days since last update, flag stale (>14d) ones
    now = datetime.utcnow()
    aging_buckets = {"0-7d": 0, "8-14d": 0, "15-30d": 0, "30d+": 0}
    stale = []
    for l in loans:
        if l.status != "active":
            continue
        ref = l.updated_at or l.created_at
        days = (now - ref).days if ref else 0
        if days <= 7:
            aging_buckets["0-7d"] += 1
        elif days <= 14:
            aging_buckets["8-14d"] += 1
        elif days <= 30:
            aging_buckets["15-30d"] += 1
        else:
            aging_buckets["30d+"] += 1
        if days >= 14:
            stale.append({"loan": l, "days": days,
                          "stage": stage_names.get(l.current_stage_seq, "—")})
    stale.sort(key=lambda r: r["days"], reverse=True)

    cust = {c.id: c for c in db_session.execute(tenant_scoped(Customer)).scalars().all()}
    conv = round(100 * sum(1 for l in loans if l.disbursed_at) / total, 1) if total else 0
    return render_template("reports/pipeline.html", **_ctx("pipeline", dict(
        **f, funnel=funnel, status=dict(status), aging=aging_buckets,
        stale=stale[:25], total=total, conversion=conv, cust=cust)))


@reports_bp.route("/pipeline.csv")
@login_required
@staff_required
def pipeline_csv():
    f = _common_filters()
    loans = _loans(f["df"], f["ltype"], f["owner"])
    total = len(loans)
    fc = defaultdict(int)
    for l in loans:
        fc[l.current_stage_seq] += 1
    header = ["Stage", "Loans", "% of total"]
    rows = [[s["name"], fc.get(s["seq"], 0),
             round(100 * fc.get(s["seq"], 0) / total, 1) if total else 0]
            for s in DEFAULT_STAGES]
    return csv_response("loanflow_pipeline.csv", header, rows)


# ---------------------------------------------------------------------------
# 5) Lead-source report (CRM marketing ROI)
# ---------------------------------------------------------------------------
@reports_bp.route("/sources")
@login_required
@staff_required
def sources():
    df = get_date_filter("30d")
    owner = request.args.get("owner", "")
    stmt = apply_date(tenant_scoped(Customer), Customer.created_at, df)
    if owner:
        stmt = stmt.where(Customer.owner_id == int(owner))
    customers = db_session.execute(stmt).scalars().all()

    # loans per customer for conversion
    cust_ids = [c.id for c in customers]
    loan_by_cust = defaultdict(list)
    if cust_ids:
        for l in db_session.execute(
            select(LoanApplication).where(LoanApplication.customer_id.in_(cust_ids))
        ).scalars().all():
            loan_by_cust[l.customer_id].append(l)

    by_src = defaultdict(lambda: {"leads": 0, "with_loan": 0, "disbursed": 0, "value": 0.0})
    for c in customers:
        src = c.lead_source or "Unknown"
        r = by_src[src]
        r["leads"] += 1
        loans = loan_by_cust.get(c.id, [])
        if loans:
            r["with_loan"] += 1
        for l in loans:
            if l.disbursed_at:
                r["disbursed"] += 1
                r["value"] += float(l.sanctioned_amount or 0)
    src_rows = []
    for k, v in by_src.items():
        conv = round(100 * v["disbursed"] / v["leads"], 1) if v["leads"] else 0
        src_rows.append({"source": k, **v, "conv": conv})
    src_rows.sort(key=lambda r: r["leads"], reverse=True)

    # pipeline-stage split of these leads
    stage_split = defaultdict(int)
    for c in customers:
        stage_split[c.pipeline_stage] += 1

    totals = {"leads": len(customers),
              "disbursed": sum(r["disbursed"] for r in src_rows),
              "value": sum(r["value"] for r in src_rows)}
    return render_template("reports/sources.html", **_ctx("sources", dict(
        df=df, owner=owner, src_rows=src_rows, totals=totals,
        stage_split=[(s, stage_split.get(s, 0)) for s in PIPELINE_STAGES])))


@reports_bp.route("/sources.csv")
@login_required
@staff_required
def sources_csv():
    df = get_date_filter("30d")
    customers = db_session.execute(
        apply_date(tenant_scoped(Customer), Customer.created_at, df)).scalars().all()
    cust_ids = [c.id for c in customers]
    loan_by_cust = defaultdict(list)
    if cust_ids:
        for l in db_session.execute(
            select(LoanApplication).where(LoanApplication.customer_id.in_(cust_ids))
        ).scalars().all():
            loan_by_cust[l.customer_id].append(l)
    by_src = defaultdict(lambda: {"leads": 0, "with_loan": 0, "disbursed": 0, "value": 0.0})
    for c in customers:
        r = by_src[c.lead_source or "Unknown"]
        r["leads"] += 1
        loans = loan_by_cust.get(c.id, [])
        if loans:
            r["with_loan"] += 1
        for l in loans:
            if l.disbursed_at:
                r["disbursed"] += 1
                r["value"] += float(l.sanctioned_amount or 0)
    header = ["Source", "Leads", "With Loan", "Disbursed", "Disbursed Value", "Conversion %"]
    rows = [[k, v["leads"], v["with_loan"], v["disbursed"], v["value"],
             round(100 * v["disbursed"] / v["leads"], 1) if v["leads"] else 0]
            for k, v in sorted(by_src.items(), key=lambda kv: kv[1]["leads"], reverse=True)]
    return csv_response("loanflow_lead_sources.csv", header, rows)


# ---------------------------------------------------------------------------
# 6) Staff performance
# ---------------------------------------------------------------------------
@reports_bp.route("/staff")
@login_required
@staff_required
def staff():
    f = _common_filters()
    loans = _loans(f["df"], f["ltype"], f["owner"])
    staff_map = _staff_map()

    perf = defaultdict(lambda: {"loans": 0, "active": 0, "disbursed": 0,
                                "value": 0.0, "commission": 0.0})
    for l in loans:
        p = perf[l.owner_id]
        p["loans"] += 1
        if l.status == "active":
            p["active"] += 1
        if l.disbursed_at:
            p["disbursed"] += 1
            p["value"] += float(l.sanctioned_amount or 0)
            p["commission"] += float(l.commission_amount or 0)
    rows = []
    for oid, v in perf.items():
        conv = round(100 * v["disbursed"] / v["loans"], 1) if v["loans"] else 0
        rows.append({"name": staff_map.get(oid, "Unassigned"), **v, "conv": conv})
    rows.sort(key=lambda r: r["commission"], reverse=True)
    totals = {
        "loans": sum(r["loans"] for r in rows),
        "disbursed": sum(r["disbursed"] for r in rows),
        "value": sum(r["value"] for r in rows),
        "commission": sum(r["commission"] for r in rows),
    }
    return render_template("reports/staff.html", **_ctx("staff", dict(
        **f, rows=rows, totals=totals)))


@reports_bp.route("/staff.csv")
@login_required
@staff_required
def staff_csv():
    f = _common_filters()
    loans = _loans(f["df"], f["ltype"], f["owner"])
    staff_map = _staff_map()
    perf = defaultdict(lambda: {"loans": 0, "disbursed": 0, "value": 0.0, "commission": 0.0})
    for l in loans:
        p = perf[l.owner_id]
        p["loans"] += 1
        if l.disbursed_at:
            p["disbursed"] += 1
            p["value"] += float(l.sanctioned_amount or 0)
            p["commission"] += float(l.commission_amount or 0)
    header = ["Staff", "Loans", "Disbursed", "Disbursed Value", "Commission", "Conversion %"]
    rows = [[staff_map.get(oid, "Unassigned"), v["loans"], v["disbursed"], v["value"],
             v["commission"], round(100 * v["disbursed"] / v["loans"], 1) if v["loans"] else 0]
            for oid, v in sorted(perf.items(), key=lambda kv: kv[1]["commission"], reverse=True)]
    return csv_response("loanflow_staff.csv", header, rows)


# Back-compat: old /reports/financial.csv still works (maps to disbursement)
@reports_bp.route("/financial.csv")
@login_required
@staff_required
def financial_csv():
    return disbursement_csv()
