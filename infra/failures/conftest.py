from collections.abc import Generator, Iterator

import pytest

from lab import Lab, compose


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


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport() -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if report.failed:
        try:
            log = compose("logs", "--no-log-prefix", "--tail", "80", "api").stdout
        except RuntimeError as exc:
            log = str(exc)
        report.sections.append(("The API's log", log))
    return report
