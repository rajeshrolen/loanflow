"""OTP issue/verify for email & mobile verification, MFA, password reset."""
from datetime import datetime, timedelta
from sqlalchemy import select

from app.extensions import db_session
from app.models.tenant import OtpToken
from app.services import providers
from app.utils.helpers import gen_otp

OTP_TTL_MINUTES = 10


def issue_otp(identifier, channel, purpose):
    code = gen_otp()
    token = OtpToken(
        identifier=identifier, channel=channel, purpose=purpose, code=code,
        expires_at=datetime.utcnow() + timedelta(minutes=OTP_TTL_MINUTES),
    )
    db_session.add(token)
    db_session.commit()
    msg = f"Your DSA LoanFlow {purpose} code is {code}. Valid {OTP_TTL_MINUTES} min."
    if channel == "email":
        providers.send_email(identifier, "Your LoanFlow verification code", msg)
    else:
        providers.send_sms(identifier, msg)
    return code  # returned so dev console can surface it


def verify_otp(identifier, purpose, code) -> bool:
    if not code:
        return False
    stmt = (
        select(OtpToken)
        .where(OtpToken.identifier == identifier, OtpToken.purpose == purpose,
               OtpToken.code == code, OtpToken.consumed == False)  # noqa: E712
        .order_by(OtpToken.id.desc())
    )
    token = db_session.execute(stmt).scalars().first()
    if not token:
        return False
    if token.expires_at < datetime.utcnow():
        return False
    token.consumed = True
    db_session.commit()
    return True
