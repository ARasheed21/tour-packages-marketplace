"""The email channel: the providers in failover order (spec D§9.3)."""

import uuid

from app.core.email import FailoverEmailSender, ProviderTry


class EmailChannel:
    def __init__(self, sender: FailoverEmailSender) -> None:
        self.sender = sender

    async def deliver(
        self, delivery_id: uuid.UUID, address: str, subject: str, body: str
    ) -> list[ProviderTry]:
        """One try per provider until one takes it. The delivery id goes to Mailjet as its
        CustomID, so an email sent twice (a crash between sending and saving) can be traced."""
        return await self.sender.deliver(address, subject, body, custom_id=str(delivery_id))
