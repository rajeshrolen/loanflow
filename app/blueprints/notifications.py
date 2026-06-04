"""In-app notification center (FR-9.3)."""
from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required, current_user
from sqlalchemy import select, update

from app.extensions import db_session
from app.models.notification import Notification

notifications_bp = Blueprint("notifications", __name__)


@notifications_bp.route("/")
@login_required
def index():
    items = db_session.execute(
        select(Notification).where(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc()).limit(100)
    ).scalars().all()
    return render_template("notifications/index.html", items=items)


@notifications_bp.route("/read/<int:nid>")
@login_required
def read(nid):
    n = db_session.get(Notification, nid)
    if n and n.user_id == current_user.id:
        n.read = True
        db_session.commit()
    return redirect(n.link if (n and n.link) else url_for("notifications.index"))


@notifications_bp.route("/read-all")
@login_required
def read_all():
    db_session.execute(
        update(Notification).where(
            Notification.user_id == current_user.id, Notification.read == False  # noqa: E712
        ).values(read=True)
    )
    db_session.commit()
    return redirect(url_for("notifications.index"))
