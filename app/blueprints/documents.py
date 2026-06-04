"""Document collection & verification (FR-6.x)."""
import os
import secrets
from flask import (Blueprint, render_template, request, redirect, url_for, flash,
                   current_app, send_from_directory, abort)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from sqlalchemy import select
from datetime import datetime

from app.extensions import db_session
from app.models.document import DocumentRequest, Document
from app.models.crm import Customer
from app.models.loan import LoanApplication
from app.services.audit import log_event
from app.services.notifications import notify
from app.models.tenant import User, ROLE_CUSTOMER
from app.utils.security import staff_required, tenant_scoped, get_scoped_or_404, current_tenant_id

documents_bp = Blueprint("documents", __name__)

ALLOWED_EXT = {"pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"}
CHECKLISTS = {
    "Home": ["PAN Card", "Aadhaar", "Salary Slips (3m)", "Bank Statement (6m)", "Property Papers", "ITR (2y)"],
    "Personal": ["PAN Card", "Aadhaar", "Salary Slips (3m)", "Bank Statement (3m)"],
    "Business": ["PAN Card", "Aadhaar", "GST Returns", "Bank Statement (12m)", "ITR (2y)", "Business Proof"],
    "LAP": ["PAN Card", "Aadhaar", "Property Papers", "Bank Statement (6m)", "ITR (2y)"],
    "Auto": ["PAN Card", "Aadhaar", "Salary Slips (3m)", "Bank Statement (3m)", "Driving License"],
    "Education": ["PAN Card", "Aadhaar", "Admission Letter", "Fee Structure", "Co-applicant Income"],
    "Gold": ["PAN Card", "Aadhaar"],
}


def _allowed(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT


@documents_bp.route("/")
@login_required
@staff_required
def index():
    reqs = db_session.execute(
        tenant_scoped(DocumentRequest).order_by(DocumentRequest.created_at.desc())
    ).scalars().all()
    cust = {c.id: c for c in db_session.execute(tenant_scoped(Customer)).scalars().all()}
    return render_template("documents/index.html", reqs=reqs, cust=cust)


@documents_bp.route("/request", methods=["POST"])
@login_required
@staff_required
def request_docs():
    """Create one or more document requests for a loan (FR-6.1, 6.2)."""
    tid = current_tenant_id()
    loan = get_scoped_or_404(LoanApplication, int(request.form["loan_id"]))
    doc_types = request.form.getlist("doc_type") or [request.form.get("doc_type_single", "")]
    due = request.form.get("due_date")
    notes = request.form.get("notes", "").strip()
    created = 0
    for dt in doc_types:
        dt = dt.strip()
        if not dt:
            continue
        dr = DocumentRequest(tenant_id=tid, customer_id=loan.customer_id, loan_id=loan.id,
                             stage_seq=loan.current_stage_seq, doc_type=dt, notes=notes or None,
                             status="requested", requested_by=current_user.id)
        if due:
            try:
                dr.due_date = datetime.strptime(due, "%Y-%m-%d").date()
            except ValueError:
                pass
        db_session.add(dr)
        created += 1
    db_session.commit()
    log_event("doc.request", "LoanApplication", loan.id, detail=f"{created} docs")
    # notify customer portal user
    user = db_session.execute(
        select(User).where(User.customer_id == loan.customer_id, User.role == ROLE_CUSTOMER)
    ).scalars().first()
    if user:
        notify(user.id, "Documents requested",
               f"{created} document(s) requested for your {loan.loan_type} loan.",
               link=url_for("portal.loan", lid=loan.id), tenant_id=tid)
    flash(f"Requested {created} document(s).", "success")
    return redirect(url_for("loans.view", lid=loan.id))


@documents_bp.route("/upload/<int:req_id>", methods=["POST"])
@login_required
def upload(req_id):
    """Upload a file against a request. Used by staff AND customers."""
    dr = db_session.get(DocumentRequest, req_id)
    if not dr:
        abort(404)
    # access: staff of tenant, or the customer who owns it
    if current_user.is_customer:
        if dr.customer_id != current_user.customer_id:
            abort(403)
    elif current_user.is_staff:
        if dr.tenant_id != current_user.tenant_id:
            abort(403)
    else:
        abort(403)

    file = request.files.get("file")
    if not file or not file.filename:
        flash("Please choose a file.", "danger")
        return _back(dr)
    if not _allowed(file.filename):
        flash("File type not allowed.", "danger")
        return _back(dr)

    folder = os.path.join(current_app.config["UPLOAD_FOLDER"], str(dr.tenant_id))
    os.makedirs(folder, exist_ok=True)
    ext = file.filename.rsplit(".", 1)[1].lower()
    stored = f"{secrets.token_hex(8)}.{ext}"
    file.save(os.path.join(folder, stored))

    # versioning: increment if replacing
    prev = db_session.execute(
        select(Document).where(Document.request_id == dr.id).order_by(Document.version.desc())
    ).scalars().first()
    version = (prev.version + 1) if prev else 1

    doc = Document(tenant_id=dr.tenant_id, customer_id=dr.customer_id, loan_id=dr.loan_id,
                   request_id=dr.id, doc_type=dr.doc_type,
                   original_name=secure_filename(file.filename), stored_name=stored,
                   mime=file.mimetype, size_bytes=0, version=version, status="received",
                   uploaded_by=current_user.id,
                   uploaded_by_role="customer" if current_user.is_customer else "staff")
    db_session.add(doc)
    dr.status = "received"
    db_session.commit()
    log_event("doc.upload", "DocumentRequest", dr.id, detail=dr.doc_type,
              tenant_id=dr.tenant_id)
    flash("Document uploaded.", "success")
    return _back(dr)


@documents_bp.route("/verify/<int:doc_id>/<status>")
@login_required
@staff_required
def verify(doc_id, status):
    doc = get_scoped_or_404(Document, doc_id)
    if status in ("verified", "rejected", "received"):
        doc.status = status
        doc.remarks = request.args.get("remarks")
        if doc.request:
            doc.request.status = status
        db_session.commit()
        log_event(f"doc.{status}", "Document", doc.id, detail=doc.doc_type)
        flash(f"Document marked {status}.", "success")
    return redirect(url_for("loans.view", lid=doc.loan_id) if doc.loan_id else url_for("documents.index"))


@documents_bp.route("/file/<int:doc_id>")
@login_required
def download(doc_id):
    doc = db_session.get(Document, doc_id)
    if not doc:
        abort(404)
    if current_user.is_customer:
        if doc.customer_id != current_user.customer_id:
            abort(403)
    elif not current_user.is_super_admin and doc.tenant_id != current_user.tenant_id:
        abort(403)
    folder = os.path.join(current_app.config["UPLOAD_FOLDER"], str(doc.tenant_id))
    return send_from_directory(folder, doc.stored_name, as_attachment=True,
                               download_name=doc.original_name)


def _back(dr):
    if current_user.is_customer:
        return redirect(url_for("portal.loan", lid=dr.loan_id) if dr.loan_id else url_for("portal.home"))
    return redirect(url_for("loans.view", lid=dr.loan_id) if dr.loan_id else url_for("documents.index"))
