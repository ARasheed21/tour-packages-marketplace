"""Visit codes and what a call says about the visitor (N§7.1, N§8)."""

import pytest

from app.modules.analytics.visits import channel_of, device_of, is_bot, visit_code

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605 Mobile/15E Safari"
ANDROID = "Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537 Chrome/143 Mobile Safari/537"
ANDROID_TABLET = "Mozilla/5.0 (Linux; Android 16; SM-X910) AppleWebKit/537 Chrome/143 Safari/537"
IPAD = "Mozilla/5.0 (iPad; CPU OS 18_5 like Mac OS X) AppleWebKit/605 Mobile/15E Safari/604"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537 Chrome/143 Safari/537"
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605 Version/18 Safari/605"

MONDAY, TUESDAY = b"m" * 32, b"t" * 32


def test_the_same_browser_on_the_same_day_is_one_visit() -> None:
    code = visit_code(MONDAY, "203.0.113.7", MAC)
    assert len(code) == 12
    assert code == visit_code(MONDAY, "203.0.113.7", MAC)


def test_another_day_address_or_browser_is_another_visit() -> None:
    codes = {
        visit_code(MONDAY, "203.0.113.7", MAC),
        visit_code(TUESDAY, "203.0.113.7", MAC),
        visit_code(MONDAY, "203.0.113.8", MAC),
        visit_code(MONDAY, "203.0.113.7", WINDOWS),
    }
    assert len(codes) == 4


def test_ipv6_counts_by_network() -> None:
    first = visit_code(MONDAY, "2001:db8:1:2::1", MAC)
    assert first == visit_code(MONDAY, "2001:db8:1:2:abcd::9", MAC)
    assert first != visit_code(MONDAY, "2001:db8:1:3::1", MAC)


@pytest.mark.parametrize(
    ("agent", "device"),
    [
        (IPHONE, "phone"),
        (ANDROID, "phone"),
        (ANDROID_TABLET, "tablet"),
        (IPAD, "tablet"),
        (WINDOWS, "computer"),
        (MAC, "computer"),
        ("SomethingNew/1.0", "other"),
    ],
)
def test_devices(agent: str, device: str) -> None:
    assert device_of(agent) == device
    assert not is_bot(agent)


@pytest.mark.parametrize(
    "agent",
    [
        "",
        "  ",
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        "Mozilla/5.0 (compatible; bingbot/2.0)",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537 HeadlessChrome/143 Safari/537",
        "facebookexternalhit/1.1",
        "curl/8.5.0",
        "python-requests/2.32",
    ],
)
def test_robots(agent: str) -> None:
    assert is_bot(agent)


@pytest.mark.parametrize(
    ("referrer", "channel"),
    [
        (None, "direct"),
        ("", "direct"),
        ("tours.example.com", "direct"),  # our own site
        ("www.google.com", "search"),
        ("www.google.com.eg", "search"),
        ("google.co.uk", "search"),
        ("duckduckgo.com", "search"),
        ("accounts.google.com", "other"),  # back from signing in
        ("mail.yahoo.com", "other"),
        ("m.facebook.com", "social"),
        ("t.co", "social"),
        ("x.com", "social"),
        ("netflix.com", "other"),
        ("notgoogle.com", "other"),
        ("google.com.evil.example", "other"),
        ("blog.example.org", "other"),
        ("not a host \n", "other"),
    ],
)
def test_channels(referrer: str | None, channel: str) -> None:
    assert channel_of(referrer, frozenset({"tours.example.com"})) == channel
