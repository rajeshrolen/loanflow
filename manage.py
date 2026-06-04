"""Management CLI: init-db, seed, reset-db, create-superadmin.

Usage:
    python3 manage.py init-db
    python3 manage.py seed
    python3 manage.py demo              # create one demo account per role (pw: Demo@12345)
    python3 manage.py reset-db          # DROP all + recreate + seed
    python3 manage.py create-superadmin <email> <password> [name]
"""
import sys
from app import create_app
from app import extensions
from app.extensions import Base, db_session
import app.models  # noqa: F401  (populate metadata)


def init_db():
    Base.metadata.create_all(bind=extensions.engine)
    print("OK Tables created/verified.")


def drop_db():
    Base.metadata.drop_all(bind=extensions.engine)
    print("OK Tables dropped.")


def seed():
    from app.models.tenant import User, ROLE_SUPER_ADMIN
    from app.models.subscription import Plan
    from app.models.lender import Lender, LenderProduct
    from sqlalchemy import select

    # --- Super Admin ---
    existing = db_session.execute(
        select(User).where(User.role == ROLE_SUPER_ADMIN)
    ).scalars().first()
    if not existing:
        sa = User(tenant_id=None, name="Platform Admin",
                  email="admin@loanflow.app", role=ROLE_SUPER_ADMIN,
                  is_active_flag=True, email_verified=True, mobile_verified=True)
        sa.set_password("Admin@12345")
        db_session.add(sa)
        print("OK Super Admin created: admin@loanflow.app / Admin@12345")
    else:
        print("- Super Admin already exists.")

    # --- Plans ---
    plans = [
        dict(code="starter", name="Starter", description="For solo agents getting started.",
             price_monthly=0, price_annual=0, trial_days=14, max_users=2,
             max_customers=50, credit_check_quota=15, sort_order=1,
             features={"white_label": False, "custom_roles": False}),
        dict(code="growth", name="Growth", description="For growing DSA teams.",
             price_monthly=1499, price_annual=14990, trial_days=14, max_users=10,
             max_customers=1000, credit_check_quota=200, sort_order=2,
             features={"white_label": True, "custom_roles": False}),
        dict(code="pro", name="Professional", description="For agencies at scale.",
             price_monthly=3999, price_annual=39990, trial_days=14, max_users=50,
             max_customers=10000, credit_check_quota=1000, sort_order=3,
             features={"white_label": True, "custom_roles": True}),
    ]
    for p in plans:
        if not db_session.execute(select(Plan).where(Plan.code == p["code"])).scalar_one_or_none():
            db_session.add(Plan(**p))
            print(f"OK Plan: {p['name']}")

    # --- Global lender catalog ---
    lenders = {
        "HDFC Bank": [("Personal", 10.5, 1.5), ("Home", 8.6, 0.5), ("Auto", 9.4, 1.0)],
        "ICICI Bank": [("Personal", 10.75, 1.75), ("Home", 8.75, 0.5), ("Business", 14.0, 2.0)],
        "Axis Bank": [("Personal", 11.0, 1.5), ("LAP", 9.9, 1.0), ("Auto", 9.6, 1.0)],
        "Bajaj Finserv": [("Personal", 12.5, 2.0), ("Business", 15.0, 2.5)],
        "SBI": [("Home", 8.5, 0.35), ("Auto", 9.2, 0.5), ("Education", 9.0, 0.0)],
    }
    for lname, products in lenders.items():
        lender = db_session.execute(
            select(Lender).where(Lender.name == lname, Lender.tenant_id.is_(None))
        ).scalar_one_or_none()
        if not lender:
            lender = Lender(tenant_id=None, name=lname, active=True)
            db_session.add(lender)
            db_session.flush()
            for ltype, rate, fee in products:
                db_session.add(LenderProduct(
                    tenant_id=None, lender_id=lender.id, loan_type=ltype,
                    name=f"{lname} {ltype} Loan", interest_rate=rate,
                    processing_fee_pct=fee, min_tenure=12, max_tenure=84,
                    min_amount=50000, max_amount=10000000, active=True))
            print(f"OK Lender: {lname} ({len(products)} products)")

    db_session.commit()
    print("OK Seed complete.")


def create_superadmin(email, password, name="Platform Admin"):
    from app.models.tenant import User, ROLE_SUPER_ADMIN
    sa = User(tenant_id=None, name=name, email=email.lower(), role=ROLE_SUPER_ADMIN,
              is_active_flag=True, email_verified=True, mobile_verified=True)
    sa.set_password(password)
    db_session.add(sa)
    db_session.commit()
    print(f"OK Super Admin created: {email}")


