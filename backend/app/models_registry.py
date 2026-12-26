"""Import every module's models so Alembic autogenerate and mappers see them."""

from app.core import outbox as outbox_models
from app.core.db import Base
from app.modules.analytics import models as analytics_models
from app.modules.announcements import models as announcements_models
from app.modules.audit import models as audit_models
from app.modules.auth import models as auth_models
from app.modules.bookings import models as bookings_models
from app.modules.cancellation import models as cancellation_models
from app.modules.catalog import models as catalog_models
from app.modules.gateway_admin import models as gateway_admin_models
from app.modules.media import models as media_models
from app.modules.notifications import models as notifications_models
from app.modules.payments import models as payments_models
from app.modules.pricing import models as pricing_models
from app.modules.reviews import models as reviews_models
from app.modules.settings import models as settings_models
from app.modules.tours import models as tours_models
from app.modules.users import models as users_models
from app.search.tables import define_tables
from app.search_config import DIMENSIONS

SEARCH_TABLES = define_tables(Base.metadata, DIMENSIONS)

__all__ = [
    "Base",
    "SEARCH_TABLES",
    "outbox_models",
    "analytics_models",
    "announcements_models",
    "audit_models",
    "auth_models",
    "bookings_models",
    "cancellation_models",
    "catalog_models",
    "gateway_admin_models",
    "media_models",
    "notifications_models",
    "payments_models",
    "pricing_models",
    "reviews_models",
    "settings_models",
    "tours_models",
    "users_models",
]
