import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
BACKEND = APP.parent


def _targets(source: str, package: str) -> list[str]:
    """Every module a source file imports, as absolute dotted names.

    ``package`` is the dotted package the file lives in. ``from app import modules`` counts as
    importing ``app.modules``, and a relative import is resolved against ``package``.
    """
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                base = parts[: len(parts) - (node.level - 1)]
                module = ".".join([*base, *([node.module] if node.module else [])])
            else:
                module = node.module or ""
            if not module:
                continue
            # Each imported name may itself be a module: `from app import modules`.
            found += [f"{module}.{a.name}" if a.name != "*" else module for a in node.names]
    return found


def _imports(root: Path) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for path in root.rglob("*.py"):
        package = ".".join(path.relative_to(BACKEND).with_suffix("").parts[:-1])
        found += [(path, t) for t in _targets(path.read_text(encoding="utf-8"), package)]
    return found


def _is(target: str, prefix: str) -> bool:
    return target == prefix or target.startswith(prefix + ".")


def _reaches_marketplace(target: str) -> bool:
    return _is(target, "app.integrations") or (
        _is(target, "app.modules") and not _is(target, "app.modules.notifications")
    )


def test_contracts_import_nothing_from_app() -> None:
    root = APP / "contracts"
    assert root.is_dir()
    bad = [(p.name, t) for p, t in _imports(root) if _is(t, "app")]
    assert not bad, bad


def test_contracts_need_only_stdlib_and_pydantic() -> None:
    allowed = sys.stdlib_module_names | {"pydantic"}
    bad = [(p.name, t) for p, t in _imports(APP / "contracts") if t.split(".")[0] not in allowed]
    assert not bad, bad


def _outside_audit(target: str) -> bool:
    """What the audit module may not import, so that another project can copy it (A§5)."""
    own = ("app.core", "app.contracts", "app.gateway", "app.modules.audit")
    return _is(target, "app") and not any(_is(target, prefix) for prefix in own)


def test_audit_imports_only_core_and_contracts() -> None:
    root = APP / "modules" / "audit"
    assert root.is_dir()
    bad = [(p.name, t) for p, t in _imports(root) if _outside_audit(t)]
    assert not bad, bad


def test_the_audit_check_sees_the_difference() -> None:
    for source in ("from app.modules.users.models import User", "from app import integrations"):
        assert any(_outside_audit(t) for t in _targets(source, "app.modules.audit")), source
    for source in (
        "from app.core.db import Base",
        "from app.contracts.audit import diff",
        "from .models import AuditEvent",
        "import uuid",
    ):
        assert not any(_outside_audit(t) for t in _targets(source, "app.modules.audit")), source


def test_contracts_and_notifications_do_not_reach_into_marketplace() -> None:
    bad: list[tuple[str, str]] = []
    for root in (APP / "contracts", APP / "modules" / "notifications"):
        if not root.is_dir():
            continue
        for path, target in _imports(root):
            if _reaches_marketplace(target):
                bad.append((str(path.relative_to(APP)), target))
    assert not bad, bad


def test_the_checker_resolves_relative_imports() -> None:
    package = "app.modules.notifications.channels"
    assert _targets("from .. import service", package) == ["app.modules.notifications.service"]
    assert "app.modules.bookings.models" in _targets("from ...bookings import models", package)
    assert "app.core.db" in _targets("from ....core import db", package)
    assert any(
        _reaches_marketplace(t) for t in _targets("from ...bookings.models import Booking", package)
    )


def test_the_checker_catches_from_app_import_modules() -> None:
    for source in (
        "from app import modules",
        "from app import integrations",
        "from app.modules import bookings",
        "import app.integrations.mail",
    ):
        assert any(_reaches_marketplace(t) for t in _targets(source, "app.contracts")), source
    for source in ("from app import core", "from app.modules import notifications"):
        assert not any(_reaches_marketplace(t) for t in _targets(source, "app.contracts")), source


# --- media service (M§5, G7) ------------------------------------------------------


def _outside_media(target: str) -> bool:
    """What the media module may not import, so that another project can copy it."""
    own = ("app.core", "app.contracts", "app.gateway", "app.modules.media")
    return _is(target, "app") and not any(_is(target, prefix) for prefix in own)


def _into_media_internals(target: str) -> bool:
    """From anywhere else, only the facade: app.modules.media.api."""
    return _is(target, "app.modules.media") and not _is(target, "app.modules.media.api")


def test_media_imports_only_core_and_contracts() -> None:
    root = APP / "modules" / "media"
    assert root.is_dir()
    bad = [(p.name, t) for p, t in _imports(root) if _outside_media(t)]
    assert not bad, bad


def test_other_modules_use_only_the_media_facade() -> None:
    media = APP / "modules" / "media"
    # The host wires the module together: it builds the context, the worker step and the routes.
    host = {APP / "main.py", APP / "models_registry.py", APP / "integrations" / "media.py"}
    bad = [
        (str(p.relative_to(APP)), t)
        for p, t in _imports(APP)
        if not p.is_relative_to(media) and p not in host and _into_media_internals(t)
    ]
    assert not bad, bad


def test_the_media_checks_see_the_difference() -> None:
    package = "app.modules.media"
    assert any(_outside_media(t) for t in _targets("from app.modules.tours import models", package))
    assert any(_outside_media(t) for t in _targets("from app import media_config", package))
    assert not any(_outside_media(t) for t in _targets("from .models import Media", package))
    assert _into_media_internals("app.modules.media.models")
    assert not _into_media_internals("app.modules.media.api")
    assert "app.modules.media" in _targets("from app.modules import media", "app.modules.tours")


# --- analytics service (N§5) --------------------------------------------------------