def demo():
    """Create one ready-to-use account per role for testing.

    All share the password Demo@12345. The login page surfaces quick-login
    buttons for these accounts in dev mode (see app.config.DEMO_ACCOUNTS).
    """
    from datetime import date, timedelta
    from sqlalchemy import select
    from app.models.tenant import (Tenant, User, ROLE_TENANT_ADMIN, ROLE_STAFF, ROLE_CUSTOMER)
    from app.models.subscription import Subscription, Plan
    from app.models.crm import Customer
    from app.models.loan import StageDefinition, DEFAULT_STAGES, LoanApplication
    from app.services import loanflow as lf
    from app.utils.helpers import gen_ref

    PW = "Demo@12345"

    # ensure super admin exists too
    if not db_session.execute(
        select(User).where(User.email == "admin@loanflow.app")
    ).scalar_one_or_none():
        seed()

    # demo tenant
    tenant = db_session.execute(
        select(Tenant).where(Tenant.slug == "demo-dsa")
    ).scalar_one_or_none()
    if not tenant:
        tenant = Tenant(business_name="Demo DSA Agency", slug="demo-dsa",
                        owner_name="Demo Owner", contact_email="admin@dsa.test",
                        contact_mobile="9000000000", status="active",
                        settings={"mfa_required": False})
        db_session.add(tenant)
        db_session.flush()
        for s in DEFAULT_STAGES:
            db_session.add(StageDefinition(
                tenant_id=tenant.id, loan_type=None, seq=s["seq"], key=s["key"],
                name=s["name"], visibility=s["visibility"], sla_hours=s["sla_hours"], active=True))
        plan = db_session.execute(select(Plan).order_by(Plan.sort_order)).scalars().first()
        db_session.add(Subscription(
            tenant_id=tenant.id, plan_id=plan.id if plan else None, status="trial",
            billing_cycle="trial", trial_ends_at=date.today() + timedelta(days=14)))
        print(f"OK Demo tenant: {tenant.business_name}")

    def upsert_user(email, name, role, customer_id=None):
        u = db_session.execute(
            select(User).where(User.tenant_id == tenant.id, User.email == email)
        ).scalar_one_or_none()
        if not u:
            u = User(tenant_id=tenant.id, name=name, email=email, role=role,
                     mobile="9000000000", is_active_flag=True,
                     email_verified=True, mobile_verified=True, customer_id=customer_id)
            db_session.add(u)
            print(f"OK Demo {role}: {email} / {PW}")
        u.set_password(PW)
        u.is_active_flag = True
        u.email_verified = True
        if customer_id:
            u.customer_id = customer_id
        return u

    upsert_user("admin@dsa.test", "Demo Admin", ROLE_TENANT_ADMIN)
    upsert_user("staff@dsa.test", "Demo Staff", ROLE_STAFF)

    # a demo customer + portal user + a sample loan so the borrower has something to see
    cust = db_session.execute(
        select(Customer).where(Customer.tenant_id == tenant.id, Customer.email == "customer@dsa.test")
    ).scalar_one_or_none()
    if not cust:
        cust = Customer(tenant_id=tenant.id, name="Demo Borrower", email="customer@dsa.test",
                        mobile="9111111111", pan="ABCDE1234F", employment_type="Salaried",
                        monthly_income=75000, pipeline_stage="Qualified", portal_enabled=True)
        db_session.add(cust)
        db_session.flush()
        loan = LoanApplication(tenant_id=tenant.id, customer_id=cust.id, ref_no=gen_ref("LN"),
                               loan_type="Home", amount=2500000, tenure_months=240,
                               purpose="Apartment purchase", status="active")
        db_session.add(loan)
        db_session.flush()
        lf.instantiate_stages(loan)
        print("OK Demo customer + sample home loan")
    upsert_user("customer@dsa.test", "Demo Borrower", ROLE_CUSTOMER, customer_id=cust.id)

    db_session.commit()
    print("OK Demo data complete. Password for all demo users: Demo@12345")


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
        if cmd == "init-db":
            init_db()
        elif cmd == "seed":
            seed()
        elif cmd == "reset-db":
            drop_db(); init_db(); seed()
        elif cmd == "demo":
            demo()
        elif cmd == "create-superadmin":
            create_superadmin(*sys.argv[2:])
        else:
            print(__doc__)
