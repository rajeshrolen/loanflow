"""Create in-app + multi-channel notifications (FR-9.x)."""
from app.extensions import db_session
from app.models.notification import Notification
from app.services import providers


def notify(user_id, title, body=None, link=None, tenant_id=None,
           channels=("in_app",), to_email=None, to_mobile=None, commit=True):
    """Create an in-app notification and optionally fan out to email/sms/whatsapp."""
    n = Notification(user_id=user_id, tenant_id=tenant_id, title=title,
                     body=body, link=link, channel="in_app")
    db_session.add(n)
    for ch in channels:
        if ch == "email" and to_email:
            providers.send_email(to_email, title, body or title)
        elif ch == "sms" and to_mobile:
            providers.send_sms(to_mobile, f"{title}: {body or ''}")
        elif ch == "whatsapp" and to_mobile:
            providers.send_whatsapp(to_mobile, f"{title}: {body or ''}")
    if commit:
        db_session.commit()
    return n