def _outside_analytics(target: str) -> bool:
    """What the analytics module may not import, so that another project can copy it."""
    own = ("app.core", "app.contracts", "app.gateway", "app.modules.analytics")
    return _is(target, "app") and not any(_is(target, prefix) for prefix in own)


def _into_analytics_internals(target: str) -> bool:
    return _is(target, "app.modules.analytics") and not _is(target, "app.modules.analytics.api")


def test_analytics_imports_only_core_and_contracts() -> None:
    root = APP / "modules" / "analytics"
    assert root.is_dir()
    bad = [(p.name, t) for p, t in _imports(root) if _outside_analytics(t)]
    assert not bad, bad


def test_other_modules_use_only_the_analytics_facade() -> None:
    analytics = APP / "modules" / "analytics"
    # The host wires the module together: it builds the context, the subscriber and the route.
    host = {APP / "main.py", APP / "models_registry.py", APP / "integrations" / "analytics.py"}
    bad = [
        (str(p.relative_to(APP)), t)
        for p, t in _imports(APP)
        if not p.is_relative_to(analytics) and p not in host and _into_analytics_internals(t)
    ]
    assert not bad, bad


def test_the_analytics_checks_see_the_difference() -> None:
    package = "app.modules.analytics"
    for source in (
        "from app import analytics_config",
        "from app.modules.tours.models import Tour",
        "from app.integrations.analytics import TourSubjects",
    ):
        assert any(_outside_analytics(t) for t in _targets(source, package)), source
    assert not any(_outside_analytics(t) for t in _targets("from .models import X", package))
    assert _into_analytics_internals("app.modules.analytics.models")
    assert not _into_analytics_internals("app.modules.analytics.api")


# --- payments (P§5) -----------------------------------------------------------------


def _outside_payments(target: str) -> bool:
    """What the payments module may not import, so that another project can copy it."""
    own = ("app.core", "app.contracts", "app.gateway", "app.modules.payments")
    return _is(target, "app") and not any(_is(target, prefix) for prefix in own)


def _into_payments_internals(target: str) -> bool:
    return _is(target, "app.modules.payments") and not _is(target, "app.modules.payments.api")


def test_payments_imports_only_core_and_contracts() -> None:
    root = APP / "modules" / "payments"
    assert root.is_dir()
    bad = [(p.name, t) for p, t in _imports(root) if _outside_payments(t)]
    assert not bad, bad


def test_other_modules_use_only_the_payments_facade() -> None:
    payments = APP / "modules" / "payments"
    # The host wires the module together: it builds the context and includes the routes.
    host = {APP / "main.py", APP / "models_registry.py", APP / "integrations" / "payments.py"}
    bad = [
        (str(p.relative_to(APP)), t)
        for p, t in _imports(APP)
        if not p.is_relative_to(payments) and p not in host and _into_payments_internals(t)
    ]
    assert not bad, bad


def test_the_payments_checks_see_the_difference() -> None:
    package = "app.modules.payments"
    assert _outside_payments("app.modules.bookings.models.Booking")
    assert _outside_payments("app.integrations.payments")
    assert not any(_outside_payments(t) for t in _targets("from .models import X", package))
    assert _into_payments_internals("app.modules.payments.models")
    assert not _into_payments_internals("app.modules.payments.api")


# --- API gateway (GW§5) -------------------------------------------------------------

GATEWAY_ALLOWED = {
    "starlette",
    "fastapi",
    "pydantic",
    "limits",
    "jwt",
    "httpx",
    "structlog",
    "opentelemetry",
    "prometheus_client",
    "sqlalchemy",
    "uuid6",
}


def _outside_gateway(target: str) -> bool:
    """What the gateway may not import, so another project can copy it (GW§13)."""
    top = target.split(".")[0]
    if top == "app":
        return not _is(target, "app.gateway")
    return top not in sys.stdlib_module_names and top not in GATEWAY_ALLOWED


def test_the_gateway_imports_nothing_from_the_app() -> None:
    root = APP / "gateway"
    assert root.is_dir()
    bad = [(p.name, t) for p, t in _imports(root) if _outside_gateway(t)]
    assert not bad, bad


def test_the_gateway_check_sees_the_difference() -> None:
    package = "app.gateway"
    for source in (
        "from app.core.config import Settings",
        "from app.modules.users.models import User",
        "from app import integrations",
        "import boto3",
    ):
        assert any(_outside_gateway(t) for t in _targets(source, package)), source
    for source in ("from .errors import GatewayError", "import httpx", "from limits import parse"):
        assert not any(_outside_gateway(t) for t in _targets(source, package)), source


# --- search core ----------------------------------------------------------------------

SEARCH_ALLOWED = {"pydantic", "sqlalchemy", "httpx", "structlog"}


def _outside_search(target: str) -> bool:
    """What the search core may not import, so another project can copy it."""
    top = target.split(".")[0]
    if top == "app":
        return not _is(target, "app.search")
    return top not in sys.stdlib_module_names and top not in SEARCH_ALLOWED


def test_the_core_imports_nothing_from_the_app() -> None:
    root = APP / "search"
    assert root.is_dir()
    bad = [(p.name, t) for p, t in _imports(root) if _outside_search(t)]
    assert not bad, bad


def test_the_search_check_sees_the_difference() -> None:
    package = "app.search"
    for source in (
        "from app.core.db import Base",
        "from app import search_config",
        "from app.gateway.outbound import ResilientClient",
        "from app.modules.tours.models import Tour",
        "import fastapi",
    ):
        assert any(_outside_search(t) for t in _targets(source, package)), source
    for source in ("from .types import Filter", "from app.search import ports", "import httpx"):
        assert not any(_outside_search(t) for t in _targets(source, package)), source
