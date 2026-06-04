"""DSA LoanFlow application factory."""
import os
from datetime import timedelta
from flask import Flask, render_template, session
from flask_login import current_user

from config import Config
from app.extensions import init_engine, db_session, login_manager, csrf


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    # --- database ---
    init_engine(app.config["SQLALCHEMY_DATABASE_URI"], app.config["SQLALCHEMY_ENGINE_OPTIONS"])

    @app.teardown_appcontext
    def remove_session(exc=None):
        db_session.remove()

    # --- login ---
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        from app.models.tenant import User
        return db_session.get(User, int(user_id))

    # --- csrf ---
    csrf.init_app(app)

    # --- session timeout (FR-1.6) ---
    @app.before_request
    def make_session_permanent():
        session.permanent = True
        app.permanent_session_lifetime = timedelta(
            minutes=app.config["SESSION_TIMEOUT_MINUTES"]
        )

    # --- template context: branding + unread notifications ---
    @app.context_processor
    def inject_globals():
        tenant = None
        unread = 0
        if current_user.is_authenticated:
            tenant = getattr(current_user, "tenant", None)
            from sqlalchemy import select, func
            from app.models.notification import Notification
            unread = db_session.execute(
                select(func.count(Notification.id)).where(
                    Notification.user_id == current_user.id,
                    Notification.read == False,  # noqa: E712
                )
            ).scalar() or 0
        return {
            "tenant": tenant,
            "unread_notifications": unread,
            "app_name": "DSA LoanFlow",
        }

    # --- blueprints ---
    from app.blueprints.auth import auth_bp
    from app.blueprints.main import main_bp
    from app.blueprints.crm import crm_bp
    from app.blueprints.loans import loans_bp
    from app.blueprints.documents import documents_bp
    from app.blueprints.credit import credit_bp
    from app.blueprints.lenders import lenders_bp
    from app.blueprints.billing import billing_bp
    from app.blueprints.reports import reports_bp
    from app.blueprints.portal import portal_bp
    from app.blueprints.admin import admin_bp
    from app.blueprints.settings import settings_bp
    from app.blueprints.notifications import notifications_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(crm_bp, url_prefix="/crm")
    app.register_blueprint(loans_bp, url_prefix="/loans")
    app.register_blueprint(documents_bp, url_prefix="/documents")
    app.register_blueprint(credit_bp, url_prefix="/credit")
    app.register_blueprint(lenders_bp, url_prefix="/lenders")
    app.register_blueprint(billing_bp, url_prefix="/billing")
    app.register_blueprint(reports_bp, url_prefix="/reports")
    app.register_blueprint(portal_bp, url_prefix="/portal")
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(settings_bp, url_prefix="/settings")
    app.register_blueprint(notifications_bp, url_prefix="/notifications")

    # --- error handlers ---
    for code in (401, 403, 404, 500):
        app.register_error_handler(code, _error_handler(code))

    @app.template_filter("inr")
    def inr_filter(value):
        try:
            return "₹{:,.0f}".format(float(value))
        except (TypeError, ValueError):
            return "₹0"

    @app.template_filter("hexrgb")
    def hexrgb_filter(value):
        """Convert a #rrggbb hex color to a space-separated 'r g b' string
        for use in CSS rgb(var(--x) / <alpha>) theming."""
        try:
            h = (value or "").lstrip("#")
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            return f"{r} {g} {b}"
        except (ValueError, IndexError):
            return "43 93 171"

    return app


def _error_handler(code):
    messages = {
        401: "Please sign in to continue.",
        403: "You don't have permission to view this page.",
        404: "The page you're looking for doesn't exist.",
        500: "Something went wrong on our end.",
    }

    def handler(e):
        db_session.rollback()
        return render_template("errors/error.html", code=code,
                               message=messages.get(code, "Error")), code
    return handler
