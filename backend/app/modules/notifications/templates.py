"""Notification texts: one TOML file per type and locale, rendered in Jinja2's sandbox (D§8.2).

Every template is compiled when the registry loads, so a broken file stops the app from
starting instead of failing on the first event that needs it.
"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jinja2
from jinja2 import StrictUndefined, meta
from jinja2.sandbox import SandboxedEnvironment

from app.contracts.notifications import Category, Channel

DEFAULT_LOCALE = "en"
# Always in the context: they are not data a caller has to send.
PROVIDED = frozenset({"site_url", "link"})
_PARTS = {"in_app": ("title", "body", "link"), "email": ("subject", "body")}
_REQUIRED = {"in_app": ("title", "body"), "email": ("subject", "body")}


class TemplateConfigError(Exception):
    """A template file is missing, unreadable or does not compile."""


class UnknownTemplate(Exception):
    def __init__(self, type_: str) -> None:
        super().__init__(type_)
        self.public_detail = type_


class TemplateError(Exception):
    """Rendering failed, such as a variable the data does not have.

    ``where`` is "<type>.<part>", e.g. "booking_accepted.email.body": no data in it, so it
    may be stored and logged."""

    def __init__(self, where: str) -> None:
        super().__init__(where)
        self.where = where
        self.public_detail = where


@dataclass(frozen=True)
class Rendered:
    title: str
    body: str
    link: str | None
    subject: str | None
    email_body: str | None


@dataclass(frozen=True)
class Template:
    type: str
    locale: str
    category: Category
    channels: tuple[Channel, ...]
    in_app: Mapping[str, jinja2.Template]
    email: Mapping[str, jinja2.Template] | None
    variables: frozenset[str]
    # Emailed also over the daily cap per address. Only for a warning that must arrive, and only
    # where something else limits how often it is sent.
    uncapped: bool = False


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def format_date(value: Any) -> str:
    """17 December 2026."""
    d = _as_date(value)
    return f"{d.day} {d:%B %Y}"


def format_local_time(value: Any, time_zone: Any) -> str:
    """Sat 3 Jan 2027, 09:00 (Cairo time): an instant as the clock shows it where the tour is.
    The zone's label is the last part of its IANA name, with spaces; no translation table."""
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if moment.tzinfo is None:
        raise ValueError("an instant needs its offset")
    try:
        local = moment.astimezone(ZoneInfo(str(time_zone)))
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("not a time zone") from exc
    label = str(time_zone).rsplit("/", 1)[-1].replace("_", " ")
    return f"{local:%a} {local.day} {local:%b %Y, %H:%M} ({label} time)"


def format_money(value: Any, currency: str = "USD") -> str:
    """USD 150.00. Every price on the platform is in US dollars; what was charged online can be
    in another currency."""
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("not an amount") from exc
    return f"{currency} {amount:,.2f}"


