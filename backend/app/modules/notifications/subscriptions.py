"""Which events notify whom (D§8.3), from app/notification_config/subscriptions.toml."""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.contracts.events import Envelope, Recipient, parse_data
from app.contracts.notifications import Channel, NotificationRequest, RecipientContact
from app.modules.notifications.templates import TemplateRegistry, UnknownTemplate


class SubscriptionConfigError(Exception):
    """A rule names an unknown event, template or recipient field."""


@dataclass(frozen=True)
class Rule:
    event: str
    template: str
    recipient: str
    channels: tuple[Channel, ...] | None = None
    unless: Mapping[str, tuple[str, ...]] | None = None
    # A receipt for one's own action. Without it, nobody is told about what they did themselves.
    to_actor: bool = False

    def skips(self, data: Mapping[str, Any]) -> bool:
        return any(str(data.get(field)) in values for field, values in (self.unless or {}).items())


def _recipient_fields(model: type[BaseModel]) -> frozenset[str]:
    return frozenset(
        name for name, field in model.model_fields.items() if field.annotation is Recipient
    )


def flatten(data: BaseModel) -> dict[str, Any]:
    """The event's data as template variables: the booking summary's fields at the top level,
    and no party's contact block (each reader gets only their own, as `recipient`)."""
    dumped = data.model_dump(mode="json")
    flat: dict[str, Any] = {}
    parties = _recipient_fields(type(data))
    for key, value in dumped.items():
        if key in parties:
            continue
        if key == "booking" and isinstance(value, dict):
            flat.update(value)
        else:
            flat[key] = value
    return flat


class Subscriptions:
    def __init__(self, rules: list[Rule]) -> None:
        self.rules = rules

    @property
    def event_types(self) -> frozenset[str]:
        return frozenset(rule.event for rule in self.rules)

    @classmethod
    def load(
        cls,
        path: Path,
        registry: TemplateRegistry,
        event_types: Mapping[str, type[BaseModel]],
    ) -> "Subscriptions":
        with path.open("rb") as f:
            raw = tomllib.load(f)
        rules = []
        for number, item in enumerate(raw.get("rule", []), start=1):
            where = f"{path.name} rule {number}"
            try:
                rule = Rule(
                    event=item["event"],
                    template=item["template"],
                    recipient=item["recipient"],
                    channels=tuple(Channel(c) for c in item["channels"])
                    if "channels" in item
                    else None,
                    unless={k: tuple(map(str, v)) for k, v in item["unless"].items()}
                    if "unless" in item
                    else None,
                    to_actor=item.get("to_actor", False),
                )
            except (KeyError, ValueError, AttributeError, TypeError) as exc:
                raise SubscriptionConfigError(f"{where}: {exc!r}") from exc
            known = {"event", "template", "recipient", "channels", "unless", "to_actor"}
            unknown = set(item) - known
            if unknown:
                raise SubscriptionConfigError(f"{where}: unknown keys {sorted(unknown)}")
            if not isinstance(rule.to_actor, bool):
                raise SubscriptionConfigError(f"{where}: to_actor must be true or false")
            model = event_types.get(rule.event)
            if model is None:
                raise SubscriptionConfigError(f"{where}: unknown event {rule.event}")
            try:
                registry.get(rule.template)
            except UnknownTemplate:
                raise SubscriptionConfigError(
                    f"{where}: unknown template {rule.template}"
                ) from None
            if rule.recipient not in _recipient_fields(model):
                raise SubscriptionConfigError(
                    f"{where}: {rule.event} has no recipient field {rule.recipient!r}"
                )
            for field in rule.unless or {}:
                if field not in model.model_fields:
                    raise SubscriptionConfigError(f"{where}: {rule.event} has no field {field!r}")
            rules.append(rule)
        return cls(rules)

    def requests_for(self, envelope: Envelope) -> list[NotificationRequest]:
        """The notifications one event asks for. Raises UnknownEvent for a type or version
        this code does not know, and pydantic's ValidationError for data that does not fit."""
        rules = [rule for rule in self.rules if rule.event == envelope.type]
        if not rules:
            return []
        data = parse_data(envelope)
        flat = flatten(data)
        requests = []
        for rule in rules:
            if rule.skips(flat):
                continue
            party: Recipient = getattr(data, rule.recipient)
            own = envelope.actor_id is not None and party.user_id == envelope.actor_id
            if own and not rule.to_actor:
                continue  # nobody is told about their own action
            recipient_id = str(party.user_id)
            requests.append(
                NotificationRequest(
                    recipient_id=recipient_id,
                    type=rule.template,
                    data={
                        **flat,
                        "event_type": envelope.type,
                        "recipient_role": rule.recipient,
                        "recipient": {"name": party.name, "locale": party.locale},
                    },
                    channels=list(rule.channels) if rule.channels else None,
                    recipient=RecipientContact(
                        user_id=recipient_id,
                        email=party.email,
                        name=party.name,
                        locale=party.locale,
                    ),
                    idempotency_key=f"evt:{envelope.id}:{rule.template}:{recipient_id}",
                    source_event_id=envelope.id,
                )
            )
        return requests
