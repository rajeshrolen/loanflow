"""Lender catalog & comparison (FR-7.x) — full CRUD for tenant lenders/products."""
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from sqlalchemy import select, or_, func

from app.extensions import db_session
from app.models.lender import Lender, LenderProduct, Offer, CommissionSlab
from app.models.loan import LoanApplication, LOAN_TYPES
from app.services.audit import log_event
from app.utils.security import (staff_required, tenant_admin_required,
                                get_scoped_or_404, current_tenant_id)
from app.utils.helpers import calc_emi

lenders_bp = Blueprint("lenders", __name__)


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def _visible_products(tid, loan_type=None):
    """Global catalog + this tenant's own products (for comparison)."""
    stmt = (select(LenderProduct, Lender)
            .join(Lender, LenderProduct.lender_id == Lender.id)
            .where(LenderProduct.active == True, Lender.active == True,  # noqa: E712
                   or_(LenderProduct.tenant_id.is_(None), LenderProduct.tenant_id == tid)))
    if loan_type:
        stmt = stmt.where(LenderProduct.loan_type == loan_type)
    stmt = stmt.order_by(LenderProduct.interest_rate)
    return db_session.execute(stmt).all()


def _own_lender_or_404(lid):
    """Fetch a lender that belongs to the current tenant (editable). 404 otherwise."""
    lender = db_session.get(Lender, lid)
    if not lender or lender.tenant_id != current_tenant_id():
        abort(404)
    return lender


def _own_product_or_404(pid):
    prod = db_session.get(LenderProduct, pid)
    if not prod or prod.tenant_id != current_tenant_id():
        abort(404)
    return prod


def _tenant_lenders(tid, include_global=True):
    cond = [Lender.tenant_id == tid]
    if include_global:
        cond = [or_(Lender.tenant_id == tid, Lender.tenant_id.is_(None))]
    return db_session.execute(
        select(Lender).where(*cond).order_by(Lender.name)
    ).scalars().all()


# ----------------------------------------------------------------------------
# Listing + filters
# ----------------------------------------------------------------------------
@lenders_bp.route("/")
@login_required
@staff_required
def index():
    tid = current_tenant_id()
    q = request.args.get("q", "").strip()
    ltype = request.args.get("type", "")
    scope = request.args.get("scope", "")          # '', 'custom', 'global'
    status = request.args.get("status", "active")  # active|inactive|all
    rate_max = request.args.get("rate_max", "").strip()

    stmt = (select(LenderProduct, Lender)
            .join(Lender, LenderProduct.lender_id == Lender.id)
            .where(or_(LenderProduct.tenant_id.is_(None), LenderProduct.tenant_id == tid)))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Lender.name.like(like), LenderProduct.name.like(like)))
    if ltype:
        stmt = stmt.where(LenderProduct.loan_type == ltype)
    if scope == "custom":
        stmt = stmt.where(LenderProduct.tenant_id == tid)
    elif scope == "global":
        stmt = stmt.where(LenderProduct.tenant_id.is_(None))
    if status == "active":
        stmt = stmt.where(LenderProduct.active == True)  # noqa: E712
    elif status == "inactive":
        stmt = stmt.where(LenderProduct.active == False)  # noqa: E712
    if rate_max:
        try:
            stmt = stmt.where(LenderProduct.interest_rate <= float(rate_max))
        except ValueError:
            pass
    stmt = stmt.order_by(Lender.name, LenderProduct.interest_rate)
    rows = db_session.execute(stmt).all()

    # tenant's own lenders (manageable)
    own_lenders = db_session.execute(
        select(Lender).where(Lender.tenant_id == tid).order_by(Lender.name)
    ).scalars().all()
    prod_counts = dict(db_session.execute(
        select(LenderProduct.lender_id, func.count(LenderProduct.id))
        .where(LenderProduct.tenant_id == tid).group_by(LenderProduct.lender_id)
    ).all())

    slabs = db_session.execute(
        select(CommissionSlab).where(CommissionSlab.tenant_id == tid)
    ).scalars().all()

    summary = {
        "products": len(rows),
        "custom": sum(1 for p, _ in rows if p.tenant_id),
        "lenders": len(own_lenders),
        "avg_rate": round(sum(float(p.interest_rate or 0) for p, _ in rows) / len(rows), 2) if rows else 0,
    }
    return render_template("lenders/index.html", rows=rows, ltype=ltype, q=q, scope=scope,
                           status=status, rate_max=rate_max, loan_types=LOAN_TYPES,
                           slabs=slabs, own_lenders=own_lenders, prod_counts=prod_counts,
                           summary=summary)


