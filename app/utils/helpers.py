"""Small shared helpers."""
import re
import secrets
from datetime import datetime


def slugify(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "tenant"


def gen_otp(n: int = 6) -> str:
    return "".join(secrets.choice("0123456789") for _ in range(n))


def gen_ref(prefix: str = "LN") -> str:
    return f"{prefix}-{datetime.now():%y%m%d}-{secrets.token_hex(2).upper()}"


def score_band(score) -> str:
    if score is None:
        return "NA"
    if score >= 800:
        return "Excellent"
    if score >= 750:
        return "Good"
    if score >= 650:
        return "Fair"
    return "Poor"


def calc_emi(principal, annual_rate_pct, months):
    """Standard reducing-balance EMI."""
    if not principal or not months:
        return 0.0
    r = (float(annual_rate_pct or 0) / 12) / 100
    n = int(months)
    p = float(principal)
    if r == 0:
        return round(p / n, 2)
    emi = p * r * (1 + r) ** n / ((1 + r) ** n - 1)
    return round(emi, 2)


def mask_pan(pan: str) -> str:
    if not pan or len(pan) < 4:
        return pan or ""
    return pan[:2] + "*" * (len(pan) - 4) + pan[-2:]
