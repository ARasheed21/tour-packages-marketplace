import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Enum, ForeignKey, Index, String, Text, false, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, TimestampMixin, UUIDPkMixin


class UserRole(StrEnum):
    traveler = "traveler"
    provider = "provider"
    admin = "admin"


class UserStatus(StrEnum):
    active = "active"
    suspended = "suspended"


class ApprovalStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    suspended = "suspended"


def _pg_enum(enum_cls: type[StrEnum], name: str) -> Enum:
    return Enum(enum_cls, name=name, values_callable=lambda e: [m.value for m in e])


class User(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "users"

    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(320))
    # None for accounts made with Google, until a password is set through "forgot password".
    password_hash: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(_pg_enum(UserRole, "user_role"))
    status: Mapped[UserStatus] = mapped_column(
        _pg_enum(UserStatus, "user_status"), default=UserStatus.active
    )
    phone: Mapped[str | None] = mapped_column(String(32))
    # Access tokens carry this number. Raising it ends all of them at once.
    token_version: Mapped[int] = mapped_column(default=0, server_default="0")
    # When the address was shown to be theirs (by Google so far). None: not checked.
    email_verified_at: Mapped[datetime | None]

    provider_profile: Mapped["ProviderProfile | None"] = relationship(
        back_populates="user", uselist=False, lazy="selectin"
    )

    __table_args__ = (Index("uq_users_email_lower", func.lower(email), unique=True),)


class ProviderProfile(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "provider_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    business_name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(32))
    location: Mapped[str | None] = mapped_column(String(160))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    # The logo (app.modules.media). One media item is the logo of one provider.
    logo_media_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media.id", ondelete="RESTRICT"), unique=True
    )
    # Not used any more: an address on any website, from before logos were uploaded.
    old_logo_url: Mapped[str | None] = mapped_column("logo_url", String(1024))
    approval_status: Mapped[ApprovalStatus] = mapped_column(
        _pg_enum(ApprovalStatus, "approval_status"), default=ApprovalStatus.pending
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    # Set by an admin: travelers pay this provider's new bookings online.
    online_payments: Mapped[bool] = mapped_column(default=False, server_default=false())

    user: Mapped[User] = relationship(back_populates="provider_profile")