# ----------------------------------------------------------------------------
# Lender CRUD (tenant-owned)
# ----------------------------------------------------------------------------
@lenders_bp.route("/lender/new", methods=["GET", "POST"])
@lenders_bp.route("/lender/<int:lid>/edit", methods=["GET", "POST"])
@login_required
@staff_required
def lender_form(lid=None):
    tid = current_tenant_id()
    lender = _own_lender_or_404(lid) if lid else None
    if request.method == "POST":
        f = request.form
        name = f.get("name", "").strip()
        if not name:
            flash("Lender name is required.", "danger")
            return render_template("lenders/lender_form.html", lender=lender)
        if not lender:
            lender = Lender(tenant_id=tid)
            db_session.add(lender)
        lender.name = name
        lender.logo_url = f.get("logo_url", "").strip() or None
        lender.active = f.get("active") == "1"
        db_session.commit()
        log_event("lender.save", "Lender", lender.id, detail=name)
        flash(f"Lender '{name}' saved.", "success")
        return redirect(url_for("lenders.index"))
    return render_template("lenders/lender_form.html", lender=lender)


@lenders_bp.route("/lender/<int:lid>/delete", methods=["POST"])
@login_required
@staff_required
def lender_delete(lid):
    lender = _own_lender_or_404(lid)
    # remove its products too
    db_session.execute(
        LenderProduct.__table__.delete().where(LenderProduct.lender_id == lender.id,
                                                LenderProduct.tenant_id == current_tenant_id()))
    name = lender.name
    db_session.delete(lender)
    db_session.commit()
    log_event("lender.delete", "Lender", lid, detail=name)
    flash(f"Lender '{name}' and its products removed.", "info")
    return redirect(url_for("lenders.index"))


@lenders_bp.route("/lender/<int:lid>/toggle", methods=["POST"])
@login_required
@staff_required
def lender_toggle(lid):
    lender = _own_lender_or_404(lid)
    lender.active = not lender.active
    db_session.commit()
    flash(f"Lender '{lender.name}' {'activated' if lender.active else 'deactivated'}.", "success")
    return redirect(url_for("lenders.index"))


# ----------------------------------------------------------------------------
# Product CRUD (tenant-owned)
# ----------------------------------------------------------------------------
@lenders_bp.route("/product/new", methods=["GET", "POST"])
@lenders_bp.route("/product/<int:pid>/edit", methods=["GET", "POST"])
@login_required
@staff_required
def product_form(pid=None):
    tid = current_tenant_id()
    prod = _own_product_or_404(pid) if pid else None
    own_lenders = db_session.execute(
        select(Lender).where(Lender.tenant_id == tid).order_by(Lender.name)
    ).scalars().all()

    if request.method == "POST":
        f = request.form
        if not own_lenders:
            flash("Add a lender first before creating products.", "warning")
            return redirect(url_for("lenders.lender_form"))
        name = f.get("name", "").strip()
        lender_id = f.get("lender_id")
        if not name or not lender_id:
            flash("Product name and lender are required.", "danger")
            return render_template("lenders/product_form.html", prod=prod,
                                   own_lenders=own_lenders, loan_types=LOAN_TYPES)
        # ensure the chosen lender belongs to this tenant
        _own_lender_or_404(int(lender_id))
        if not prod:
            prod = LenderProduct(tenant_id=tid)
            db_session.add(prod)

        def num(key, cast=float):
            v = f.get(key, "").strip()
            try:
                return cast(v) if v != "" else None
            except ValueError:
                return None

        prod.lender_id = int(lender_id)
        prod.name = name
        prod.loan_type = f.get("loan_type", "Personal")
        prod.interest_rate = num("interest_rate")
        prod.processing_fee_pct = num("processing_fee_pct")
        prod.min_tenure = num("min_tenure", int)
        prod.max_tenure = num("max_tenure", int)
        prod.min_amount = num("min_amount")
        prod.max_amount = num("max_amount")
        prod.eligibility_notes = f.get("eligibility_notes", "").strip() or None
        prod.active = f.get("active") == "1"
        db_session.commit()
        log_event("product.save", "LenderProduct", prod.id, detail=name)
        flash(f"Product '{name}' saved.", "success")
        return redirect(url_for("lenders.index"))

    return render_template("lenders/product_form.html", prod=prod,
                           own_lenders=own_lenders, loan_types=LOAN_TYPES)


