"""Authentication, tenant self-registration, OTP verification, MFA (FR-1.x)."""
from datetime import datetime, date, timedelta
from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, session, current_app,
)
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy import select

from app.extensions import db_session
from app.models.tenant import (
    Tenant, User, ROLE_TENANT_ADMIN,
)
from app.models.subscription import Subscription, Plan
from app.models.loan import StageDefinition, DEFAULT_STAGES
from app.services import otp as otp_service
from app.services.audit import log_event
from app.utils.helpers import slugify

auth_bp = Blueprint("auth", __name__)


def _unique_slug(base):
    slug = slugify(base)
    candidate, i = slug, 1
    while db_session.execute(select(Tenant).where(Tenant.slug == candidate)).scalar_one_or_none():
        i += 1
        candidate = f"{slug}-{i}"
    return candidate


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        f = request.form
        business = f.get("business_name", "").strip()
        owner = f.get("owner_name", "").strip()
        email = f.get("email", "").strip().lower()
        mobile = f.get("mobile", "").strip()
        password = f.get("password", "")
        gst = f.get("gst", "").strip()
        pan = f.get("pan", "").strip()

        errors = []
        if not business:
            errors.append("Business name is required.")
        if not email or "@" not in email:
            errors.append("A valid email is required.")
        if not mobile or len(mobile) < 8:
            errors.append("A valid mobile number is required.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        existing = db_session.execute(
            select(User).where(User.email == email, User.role == ROLE_TENANT_ADMIN)
        ).scalar_one_or_none()
        if existing:
            errors.append("An account with this email already exists.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("auth/register.html", form=f)

        # Provision tenant workspace (FR-1.3)
        tenant = Tenant(
            business_name=business, slug=_unique_slug(business), owner_name=owner,
            contact_email=email, contact_mobile=mobile, gst=gst or None, pan=pan or None,
            status="active", settings={"mfa_required": False},
        )
        db_session.add(tenant)
        db_session.flush()

        admin = User(
            tenant_id=tenant.id, name=owner or business, email=email, mobile=mobile,
            role=ROLE_TENANT_ADMIN, is_active_flag=True,
        )
        admin.set_password(password)
        db_session.add(admin)

        # Default trial subscription on the first/free plan
        free_plan = db_session.execute(
            select(Plan).where(Plan.is_active == True).order_by(Plan.sort_order)  # noqa: E712
        ).scalars().first()
        trial_days = free_plan.trial_days if free_plan else 14
        sub = Subscription(
            tenant_id=tenant.id, plan_id=free_plan.id if free_plan else None,
            status="trial", billing_cycle="trial",
            trial_ends_at=date.today() + timedelta(days=trial_days or 14),
        )
        db_session.add(sub)

        # Seed default loan lifecycle stages for the tenant (FR-5.3, §6.2)
        for s in DEFAULT_STAGES:
            db_session.add(StageDefinition(
                tenant_id=tenant.id, loan_type=None, seq=s["seq"], key=s["key"],
                name=s["name"], visibility=s["visibility"], sla_hours=s["sla_hours"], active=True,
            ))

        db_session.commit()
        log_event("tenant.register", "Tenant", tenant.id, detail=business, tenant_id=tenant.id)

        # Issue OTP for email + mobile verification (FR-1.2)
        otp_service.issue_otp(email, "email", "verify")
        otp_service.issue_otp(mobile, "sms", "verify")
        session["pending_verify_user_id"] = admin.id
        flash("Account created. Please verify your email & mobile with the codes we sent.", "success")
        return redirect(url_for("auth.verify"))

    return render_template("auth/register.html", form={})


@auth_bp.route("/verify", methods=["GET", "POST"])
def verify():
    uid = session.get("pending_verify_user_id")
    if not uid:
        return redirect(url_for("auth.login"))
    user = db_session.get(User, uid)
    if not user:
        session.pop("pending_verify_user_id", None)
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        email_code = request.form.get("email_code", "").strip()
        sms_code = request.form.get("sms_code", "").strip()
        ok_email = otp_service.verify_otp(user.email, "verify", email_code)
        ok_sms = otp_service.verify_otp(user.mobile, "verify", sms_code) if user.mobile else True
        if ok_email and ok_sms:
            user.email_verified = True
            user.mobile_verified = True
            db_session.commit()
            session.pop("pending_verify_user_id", None)
            log_event("tenant.verified", "User", user.id, tenant_id=user.tenant_id)
            login_user(user)
            flash("Verification complete. Welcome to LoanFlow!", "success")
            return redirect(url_for("main.dashboard"))
        flash("One or more codes were invalid or expired. Please try again.", "danger")

    return render_template("auth/verify.html", user=user, dev_mode=_dev())


@auth_bp.route("/verify/resend")
def verify_resend():
    uid = session.get("pending_verify_user_id")
    if not uid:
        return redirect(url_for("auth.login"))
    user = db_session.get(User, uid)
    otp_service.issue_otp(user.email, "email", "verify")
    if user.mobile:
        otp_service.issue_otp(user.mobile, "sms", "verify")
    flash("New codes sent.", "info")
    return redirect(url_for("auth.verify"))


def _login_ctx(email=""):
    """Common template context for the login page, incl. dev quick-login data."""
    prefill = current_app.config.get("DEV_LOGIN_PREFILL", False)
    accounts = current_app.config.get("DEMO_ACCOUNTS", []) if prefill else []
    # On a fresh form (no email typed yet) default to the Tenant Admin account.
    default = next((a for a in accounts if a["label"] == "Tenant Admin"), None)
    password = ""
    if not email and default:
        email = default["email"]
        password = default["password"]
    return {"email": email, "password": password, "demo_accounts": accounts,
            "dev_prefill": prefill}


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        # Match super admin (tenant_id null) or tenant admin/staff by email
        user = db_session.execute(
            select(User).where(User.email == email).order_by(User.tenant_id.is_(None).desc())
        ).scalars().first()
        if not user or not user.check_password(password):
            flash("Invalid email or password.", "danger")
            log_event("auth.login_failed", detail=email)
            return render_template("auth/login.html", **_login_ctx(email))
        if not user.is_active_flag:
            flash("Your account is deactivated. Contact your administrator.", "danger")
            return render_template("auth/login.html", **_login_ctx(email))
        if user.tenant and user.tenant.status != "active":
            flash("This workspace is currently suspended. Please contact support.", "danger")
            return render_template("auth/login.html", **_login_ctx(email))
        if not user.email_verified and user.role == ROLE_TENANT_ADMIN:
            session["pending_verify_user_id"] = user.id
            otp_service.issue_otp(user.email, "email", "verify")
            flash("Please verify your account first.", "warning")
            return redirect(url_for("auth.verify"))

        # MFA (FR-1.7) — opt-in per tenant/user
        mfa_required = user.mfa_enabled or (user.tenant and (user.tenant.settings or {}).get("mfa_required"))
        if mfa_required:
            session["pending_mfa_user_id"] = user.id
            dest = user.email if user.email else user.mobile
            otp_service.issue_otp(dest, "email", "mfa")
            return redirect(url_for("auth.mfa"))

        _finish_login(user)
        return redirect(request.args.get("next") or url_for("main.dashboard"))

    return render_template("auth/login.html", **_login_ctx())


@auth_bp.route("/mfa", methods=["GET", "POST"])
def mfa():
    uid = session.get("pending_mfa_user_id")
    if not uid:
        return redirect(url_for("auth.login"))
    user = db_session.get(User, uid)
    if request.method == "POST":
        code = request.form.get("code", "").strip()
        if otp_service.verify_otp(user.email, "mfa", code):
            session.pop("pending_mfa_user_id", None)
            _finish_login(user)
            return redirect(url_for("main.dashboard"))
        flash("Invalid or expired code.", "danger")
    return render_template("auth/mfa.html", user=user, dev_mode=_dev())


def _finish_login(user):
    user.last_login_at = datetime.utcnow()
    db_session.commit()
    login_user(user)
    log_event("auth.login", "User", user.id, tenant_id=user.tenant_id)
    flash(f"Welcome back, {user.name}!", "success")


@auth_bp.route("/logout")
@login_required
def logout():
    log_event("auth.logout", "User", current_user.id, tenant_id=current_user.tenant_id)
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = db_session.execute(select(User).where(User.email == email)).scalars().first()
        if user:
            otp_service.issue_otp(user.email, "email", "reset")
        session["pending_reset_email"] = email
        flash("If that account exists, a reset code has been sent.", "info")
        return redirect(url_for("auth.reset"))
    return render_template("auth/forgot.html")


@auth_bp.route("/reset", methods=["GET", "POST"])
def reset():
    email = session.get("pending_reset_email")
    if not email:
        return redirect(url_for("auth.forgot"))
    if request.method == "POST":
        code = request.form.get("code", "").strip()
        password = request.form.get("password", "")
        if len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
            return render_template("auth/reset.html", email=email, dev_mode=_dev())
        if otp_service.verify_otp(email, "reset", code):
            user = db_session.execute(select(User).where(User.email == email)).scalars().first()
            if user:
                user.set_password(password)
                db_session.commit()
                session.pop("pending_reset_email", None)
                log_event("auth.password_reset", "User", user.id, tenant_id=user.tenant_id)
                flash("Password updated. Please sign in.", "success")
                return redirect(url_for("auth.login"))
        flash("Invalid or expired code.", "danger")
    return render_template("auth/reset.html", email=email, dev_mode=_dev())


def _dev():
    """Surface the latest OTP code in dev so testing needs no real email/SMS."""
    if current_app.config.get("NOTIFY_EMAIL_PROVIDER") != "console":
        return None
    tok = db_session.execute(
        select(OtpToken).where(OtpToken.consumed == False)  # noqa: E712
        .order_by(OtpToken.id.desc())
    ).scalars().first()
    return tok.code if tok else None


from app.models.tenant import OtpToken  # noqa: E402  (used by _dev)
