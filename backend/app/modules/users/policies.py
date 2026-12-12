from app.core.errors import ForbiddenError
from app.modules.users.models import ApprovalStatus


def require_approved(status: ApprovalStatus | None) -> None:
    """Only approved providers may manage tours or answer bookings."""
    if status is ApprovalStatus.suspended:
        raise ForbiddenError("PROVIDER_SUSPENDED", "This provider account is suspended.")
    if status is not ApprovalStatus.approved:
        raise ForbiddenError(
            "PROVIDER_NOT_APPROVED", "The provider account has not been approved yet."
        )