@lenders_bp.route("/product/<int:pid>/delete", methods=["POST"])
@login_required
@staff_required
def product_delete(pid):
    prod = _own_product_or_404(pid)
    name = prod.name
    db_session.delete(prod)
    db_session.commit()
    log_event("product.delete", "LenderProduct", pid, detail=name)
    flash(f"Product '{name}' removed.", "info")
    return redirect(url_for("lenders.index"))


@lenders_bp.route("/product/<int:pid>/toggle", methods=["POST"])
@login_required
@staff_required
def product_toggle(pid):
    prod = _own_product_or_404(pid)
    prod.active = not prod.active
    db_session.commit()
    flash(f"Product '{prod.name}' {'activated' if prod.active else 'deactivated'}.", "success")
    return redirect(url_for("lenders.index"))


@lenders_bp.route("/product/<int:pid>/customize", methods=["POST"])
@login_required
@staff_required
def product_customize(pid):
    """Clone a GLOBAL catalog product into the tenant's own editable catalog.

    Turns the read-only global rows into something actionable: the lender is
    mirrored as a tenant-owned lender (reused if it already exists by name),
    and the product is copied so the agent can tweak rate/fee/tenure freely.
    """
    tid = current_tenant_id()
    src = db_session.get(LenderProduct, pid)
    if not src or src.tenant_id is not None:
        # only global products are customizable this way
        abort(404)
    global_lender = db_session.get(Lender, src.lender_id)
    src_name = global_lender.name if global_lender else "Lender"

    # reuse a same-named tenant lender, else create one
    own_lender = db_session.execute(
        select(Lender).where(Lender.tenant_id == tid, Lender.name == src_name)
    ).scalars().first()
    if not own_lender:
        own_lender = Lender(tenant_id=tid, name=src_name,
                            logo_url=global_lender.logo_url if global_lender else None,
                            active=True)
        db_session.add(own_lender)
        db_session.flush()

    clone = LenderProduct(
        tenant_id=tid, lender_id=own_lender.id, loan_type=src.loan_type,
        name=src.name, interest_rate=src.interest_rate,
        processing_fee_pct=src.processing_fee_pct, min_tenure=src.min_tenure,
        max_tenure=src.max_tenure, min_amount=src.min_amount, max_amount=src.max_amount,
        eligibility_notes=src.eligibility_notes, active=True)
    db_session.add(clone)
    db_session.commit()
    log_event("product.customize", "LenderProduct", clone.id, detail=src.name)
    flash(f"'{src.name}' copied to your catalog — edit it to set your own terms.", "success")
    return redirect(url_for("lenders.product_form", pid=clone.id))


