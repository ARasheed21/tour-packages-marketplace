import ast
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
