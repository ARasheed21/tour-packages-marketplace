import pytest
from sqlalchemy.engine import make_url

from scripts.serve_journeys import DEFAULT_URL, refuse_reason


@pytest.mark.parametrize(
    ("url", "refused"),
    [
        (DEFAULT_URL, False),
        ("postgresql+asyncpg://tpm:tpm@127.0.0.1/other_e2e", False),
        ("postgresql+asyncpg://tpm:tpm@localhost:5433/tpm", True),
        ("postgresql+asyncpg://tpm:tpm@localhost:5433/tpm_test", True),
        ("postgresql+asyncpg://tpm:tpm@localhost:5433/", True),
        ("postgresql+asyncpg://tpm:tpm@db.example.com/tpm_e2e", True),
        ("postgresql+asyncpg://tpm:tpm@localhost/x_e2e?host=db.example.com", True),
        ('postgresql+asyncpg://tpm:tpm@localhost/x"; drop_e2e', True),
    ],
)
def test_it_only_deletes_databases_made_for_it(url: str, refused: bool) -> None:
    assert (refuse_reason(make_url(url)) is not None) is refused