# ----------------------------------------------------------------------------
# Compare / offers (unchanged behaviour)
# ----------------------------------------------------------------------------
@lenders_bp.route("/compare/<int:lid>")
@login_required
@staff_required
def compare(lid):
    loan = get_scoped_or_404(LoanApplication, lid)
    tid = current_tenant_id()
    products = _visible_products(tid, loan.loan_type)
    amount = float(loan.amount or 0)
    tenure = int(loan.tenure_months or 12)
    rows = []
    for prod, lender in products:
        rate = float(prod.interest_rate or 0)
        emi = calc_emi(amount, rate, tenure) if amount else 0
        fee = amount * float(prod.processing_fee_pct or 0) / 100
        total = emi * tenure + fee if amount else 0
        rows.append({"product": prod, "lender": lender, "emi": emi,
                     "fee": fee, "total": total, "rate": rate})
    offers = db_session.execute(
        select(Offer).where(Offer.loan_id == loan.id).order_by(Offer.interest_rate)
    ).scalars().all()
    return render_template("lenders/compare.html", loan=loan, rows=rows, offers=offers,
                           amount=amount, tenure=tenure)


@lenders_bp.route("/offer/add/<int:lid>", methods=["POST"])
@login_required
@staff_required
def add_offer(lid):
    loan = get_scoped_or_404(LoanApplication, lid)
    f = request.form
    amount = float(loan.amount or 0)
    tenure = int(f.get("tenure_months") or loan.tenure_months or 12)
    rate = float(f["interest_rate"]) if f.get("interest_rate") else 0
    fee_pct = float(f["processing_fee_pct"]) if f.get("processing_fee_pct") else 0
    emi = calc_emi(amount, rate, tenure)
    total = emi * tenure + (amount * fee_pct / 100)
    offer = Offer(tenant_id=loan.tenant_id, loan_id=loan.id,
                  lender_id=int(f["lender_id"]) if f.get("lender_id") else None,
                  lender_name=f.get("lender_name", "Lender").strip(),
                  product_name=f.get("product_name", "").strip() or None,
                  interest_rate=rate, processing_fee_pct=fee_pct,
                  tenure_months=tenure, amount=amount, emi=emi, total_cost=total)
    db_session.add(offer)
    db_session.commit()
    log_event("offer.add", "LoanApplication", loan.id, detail=offer.lender_name)
    flash(f"Offer from {offer.lender_name} added.", "success")
    return redirect(url_for("lenders.compare", lid=lid))


@lenders_bp.route("/offer/<int:oid>/<action>")
@login_required
@staff_required
def offer_action(oid, action):
    offer = get_scoped_or_404(Offer, oid)
    loan = db_session.get(LoanApplication, offer.loan_id)
    if action == "shortlist":
        offer.shortlisted = not offer.shortlisted
    elif action == "recommend":
        offer.recommended = not offer.recommended
    elif action == "select":
        for o in db_session.execute(
                select(Offer).where(Offer.loan_id == loan.id)).scalars().all():
            o.selected = False
        offer.selected = True
        loan.selected_lender_id = offer.lender_id
        log_event("offer.select", "LoanApplication", loan.id, detail=offer.lender_name)
        flash(f"{offer.lender_name} selected for this loan.", "success")
    elif action == "delete":
        db_session.delete(offer)
        flash("Offer removed.", "info")
    db_session.commit()
    return redirect(url_for("lenders.compare", lid=offer.loan_id if action != "delete" else loan.id))


# ----------------------------------------------------------------------------
# Commission slabs
# ----------------------------------------------------------------------------
@lenders_bp.route("/slab/add", methods=["POST"])
@login_required
@tenant_admin_required
def add_slab():
    tid = current_tenant_id()
    f = request.form
    db_session.add(CommissionSlab(
        tenant_id=tid, lender_id=int(f["lender_id"]) if f.get("lender_id") else None,
        loan_type=f.get("loan_type") or None,
        rate_pct=float(f["rate_pct"]) if f.get("rate_pct") else None,
        notes=f.get("notes", "").strip() or None))
    db_session.commit()
    flash("Commission slab added.", "success")
    return redirect(url_for("lenders.index"))


@lenders_bp.route("/slab/<int:sid>/delete", methods=["POST"])
@login_required
@tenant_admin_required
def slab_delete(sid):
    slab = db_session.get(CommissionSlab, sid)
    if slab and slab.tenant_id == current_tenant_id():
        db_session.delete(slab)
        db_session.commit()
        flash("Commission slab removed.", "info")
    return redirect(url_for("lenders.index"))
