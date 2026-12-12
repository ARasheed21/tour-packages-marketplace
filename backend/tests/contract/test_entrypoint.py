from pathlib import Path

ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_entrypoint_does_not_trust_every_proxy() -> None:
    """Trusting X-Forwarded-For from anyone lets clients spoof IPs and dodge rate limits."""
    script = ENTRYPOINT.read_text()
    assert "--proxy-headers" in script
    assert "forwarded-allow-ips" not in script  # uvicorn reads FORWARDED_ALLOW_IPS from env


def test_entrypoint_runs_one_worker_without_the_private_log() -> None:
    script = ENTRYPOINT.read_text()
    assert "--workers 1" in script  # rate limits are in memory; hosts may set WEB_CONCURRENCY
    assert "--no-access-log" in script  # it prints query strings, such as an email searched for
