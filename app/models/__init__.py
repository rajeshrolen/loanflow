"""Model package — import all models so metadata is fully populated."""
from app.models.mixins import TimestampMixin, generate_uuid  # noqa: F401
from app.models.tenant import (  # noqa: F401
    Tenant, User, AuditLog, OtpToken, Role, Permission, RolePermission,
)
from app.models.subscription import Plan, Subscription, Invoice  # noqa: F401
from app.models.crm import Customer, Activity, Task  # noqa: F401
from app.models.credit import CreditReport, Consent  # noqa: F401
from app.models.loan import (  # noqa: F401
    LoanApplication, StageDefinition, StageInstance, LoanNote,
)
from app.models.document import DocumentRequest, Document  # noqa: F401
from app.models.lender import Lender, LenderProduct, Offer, CommissionSlab  # noqa: F401
from app.models.notification import Notification  # noqa: F401
from app.models.custom import CustomFieldDef, CustomFieldValue  # noqa: F401
