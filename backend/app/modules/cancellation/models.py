import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, TimestampMixin, UUIDPkMixin
from app.modules.cancellation.terms import CancellationTerms, Rule


class CancellationPolicyRule(UUIDPkMixin, Base):
    __tablename__ = "cancellation_policy_rules"

    policy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cancellation_policies.id", ondelete="CASCADE")
    )
    min_hours_before: Mapped[int] = mapped_column(SmallInteger)
    penalty_percent: Mapped[int] = mapped_column(SmallInteger)

    __table_args__ = (
        Index(
            "uq_cancellation_policy_rules_policy_id_min_hours_before",
            "policy_id",
            "min_hours_before",
            unique=True,
        ),
        CheckConstraint("min_hours_before BETWEEN 0 AND 2160", name="hours_in_range"),
        CheckConstraint("penalty_percent BETWEEN 0 AND 100", name="percent_in_range"),
    )


class CancellationPolicy(UUIDPkMixin, TimestampMixin, Base):
    """Written by an admin, chosen for a tour. Its rules never change and it is never deleted:
    other terms are a new policy, and the old one is switched off."""

    __tablename__ = "cancellation_policies"

    name: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    is_default: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    rules: Mapped[list[CancellationPolicyRule]] = relationship(
        lazy="selectin",
        order_by=CancellationPolicyRule.min_hours_before.desc(),
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def terms(self) -> CancellationTerms:
        return CancellationTerms(
            policy_id=self.id,
            name=self.name,
            description=self.description,
            rules=tuple(
                Rule(min_hours_before=r.min_hours_before, penalty_percent=r.penalty_percent)
                for r in self.rules
            ),
        )

    __table_args__ = (
        Index(
            "uq_cancellation_policies_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default"),
        ),
        CheckConstraint("is_active OR NOT is_default", name="default_is_active"),
    )
