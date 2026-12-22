import uuid

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry, JsonScalar, diff
from app.core.errors import ConflictError, NotFoundError
from app.modules.audit.service import record
from app.modules.cancellation.models import CancellationPolicy, CancellationPolicyRule
from app.modules.cancellation.schemas import CancellationPolicyCreate, CancellationPolicyUpdate
from app.modules.cancellation.terms import CancellationTerms
from app.modules.users.models import User


async def default_policy(session: AsyncSession) -> CancellationPolicy:
    """What a tour starts with. The migration made one, and it can't be switched off."""
    stmt = select(CancellationPolicy).where(CancellationPolicy.is_default)
    return (await session.execute(stmt)).scalar_one()


async def policy_terms(session: AsyncSession, policy_id: uuid.UUID) -> CancellationTerms:
    """The terms of a tour's policy, for the copy on a booking."""
    return (await session.get_one(CancellationPolicy, policy_id)).terms


async def get_policy(session: AsyncSession, policy_id: uuid.UUID) -> CancellationPolicy:
    policy = await session.get(CancellationPolicy, policy_id, populate_existing=True)
    if policy is None:
        raise NotFoundError("Cancellation policy not found.")
    return policy


def _name_taken() -> ConflictError:
    return ConflictError("NAME_TAKEN", "A cancellation policy with this name already exists.")


class CancellationPolicyService:
    """Admins writing policies. Every write holds one lock, so that names stay unique and there
    is always exactly one default, which is active."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_all(self, *, only_active: bool = False) -> list[CancellationPolicy]:
        """The default first, then the active ones, in the order they were made."""
        P = CancellationPolicy
        stmt = select(P).order_by(P.is_default.desc(), P.is_active.desc(), P.id)
        if only_active:
            stmt = stmt.where(P.is_active)
        return list(await self.session.scalars(stmt))

    async def create(self, data: CancellationPolicyCreate, actor: User) -> CancellationPolicy:
        await self._lock()
        await self._check_name(data.name)
        policy = CancellationPolicy(
            name=data.name,
            description=data.description,
            rules=[CancellationPolicyRule(**rule.model_dump()) for rule in data.rules],
        )
        self.session.add(policy)
        await self.session.flush()
        await self.session.refresh(policy, ["rules"])  # in their order
        rules: list[JsonScalar] = [
            f"{rule.min_hours_before} h: {rule.penalty_percent}%" for rule in policy.rules
        ]
        await record(
            self.session,
            AuditEntry(
                actor_id=actor.id,
                action="cancellation_policy.created",
                entity_type="cancellation_policy",
                entity_id=policy.id,
                metadata={"name": policy.name, "rules": rules},
            ),
        )
        await self.session.commit()
        return policy

    async def update(
        self, policy_id: uuid.UUID, data: CancellationPolicyUpdate, actor: User
    ) -> CancellationPolicy:
        await self._lock()
        policy = await get_policy(self.session, policy_id)
        values = data.model_dump(exclude_unset=True)
        if data.name is not None:
            await self._check_name(data.name, besides=policy.id)
        stays_active = values.get("is_active", policy.is_active)
        if not stays_active and (policy.is_default or data.is_default):
            raise ConflictError(
                "CANCELLATION_POLICY_INACTIVE",
                "The policy that new tours start with has to be active. "
                "Choose another default first."
                if policy.is_default
                else "This policy is switched off. Switch it on before new tours start with it.",
            )
        if data.is_default and not policy.is_default:
            old = await default_policy(self.session)
            await self._change(old, {"is_default": False}, actor)  # before the new one gets it
        await self._change(policy, values, actor)
        await self.session.commit()
        return policy

    async def _change(
        self, policy: CancellationPolicy, values: dict[str, object], actor: User
    ) -> None:
        changes = diff({field: getattr(policy, field) for field in values}, values)
        if not changes:
            return
        for field in changes:
            setattr(policy, field, values[field])
        await self.session.flush()
        await record(
            self.session,
            AuditEntry(
                actor_id=actor.id,
                action="cancellation_policy.updated",
                entity_type="cancellation_policy",
                entity_id=policy.id,
                changes=changes,
            ),
        )

    async def _lock(self) -> None:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended('cancellation_policies', 0))")
        )

    async def _check_name(self, name: str, besides: uuid.UUID | None = None) -> None:
        P = CancellationPolicy
        stmt = select(P.id).where(func.lower(P.name) == func.lower(name))
        if besides is not None:
            stmt = stmt.where(P.id != besides)
        if (await self.session.execute(stmt)).first() is not None:
            raise _name_taken()
