"""Plan-limit enforcement (FR-2.4): users, customers, credit-check quota."""
from sqlalchemy import select, func
from app.extensions import db_session
from app.models.subscription import Subscription
from app.models.crm import Customer
from app.models.tenant import User, ROLE_CUSTOMER


def _sub(tenant_id):
    return db_session.execute(
        select(Subscription).where(Subscription.tenant_id == tenant_id)
    ).scalar_one_or_none()


def plan_limits(tenant_id):
    sub = _sub(tenant_id)
    if not sub or not sub.plan:
        return {"max_users": 9999, "max_customers": 99999, "credit_check_quota": 99999}
    p = sub.plan
    return {"max_users": p.max_users, "max_customers": p.max_customers,
            "credit_check_quota": p.credit_check_quota}


def customer_count(tenant_id):
    return db_session.execute(
        select(func.count(Customer.id)).where(
            Customer.tenant_id == tenant_id, Customer.archived == False)  # noqa: E712
    ).scalar() or 0


def staff_count(tenant_id):
    return db_session.execute(
        select(func.count(User.id)).where(
            User.tenant_id == tenant_id, User.role != ROLE_CUSTOMER,
            User.is_active_flag == True)  # noqa: E712
    ).scalar() or 0


def can_add_customer(tenant_id):
    return customer_count(tenant_id) < plan_limits(tenant_id)["max_customers"]


def can_add_user(tenant_id):
    return staff_count(tenant_id) < plan_limits(tenant_id)["max_users"]


def credit_quota_left(tenant_id):
    sub = _sub(tenant_id)
    if not sub:
        return 0
    return max(0, plan_limits(tenant_id)["credit_check_quota"] - (sub.credit_checks_used or 0))


def consume_credit_check(tenant_id):
    sub = _sub(tenant_id)
    if sub:
        sub.credit_checks_used = (sub.credit_checks_used or 0) + 1
