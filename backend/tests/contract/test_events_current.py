import pytest

from scripts.export_events import main, models, path_for, render


@pytest.mark.parametrize("name", sorted(models()))
def test_committed_schema_is_current(name: str) -> None:
    path = path_for(name)
    assert path.exists(), f"{path} missing: run scripts/export_events.py"
    assert path.read_text(encoding="utf-8") == render(name)


def test_check_mode_passes() -> None:
    assert main(["--check"]) == 0
