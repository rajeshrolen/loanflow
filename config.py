"""Application configuration loaded from environment (.env)."""
import os
from dotenv import load_dotenv
from urllib.parse import quote_plus

load_dotenv()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-key")

    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_NAME = os.getenv("DB_NAME", "loanflow")
    DB_USER = os.getenv("DB_USER", "loanflow")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")

    # SQLAlchemy connection URL (password URL-encoded for special chars like @ $)
    SQLALCHEMY_DATABASE_URI = (
        f"mysql+pymysql://{DB_USER}:{quote_plus(DB_PASSWORD)}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4"
    )
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
        "pool_size": 10,
        "max_overflow": 20,
    }

    SESSION_TIMEOUT_MINUTES = int(os.getenv("SESSION_TIMEOUT_MINUTES", "30"))
    PERMANENT_SESSION_LIFETIME = SESSION_TIMEOUT_MINUTES * 60

    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024
    UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "static", "uploads")

    NOTIFY_EMAIL_PROVIDER = os.getenv("NOTIFY_EMAIL_PROVIDER", "console")
    NOTIFY_SMS_PROVIDER = os.getenv("NOTIFY_SMS_PROVIDER", "console")
    NOTIFY_WHATSAPP_PROVIDER = os.getenv("NOTIFY_WHATSAPP_PROVIDER", "console")
    CREDIT_BUREAU_PROVIDER = os.getenv("CREDIT_BUREAU_PROVIDER", "mock")
    PAYMENT_PROVIDER = os.getenv("PAYMENT_PROVIDER", "mock")

    WTF_CSRF_TIME_LIMIT = None  # tie CSRF to session lifetime

    # Dev convenience: when true, the login page shows one-click "quick login"
    # buttons that pre-fill credentials for each role. Disabled automatically
    # outside the development environment. Run `python manage.py demo` to create
    # these accounts.
    DEV_LOGIN_PREFILL = os.getenv("FLASK_ENV", "development") == "development"
    DEMO_ACCOUNTS = [
        {"label": "Super Admin", "email": "admin@loanflow.app", "password": "Admin@12345"},
        {"label": "Tenant Admin", "email": "admin@dsa.test", "password": "Demo@12345"},
        {"label": "DSA Staff", "email": "staff@dsa.test", "password": "Demo@12345"},
        {"label": "Customer", "email": "customer@dsa.test", "password": "Demo@12345"},
    ]