def _environment() -> SandboxedEnvironment:
    env = SandboxedEnvironment(
        undefined=StrictUndefined,
        autoescape=False,  # plain text only; nothing here is ever HTML
        keep_trailing_newline=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["date"] = format_date
    env.filters["money"] = format_money
    env.filters["local_time"] = format_local_time
    return env


class TemplateRegistry:
    def __init__(self, templates: Mapping[tuple[str, str], Template]) -> None:
        self._templates = dict(templates)

    @classmethod
    def load(cls, directory: Path) -> "TemplateRegistry":
        env = _environment()
        templates: dict[tuple[str, str], Template] = {}
        files = sorted(directory.glob("*.toml"))
        if not files:
            raise TemplateConfigError(f"no templates in {directory}")
        for path in files:
            try:
                template = _compile(env, path)
            except TemplateConfigError:
                raise
            except Exception as exc:
                raise TemplateConfigError(f"{path.name}: {exc}") from exc
            templates[template.type, template.locale] = template
        for type_, locale in templates:
            if (type_, DEFAULT_LOCALE) not in templates:
                raise TemplateConfigError(f"{type_}.{locale}.toml has no {DEFAULT_LOCALE} version")
        return cls(templates)

    @property
    def types(self) -> frozenset[str]:
        return frozenset(type_ for type_, _ in self._templates)

    def get(self, type_: str, locale: str = DEFAULT_LOCALE) -> Template:
        found = self._templates.get((type_, locale)) or self._templates.get((type_, DEFAULT_LOCALE))
        if found is None:
            raise UnknownTemplate(type_)
        return found

    def variables(self, type_: str) -> frozenset[str]:
        """What the data must hold to render this type (site_url and link excluded)."""
        return self.get(type_).variables

    def render(self, type_: str, locale: str, context: Mapping[str, Any]) -> Rendered:
        template = self.get(type_, locale)
        values = dict(context)
        link = _render(template, "in_app.link", template.in_app.get("link"), values)
        values["link"] = link or ""
        title = _render(template, "in_app.title", template.in_app["title"], values)
        body = _render(template, "in_app.body", template.in_app["body"], values)
        subject = email_body = None
        if template.email is not None:
            subject = _render(template, "email.subject", template.email["subject"], values)
            email_body = _render(template, "email.body", template.email["body"], values)
        return Rendered(
            title=title or "",
            body=body or "",
            link=link or None,
            subject=" ".join(subject.split()) if subject else subject,  # one line
            email_body=email_body,
        )


def _render(
    template: Template, part: str, compiled: jinja2.Template | None, values: Mapping[str, Any]
) -> str | None:
    if compiled is None:
        return None
    try:
        # Optional blocks can leave runs of empty lines behind.
        return re.sub(r"\n{3,}", "\n\n", compiled.render(values)).strip()
    except Exception as exc:  # undefined variables, sandbox refusals, bad filter input
        raise TemplateError(f"{template.type}.{part}") from exc


def _compile(env: SandboxedEnvironment, path: Path) -> Template:
    stem = path.name.removesuffix(".toml")
    type_, _, locale = stem.rpartition(".")
    if not type_ or not locale:
        raise TemplateConfigError(f"{path.name}: name it <type>.<locale>.toml")
    with path.open("rb") as f:
        raw = tomllib.load(f)
    unknown = set(raw) - {"category", "channels", "uncapped", "in_app", "email"}
    if unknown:
        raise TemplateConfigError(f"{path.name}: unknown keys {sorted(unknown)}")
    category = Category(raw["category"])
    channels = tuple(Channel(c) for c in raw["channels"])
    variables: set[str] = set()
    compiled: dict[str, dict[str, jinja2.Template] | None] = {}
    for section, parts in _PARTS.items():
        source = raw.get(section)
        if source is None:
            compiled[section] = None
            continue
        missing = [p for p in _REQUIRED[section] if p not in source]
        extra = set(source) - set(parts)
        if missing or extra:
            raise TemplateConfigError(
                f"{path.name}: [{section}] needs {list(_REQUIRED[section])}, may have {list(parts)}"
            )
        compiled[section] = {}
        for part, text in source.items():
            try:
                parsed = env.parse(text)
                variables |= meta.find_undeclared_variables(parsed)
                compiled[section][part] = env.from_string(text)  # type: ignore[index]
            except jinja2.TemplateSyntaxError as exc:
                raise TemplateConfigError(f"{path.name}: {section}.{part}: {exc.message}") from exc
    in_app = compiled["in_app"]
    if in_app is None:
        raise TemplateConfigError(f"{path.name}: [in_app] is required")
    email = compiled["email"]
    if Channel.email in channels and email is None:
        raise TemplateConfigError(f"{path.name}: lists the email channel but has no [email]")
    return Template(
        uncapped=raw.get("uncapped", False) is True,
        type=type_,
        locale=locale,
        category=category,
        channels=channels,
        in_app=in_app,
        email=email,
        variables=frozenset(variables - PROVIDED),
    )
