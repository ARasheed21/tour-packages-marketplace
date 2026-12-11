from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError
from app.core.security import hash_password
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import ProviderRegister, TravelerRegister
from app.modules.users.models import ProviderProfile, User, UserRole


def _email_taken() -> ConflictError:
    return ConflictError("EMAIL_ALREADY_REGISTERED", "An account with this email already exists.")


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.repo = AuthRepository(session)

    async def register(self, data: TravelerRegister | ProviderRegister) -> User:
        email = data.email.lower()
        if await self.repo.get_user_by_email(email) is not None:
            raise _email_taken()

        is_provider = isinstance(data, ProviderRegister)
        user = User(
            name=data.name,
            email=email,
            password_hash=hash_password(data.password),
            role=UserRole.provider if is_provider else UserRole.traveler,
            phone=data.phone,
        )
        if isinstance(data, ProviderRegister):
            user.provider_profile = ProviderProfile(
                business_name=data.business_name,
                description=data.description,
                location=data.location,
                phone=data.phone,
                contact_email=email,
            )
        else:
            user.provider_profile = None
        self.repo.add(user)
        try:
            await self.session.commit()
        except IntegrityError as exc:  # concurrent registration with the same email
            await self.session.rollback()
            raise _email_taken() from exc
        await self.session.refresh(user)
        return user
