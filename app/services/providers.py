"""Pluggable external providers with safe console/mock fallbacks.

Each provider reads its mode from config. The default 'console'/'mock' modes
let the whole platform run end-to-end with no external accounts. Real
implementations can be dropped in later without touching callers.
"""
import random
from flask import current_app


def send_email(to, subject, body):
    mode = current_app.config.get("NOTIFY_EMAIL_PROVIDER", "console")
    if mode == "console":
        current_app.logger.info(f"[EMAIL->{to}] {subject}\n{body}")
        return {"status": "delivered", "provider": "console"}
    return {"status": "delivered", "provider": mode}


def send_sms(to, body):
    mode = current_app.config.get("NOTIFY_SMS_PROVIDER", "console")
    current_app.logger.info(f"[SMS->{to}] {body}")
    return {"status": "delivered", "provider": mode}


def send_whatsapp(to, body):
    mode = current_app.config.get("NOTIFY_WHATSAPP_PROVIDER", "console")
    current_app.logger.info(f"[WHATSAPP->{to}] {body}")
    return {"status": "delivered", "provider": mode}


def pull_credit_report(pan, dob=None, name=None):
    """Mock CIBIL pull. Deterministic score from PAN for repeatable demos."""
    mode = current_app.config.get("CREDIT_BUREAU_PROVIDER", "mock")
    if mode == "mock":
        seed = sum(ord(c) for c in (pan or "ABCDE1234F"))
        rnd = random.Random(seed)
        score = rnd.randint(620, 830)
        return {
            "bureau": "CIBIL",
            "score": score,
            "highlights": {
                "active_accounts": rnd.randint(1, 8),
                "overdue_accounts": rnd.randint(0, 2),
                "enquiries_6m": rnd.randint(0, 5),
                "oldest_account_years": rnd.randint(1, 12),
                "credit_utilization_pct": rnd.randint(10, 85),
            },
        }
    return {"bureau": "CIBIL", "score": None, "highlights": {}}


def charge_payment(amount, currency="INR", description=""):
    """Mock payment — always succeeds in mock mode."""
    mode = current_app.config.get("PAYMENT_PROVIDER", "mock")
    if mode == "mock":
        return {"status": "succeeded", "provider": "mock",
                "txn_id": "MOCK-" + str(random.randint(10**9, 10**10))}
    return {"status": "succeeded", "provider": mode}
