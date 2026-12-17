import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"


def _imports(root: Path) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found += [(path, a.name) for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.append((path, node.module))
    return found


def _is(target: str, prefix: str) -> bool:
    return target == prefix or target.startswith(prefix + ".")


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
            if _is(target, "app.integrations") or (
                _is(target, "app.modules") and not _is(target, "app.modules.notifications")
            ):
                bad.append((str(path.relative_to(APP)), target))
    assert not bad, bad
