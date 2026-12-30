from collections.abc import Iterator

import pytest

from lab import Lab


@pytest.fixture(scope="session")
def running() -> Iterator[Lab]:
    lab = Lab()
    try:
        lab.start()
        yield lab
    finally:
        lab.stop()


@pytest.fixture
def lab(running: Lab) -> Iterator[Lab]:
    """The lab with everything working. After the test the rules have to hold."""
    running.maybe_twice = False
    yield running
    running.mend()
    running.start_api()
    running.check()
